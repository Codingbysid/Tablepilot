# TablePilot AI — Known Issues & Audit Findings

Consolidated ledger combining **audit defects discovered during takeover**, **Phase 1 fixes applied (2026-12-27)**, and open `qa/r7/REMAINING_ISSUES.md` items.

## Fixed in Phase 1 (Correctness, Security & Migration 010)

| ID | File / Function | Resolution & Evidence |
| --- | --- | --- |
| **AUD-H01** | `apps/api/app/services/staff_auth_service.py`, `apps/api/app/api/v1/auth.py` | **FIXED (Phase 1):** `authenticate_staff_password()` now returns `{"__invalid_credentials__": True}` after updating `failed_attempts`/`locked_until`, allowing `db.begin()` to commit before `staff_password_login()` raises `401 INVALID_CREDENTIALS`. Verified by `test_password_lockout_persists_failed_attempts` (8x `401` → 9th returns `423 ACCOUNT_LOCKED`). |
| **AUD-H02** | `apps/api/app/services/r4_actions.py` | **FIXED (Phase 1):** `handle_seat_combination()` now inserts `claims` with `owner_id = sid` (matching `_handle_reset_table`), validates `queue_entry_id`, closes/releases any active offer, links `visits.queue_entry_id`, and marks `queue_entries.state = 'SEATED'`. Verified by `test_combo_reset_releases_all_visit_claims_and_reseats` (0 active `VISIT` claims + immediate re-seat `201`). |
| **AUD-H03** | `apps/api/app/api/v1/staff_admin.py` | **FIXED (Phase 1):** Added `_auth_rl` rate limit on `POST /v1/onboarding/start` and issued signed `tp_staff_session` cookie (`role="owner"`, `session_version=1`). Verified by Playwright E2E `e2e/r7_onboarding.spec.ts` (Steps 1→6 + activation, 3.5s). |
| **AUD-H04** | `apps/web/src/components/workspace/Sidebar.tsx` | **FIXED (Phase 1):** Mobile bottom nav now renders 3 primary items + accessible `"More"` drawer containing overflow routes (Floor Layout, Staff, Analytics, Integrations) and Sign out when `visibleItems.length > 4`. |
| **AUD-H05** | `apps/web/src/components/workspace/QuickEntryModals.tsx` | **FIXED (Phase 1):** Moved `high_chair` from `optional_preferences` to `required_features` in `walkin-preview`, `handleSeatNow`, and `handleAddToWaitlist`. |
| **AUD-M03** | `apps/api/app/worker/__main__.py` | **FIXED (Phase 1):** Scheduled `run_retention_job()` periodically in `worker_loop` (default `retention_interval_seconds=3600`) and added `--retention` CLI flag for `--once`. |
| **AUD-M04** | `apps/api/app/api/v1/auth.py`, `events.py`, `main.py`, `staff_admin.py`, `staff_auth_service.py` | **FIXED (Phase 1):** Enforced `session_version` in `/auth/me` (`test_auth_me_rejects_stale_session_version`); added 30s periodic membership/revocation check in SSE `outlet_events_stream`; tightened CSRF to reject cookie-auth writes with missing `Origin` and `Referer` while exempting non-staff-cookie routes (`test_cookie_auth_write_requires_origin_or_referer`); added `_auth_rl` on `/auth/invitations/accept` and `SELECT ... FOR UPDATE` in `accept_invitation()`. |
| **AUD-M05** | `apps/api/migrations/versions/010_r7_integrity_constraints.py` | **FIXED (Phase 1):** Added composite FKs on `queue_priority_overrides` (`(outlet_id, queue_entry_id)`, `(outlet_id, table_id)`), `CHECK` on `staff_invitations.role`, `UNIQUE` on `staff_invitations.token_digest`, and composite FK on `service_tasks (outlet_id, session_id) -> table_sessions(outlet_id, id)` with clean downgrade. Verified `upgrade head` → `downgrade -1` → `upgrade head` on `tablepilot_test` and `upgrade head` on `tablepilot`. |
| **AUD-M06** | `tests/test_r7_operational_decisions.py`, `qa/r7/SIMULATIONS/r7_workflow_audit.py`, `tests/test_r7_concurrency.py` | **FIXED (Phase 1):** Fixed captain publish URL from `/floor-draft/publish` to `/publish` with `Idempotency-Key` asserting `403`; properly awaited inner `seat()` in `test_two_hosts_cannot_seat_or_offer_same_table` asserting `409`. |
| **AUD-M07 (partial)** | `apps/web/src/app/book/[slug]/page.tsx`, `apps/api/app/api/v1/bookings.py`, `apps/api/app/services/booking_service.py` | **FIXED (Phase 1 — default date only):** Replaced hardcoded `"2027-01-09"` with optional `date` query parameter on `GET /v1/public/{slug}/availability`, defaulting to the outlet's current local service date (`res.data.service_date`). |
| **AUD-H06** | `apps/web/src/app/staff/[outletId]/floor/page.tsx` | **FIXED (Final R7):** `selectTable()` now preserves `selectedPartyRef` when a `WAITING` queue party is selected and the host clicks a `READY` targetable table (canvas or recommendation chip). Verified by Playwright E2E `e2e/reference_demo.spec.ts` (2/2 passing). |
| **AUD-M01** | `apps/api/app/domain/operational_decisions.py`, `decision_service.py`, `operations_service.py` | **FIXED (Final R7):** Loaded latest `queue_priority_overrides` via `LEFT JOIN LATERAL`, added `MANAGER_PRIORITY_OVERRIDE` priority class ranked ahead of `WAITING_WALKIN` (below checked-in reservations and acknowledged offers), updated `party_is_earlier()`, and verified by `test_priority_override_elevates_queue_rank`. |
| **AUD-M02** | `apps/api/app/domain/forecast_engine.py`, `intelligence_service.py` | **FIXED (Final R7):** Converted cleaning tables to seats via `avg_seats_per_table`, computed `unmet_demand` before mutating `occupied`, replaced monotonic cleaning count with a decay ring buffer sized by `ceil(reset_minutes / interval_minutes)`, sampled durations only from completed visits, scheduled per-session expected departures (conservative bucket-0 floor `max(1, rem // 15)`), and decremented `remaining_occ`. Verified by unit tests. |
| **AUD-M07** | `apps/web/src/app/staff/login/page.tsx`, `server/page.tsx`, `owner/page.tsx` | **FIXED (Final R7):** Hid demo badge and role label in password login mode; gated `/server` SSE on `!authRequired`; removed pre-filled fake `BILL-101` CSV in `/owner` (placeholder only). |
| **R7-O01** | `adapters/sse.py`, `adapters/db.py`, `core/config.py`, `services/{tx,operations_service,actions_service,r4_actions}.py`, `worker/runner.py`, `api/v1/operations.py`, `apps/web/.../floor/page.tsx` | **FIXED (Phase 2):** Pooled `pg_notify` publisher, single-round-trip `set_tenant_context()`, cached `get_settings()`, batched `combination_members`, bounded `services` window, removed hot-path `to_regclass`, deduplicated `get_floor_snapshot()`, coalesced post-commit `schedule_wait_recompute(flag_overruns=False)`, added lightweight `GET /v1/outlets/{id}/context`, removed 5s idle `decisionTick`. Full 15m open-loop load test: **Read p95 `256.82ms` (< 500ms), Write p95 `321.25ms` (< 1,000ms), `18,000/4,500` exact (`0` missed, `0` dropped, `0` timeouts, `0` 5xx)**. |
| **AUD-L01 (partial)** | `apps/api/app/core/config.py` | **FIXED (Phase 2 — `get_settings` caching):** Added `@lru_cache(maxsize=8)` keyed by env overrides with `cache_clear()` hook. *(In-memory rate limiter remains per process.)* |
| **AUD-L02** | `tests/load/pilot_acceptance.py`, `tests/load/multi_instance_sse.py` | **FIXED (Phase 2):** Fixed-deadline open-loop scheduling (`0` missed ticks, exact `18,000/4,500`), raised `httpx.Limits(200/100)`, removed hardcoded `guest_sessions=100`, non-blocking queue reconcile, fixed `"AVAILABLE"` → `"READY"`, separated `pg_notify_arrival_ms` (`270.27ms`) vs `second_client_floor_fetch_ms` (`31.85ms`). |
| **AUD-L03 (partial)** | `apps/web/src/app/staff/[outletId]/floor/page.tsx` | **FIXED (Phase 2 — idle `decisionTick`):** Removed the 5-second idle `decisionTick` polling loop (relies on SSE + 10s fallback). *(Browser sync clock, 8-KPI 6-col wrap, and `/owner` pre-filled demo CSV remain open.)* |

