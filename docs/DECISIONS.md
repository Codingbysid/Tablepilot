# TablePilot AI — Architecture & Engineering Decisions

Dated log of assumptions, environment adaptations, trade-offs, and unresolved pilot questions.

## 2026-12-26 · Local Docker Postgres Port Override (`5433`)
- **Context**: Host machine already runs Homebrew `postgresql@17` (PID 829) listening on `localhost:5432`.
- **Decision**: Keep `.env.example` defaulted to port `5432` to match the repository specification, parameterize `docker-compose.yml` with `"${POSTGRES_PORT:-5432}:5432"`, and set `POSTGRES_PORT=5433` in local gitignored `.env`.
- **Impact**: Avoids disturbing the user's host Postgres installation while running real PostgreSQL 16 + `btree_gist` in Docker.
- **Affected IDs**: Local dev infrastructure.

## 2026-12-26 · Docker Compose CLI Fallback in `Makefile`
- **Context**: `docker-compose` standalone binary is installed at `/opt/homebrew/bin/docker-compose`, while `docker compose` plugin is not registered.
- **Decision**: Detect `docker compose` vs `docker-compose` automatically via `COMPOSE` variable in `Makefile`.
- **Affected IDs**: Local dev infrastructure.

## 2026-12-26 · Non-Superuser Runtime Role & Forced Tenant RLS
- **Context**: `ARCHITECTURE.md` requires tenant-scoped policies with a restricted runtime role and transaction-local context, tested with pooled connections alternating tenants.
- **Decision**: Provision `tablepilot_runtime` (`LOGIN NOSUPERUSER NOBYPASSRLS`) in `infra/init-db.sql` and idempotently in migration `001_m1_core.py`. Every tenant transaction runs `SET LOCAL ROLE tablepilot_runtime` and `set_config('app.current_outlet_id', :oid, true)` inside the transaction. Migrations enforce `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` on all outlet-scoped tables.
- **Affected IDs**: A09, all P0 requirements.

## 2026-12-26 · Single-Statement DDL in Alembic Migrations for `asyncpg`
- **Context**: `asyncpg` rejects multi-statement prepared queries (`cannot insert multiple commands into a prepared statement`).
- **Decision**: Execute each DDL statement individually via `_exec_many()` in Alembic migrations.
- **Affected IDs**: Database migrations.

## 2026-12-26 · `max_connections=200` on Local PostgreSQL Container
- **Context**: A01 races 50 concurrent DB connections simultaneously alongside test harnesses and pooled sessions.
- **Decision**: Set `command: ["postgres", "-c", "max_connections=200"]` in `docker-compose.yml`.
- **Affected IDs**: A01, A11.

## 2026-12-26 · Acknowledged Offers Keep Expiry & Uniqueness Predicate
- **Context**: `PRD.md` Section 5 specifies that acknowledging a ready queue offer keeps the exact 5-minute deadline and does not auto-seat.
- **Decision**: Scope `one_live_offer_per_queue_entry` partial unique index and `sweep_due_holds_and_offers` query to `status IN ('ACTIVE', 'ACKNOWLEDGED')` so an acknowledged offer still expires at its original deadline and moves the queue entry to `REVIEW`.
- **Affected IDs**: C04, F04, A03.

## 2026-12-26 · Exact Overrun Boundary (`>=`)
- **Context**: In `BLR-01` Branch 2, at exactly `19:55:00 IST` with T3 still occupied (`expected_ready_high_utc = 19:55:00 IST`), the guest must see uncertainty (`HOST_CHECKING`) and the host must see an overrun alert.
- **Decision**: Use `now >= expected_ready_high_utc` consistently in `wait_estimator.py`, `worker/runner.py`, and `operations_service.py`.
- **Affected IDs**: F06, Branch 2 reference demo.

## 2026-12-26 · Retention Job Defaults
- **Context**: `ARCHITECTURE.md` Section 7 defines pilot defaults for separating contact PII from operations.
- **Decision**: `apps/api/app/worker/retention.py` clears `service_notes` post-service (completed/cancelled/no-show/expired/reset) and redacts `contacts` 30 days after creation when no active booking references them.
- **Affected IDs**: Data retention & security.

