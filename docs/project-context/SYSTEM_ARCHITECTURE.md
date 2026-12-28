# TablePilot AI — System Architecture

TablePilot AI is a **modular monolith** backed by a single **PostgreSQL 16** database (with `btree_gist` and forced tenant RLS), paired with a background worker and a Next.js 15 App Router frontend talking through a same-origin `/api/v1` proxy. No Redis, message broker, or vector database is used.

```mermaid
flowchart TD
  Guest["Guest Mobile Web (360px+)<br/>/book, /manage, /queue"] --> Proxy["Next.js Route Handler<br/>apps/web/src/app/api/v1/[...path]/route.ts"]
  Staff["Staff & Owner Web/PWA<br/>/staff/[outletId]/*"] --> Proxy
  Partners["External Webhooks<br/>Swiggy / Zomato / District / Meta WhatsApp"] --> API
  Proxy -->|"First-party cookies + unbuffered SSE"| API["FastAPI API (apps/api/app/main.py)<br/>11 routers under /v1"]

  subgraph Backend["FastAPI Modular Monolith"]
    API --> Auth["Auth / CSRF / Rate Limit<br/>core/security.py, rate_limit.py"]
    Auth --> Services["Command & Query Services<br/>booking, operations, actions, r4, r6, editor, intel"]
    Services --> Tx["Single Capacity Writer<br/>services/tx.py (FOR UPDATE outlet_state)"]
    Services --> Domain["Pure Domain Engines<br/>planner, wait_estimator, operational_decisions,<br/>forecast_engine, forecasting, evaluation"]
    Services --> Gemini["Read-only Gemini Adapter<br/>adapters/gemini_assistant.py"]
    Services --> SSEBroker["OutletEventBroker (in-memory)<br/>+ pg_notify('tablepilot_revisions')"]
  end

  Tx --> DB[("PostgreSQL 16<br/>btree_gist + FORCE RLS<br/>role: tablepilot_runtime")]
  SSEBroker -->|"asyncpg.connect() per write"| DB
  DB -->|"LISTEN tablepilot_revisions"| SSEBroker
  SSEBroker -->|"Revision hint only"| Proxy

  Worker["Background Worker<br/>app/worker/__main__.py (10s loop)"] -->|"sweep + wait recompute + outbox"| DB
  Worker -->|"pg_notify on change"| SSEBroker
  Worker --> FakeNotify["Fake/Live Messaging Adapters<br/>adapters/providers.py, whatsapp.py"]
```

## Request Lifecycle

1. **Browser → Next.js Proxy (`apps/web/src/app/api/v1/[...path]/route.ts`):** Forwards all methods to `${API_PROXY_TARGET}/v1/...`, preserves `Set-Cookie` (first-party `HttpOnly; SameSite=Lax`), disables response compression for `text/event-stream` (`accept-encoding: identity`), and sets `X-Accel-Buffering: no`.
2. **FastAPI Middleware (`apps/api/app/main.py`):** Assigns `X-Correlation-ID`, enforces `Origin`/`Referer` CSRF check on cookie-authenticated writes *(gap: skipped if both headers are omitted)*, adds `nosniff`, `DENY`, `no-referrer`, and translates `AppError` into `{error: {code, message, details, correlation_id}}`.
3. **Reads:** Open an async SQLAlchemy transaction, call `set_tenant_context(session, outlet_id)` (`SET LOCAL ROLE tablepilot_runtime` + `app.bypass_rls='off'` + `app.current_outlet_id`), verify membership, query tenant-isolated rows, and commit.
4. **Writes (`services/tx.py:execute_capacity_command`):**
   - Require `Idempotency-Key` (≥4 chars) and compute SHA-256 fingerprint over `(outlet_id, actor_scope, operation, target_id, expected_version, payload)`.
   - Lock `outlet_state` row `FOR UPDATE OF s` (serializes writes **per outlet**, independent outlets run concurrently).
   - Recheck staff authorization under lock.
   - Replay stored command response on matching fingerprint, or raise `409 KEY_REUSED` on mismatch.
   - Sweep expired holds/offers **outside** the mutation savepoint so expiries persist even if the requested mutation rolls back.
   - Run mutation handler inside `SAVEPOINT`, increment `outlet_state.revision`, store command result (stripping `management_token`/`queue_token`), commit.
   - Post-commit: call `notify_outlet_revision(outlet_id, rev)` (in-process broker + `pg_notify` to peer instances).

## Real-Time SSE & Multi-Instance Fan-Out (`apps/api/app/adapters/sse.py`, `api/v1/events.py`)

- `/v1/outlets/{outlet_id}/events` and `/v1/guest/events` release their DB pool connection immediately after auth check and initial revision read, before entering the streaming loop.
- Streams transmit **revision hints only** (`{"type": "state_changed", "revision": N}` or `{"type": "refresh", "revision": N}` for guests) — never PII or table data. Clients re-fetch authorized snapshots on event receipt.
- Cross-instance propagation uses PostgreSQL `LISTEN/NOTIFY` on channel `tablepilot_revisions`. **Performance defect:** `notify_outlet_revision()` currently calls `asyncpg.connect()` and `conn.close()` on every single committed write synchronously before returning the HTTP response.
- Keepalive comment every 15s; clients fall back to 10s polling (`floor`, `server`, `waitlist`, `staff`) or 3s polling (`queue/status`).

## Background Worker (`apps/api/app/worker/`)

- CLI entry point `python -m app.worker` (`--once` or `--interval 10`).
- `run_worker_once()` lists active outlets under `app.bypass_rls='on'`, then per active & onboarded outlet locks `outlet_state FOR UPDATE`, runs `sweep_due_holds_and_offers()`, `recompute_outlet_wait_estimates()`, and `process_outbox_for_outlet()` (max 20 pending rows, exponential backoff capped at 300s, escalates to `NEEDS_REVIEW` after 5 attempts).
- **Gap:** `apps/api/app/worker/retention.py:run_retention_job()` is never invoked by `__main__.py` or `runner.py`.
