# TablePilot AI — Engineering Decisions

Key architectural decisions verified against code and `docs/DECISIONS.md` as of 2026-12-27.

1. **Modular monolith + PostgreSQL 16 (no Redis/broker yet):** Keeps local/pilot deployment simple and transactional invariants strong via one DB. *Trade-off:* In-memory rate limiting and unpooled `pg_notify` connections limit horizontal scale and currently contribute to the 15-min p95 miss.
2. **Per-outlet pessimistic lock (`SELECT ... FROM outlet_state FOR UPDATE OF s`):** Serializes short inventory mutations per outlet while independent outlets proceed concurrently (`services/tx.py`). Combined with PostgreSQL `btree_gist` exclusion on `claims` as hard backstop. *Consequence:* Heavy synchronous work inside the lock (like `recompute_outlet_wait_estimates`) directly hurts write p95.
3. **Forced RLS + `tablepilot_runtime` (`NOBYPASSRLS`):** Every tenant table enforces `ENABLE` + `FORCE ROW LEVEL SECURITY` using transaction-local `app.current_outlet_id`. Migration `006` adds `WITH SET TRUE` for managed Postgres owners.
4. **Savepoint-wrapped command handler:** Allows `sweep_due_holds_and_offers()` expiries to commit even when the user's mutation fails with `AppError`.
5. **Same-origin Next.js `/api/v1` proxy:** Eliminates cross-site Vercel → Cloud Run cookie rejection so staff `HttpOnly; SameSite=Lax` cookies remain first-party.
6. **Revision-hint-only SSE:** Streams send only `{"type", "revision"}` hints and release DB connections before entering the stream loop, preventing PII leakage and pool exhaustion.
7. **Deterministic rules first, zero fabricated AI:** Availability, seating, wait ranges, compatible FIFO, and staffing recommendations are pure deterministic Python functions (`app/domain/`). Gemini (`gemini-helium`) is strictly read-only. Simulated integrations are never labeled `CONNECTED`.
8. **Single current decision overlay with immutable quotes (`R7`):** `queue_entries.quoted_wait_*` preserves the initial guest quote while `operational_decisions` computes live current status consistently across floor, waitlist, recommendations, walk-in preview, and guest status.
9. **No service-worker PII caching (`R6`):** Server PWA intentionally avoids caching guest names, contacts, or floor snapshots in a service worker.
10. **Raw SQL (`sqlalchemy.text`) instead of ORM models:** Reduces abstraction overhead and makes Postgres-specific features (`tstzrange`, `FOR UPDATE OF`, `ON CONFLICT`) explicit, at the cost of large service files (`actions_service.py` 2,195L) and no static column-name checking.