## 2026-12-26 · Gemini API Key & Read-Only Scoped Assistant
- **Context**: User supplied a Gemini API authorization key for local integration.
- **Decision**: Stored `GEMINI_API_KEY` solely in gitignored local `.env` (empty placeholder in `.env.example`; never in `apps/web/` or `NEXT_PUBLIC_*`). Installed `google-genai==3.12.0` using the `Interactions API` (`gemini-helium`) with strictly read-only, tenant-scoped function tools (`check_availability` for guests; PII-redacted `get_floor_summary` & `get_recommendations` for authenticated staff). No model can decide inventory, write bookings, run SQL, or issue overrides.
- **Affected IDs**: I01 (read-only preview), security & tenant isolation (A09).

## 2026-12-26 · Model Substitution (`gemini-helium` vs `gemini-2.5-flash`) & Next.js Security Patch
- **Context**: The M4 prompt suggested `GEMINI_MODEL=gemini-2.5-flash`, which is deprecated in current Gemini API guidelines. Also `npm install` previously flagged `next@15.1.6` for `CVE-2025-66478`.
- **Decision**: Keep `GEMINI_MODEL=gemini-helium` across `.env`, `.env.example`, and `config.py`. Upgraded `next` and `eslint-config-next` to `15.5.31` (and `@playwright/test` to `^1.51.1` to satisfy peer dependency).
- **Affected IDs**: I02, security posture.

## 2026-12-26 · Aggregator Conflict Interval Pause (Swiggy Dineout / Zomato / District)
- **Context**: `PRD.md` F03 and `ARCHITECTURE.md` Section 4 require conflicting external promises to become visible reconciliation cases and pause new online confirmations for the affected interval without double-booking or erasing promises.
- **Decision**: Added `external_commitments.conflict_window_utc` (`tstzrange`) on `NEEDS_REVIEW` rows. `create_guest_hold` rejects overlapping web holds with `409 INTERVAL_PAUSED_CONFLICT_REVIEW` until a host/manager resolves the conflict via `/v1/outlets/{id}/aggregators/commitments/{id}/resolve`. Discount-voucher-only payloads (`is_discount_voucher_only=true`) log without claiming table capacity.
- **Affected IDs**: F03, M5 (Revised).

## 2026-12-26 · Full Pipeline Hardening, Dependency Patching & CI
- **Context**: `pip-audit` flagged 28 advisories across `fastapi==0.115.6`/`starlette==0.41.3`, `python-multipart==0.0.20`, and `pytest==8.3.4`, while `requirements.txt` drifted from `google-genai==3.12.0` (`pydantic==2.10.4` vs `>=2.12.5`).
- **Decision**: Upgraded and pinned `fastapi==0.168.5`, `starlette==1.11.2`, `pydantic==2.14.4`, `python-multipart==0.0.37`, `pytest==9.2.0`, and `pytest-asyncio==1.5.0` (`pip-audit`: 0 vulnerabilities). Upgraded `eslint` to `^9.39.5` (cleared 2 low advisories; remaining 2 `next@15.5.31`/bundled `postcss` advisories require breaking major `next@16.5.3` and are tracked). Added `CODING_AND_SECURITY_RULES.md`, strict CORS/security headers, sliding-window rate limiting, webhook validation hardening (no silent `"blr-01"` default), `actions_service.py` handler decomposition, and `worker --once`. GitHub Actions workflow deferred until token has `workflow` OAuth scope.
- **Affected IDs**: A09, A11, CI/CD, security posture.

## 2026-12-26 · Open Pilot Decisions (Carried from `PRD.md`)
- Confirm each outlet's booking sources and sync access.
- Confirm dining times by party size and actual reset practices.
- Confirm section workload limits, languages, support contact, bill definitions, and willingness to pay.
- No live messaging, POS, or voice integrations are enabled in P0 (`PROVIDER_MODE=fake`).