## Open High Severity

*None remaining in R7 scope.*

## Open Medium Severity

| ID | File / Function | Root Cause & Impact |
| --- | --- | --- |
| **R7-O02** | `tests/benchmarks/r7_forecast_validation.py` | **Forecast accuracy UNVERIFIED:** Cold start (`observations=1`); no field MAE/WAPE/calibration data. |
| **R7-O03** | `services/integrity_service.py` | **Repair path is dry-run only:** `GET /integrity-repair` never mutates. |
| **R7-O04..O08** | `qa/r7/REMAINING_ISSUES.md` | Stacked mobile host view; 100-table live host floor not captured; non-dinner simulation profiles unverified; physical devices & live IdP/partner sandboxes blocked. |

## Open Low Severity

| ID | File / Issue | Summary |
| --- | --- | --- |
| **AUD-L01 (remaining)** | `core/rate_limit.py` | Rate limiter is in-memory per process (`get_settings()` caching fixed in Phase 2). |
| **AUD-L03 (remaining)** | `floor/page.tsx`, `owner/page.tsx` | Sync clock uses browser wall clock; 8 KPI cards wrap in 6-col grid; `/owner` pre-fills demo CSV (5s idle `decisionTick` fixed in Phase 2). |
| **R7-O09..O12** | `auth.py:249`, `qa/r7/REMAINING_ISSUES.md` | `/auth/demo-outlets` lists leftover `NEW-*` onboarding outlets (including `NEW-8279 · E2E Bistro my62swar` created by `e2e/r7_onboarding.spec.ts` in dev DB); dinner-end leaves unclosed waiting/late entries; no automated axe scan beyond A10 360px guest check. |
