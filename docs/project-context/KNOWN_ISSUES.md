# TablePilot AI — Known Issues & Audit Findings

Consolidated ledger combining **audit defects discovered during takeover**, **Phase 1 fixes applied (2026-12-27)**, **R7.3 pilot-readiness fixes (2026-12-28)**, **R7.6 queue enforcement & R7.7 analytics attribution (2026-12-29)**, and remaining open items.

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
| **AUD-L03 (partial)** | `apps/web/src/app/staff/[outletId]/floor/page.tsx` | **FIXED (Phase 2 — idle `decisionTick`):** Removed the 5-second idle `decisionTick` polling loop (relies on SSE + 10s fallback). *(8-KPI 6-col wrap and `/owner` pre-filled demo CSV remain open. Sync clock moved to server `as_of_utc` in R7.3.)* |

## Fixed in R7.3 (Pilot Readiness, 2026-12-28)

| ID | File / Function | Resolution & Evidence |
| --- | --- | --- |
| **CI** | `.github/workflows/ci.yml` | GitHub Actions runs API ruff/mypy/pytest against PostgreSQL 16 + `btree_gist` and web lint/typecheck/build. `main` SHA `a4ce6dd` CI run `52231808766` succeeded (backend + frontend). |
| **R7-O04 (mobile host)** | `apps/web/src/app/staff/[outletId]/floor/page.tsx` | Host workspace now uses Floor / Queue / Alerts tabs below 768px. Playwright `e2e/r73_pilot_readiness.spec.ts` asserts no horizontal overflow at 390×844. |
| **R7-O04 (100-table host)** | `e2e/r73_pilot_readiness.spec.ts` | Manager publishes a 100-table layout and the host canvas renders 100 non-overlapping table nodes, then reset restores the 40-table BLR-03 fixture. |
| **R7-O11 / AUD-L03 sync clock** | `floor/page.tsx`, `server/page.tsx`, `ConnectionStatus.tsx` | Last sync uses snapshot `as_of_utc` rather than the browser wall clock. Recommendation expiry also compares against server `as_of_utc`. |
| **Gemini health** | `apps/api/app/adapters/gemini_probe.py`, `staff_admin.py` | Gemini is `CONNECTED` only after a live `models.list()` probe. Production integrations health returned Gemini `CONNECTED` / `live-verified` and WhatsApp `SIMULATED` / `fake`. |
| **Production login 404** | `apps/web/src/app/staff/login/page.tsx` | Production login no longer calls `/auth/demo-outlets` when `demo_features_enabled=false`. Live `/staff/login` fetched `/health` 200 and made no demo-outlets request. |
| **Offer T3 race** | `floor/page.tsx`, `e2e/reference_demo.spec.ts` | A waiting party stays selected if the host clicks a table that is still `CLEANING` while reset completes; the reference demo waits for `Completed: reset table` before offering T3. |

## Fixed in R7.6 & R7.7 (Queue Enforcement, Override Modal & Analytics Attribution, 2026-12-29)

| ID | File / Function | Resolution & Evidence |
| --- | --- | --- |
| **R7.6 (queue jump prevention)** | `services/queue_enforcement.py`, `actions_service.py`, `r4_actions.py` | Authoritative Compatible-FIFO enforcement inside `outlet_state FOR UPDATE` across `issue_offer`, `seat_queue`, `seat_walkin`, and `seat_combination`. Blocks displacement with `409 QUEUE_PRIORITY_VIOLATION` (`displaced_parties`, `override_required: true`), restricts override to `manager`/`owner`/`captain` with required reason, and logs `QUEUE_PRIORITY_OVERRIDE`. Hard constraints run first. Verified by `tests/test_r7_6_queue_enforcement.py`. |
| **R7.6 (override modal UI)** | `floor/page.tsx`, `ContextPanel.tsx`, `QuickEntryModals.tsx`, `ConfirmationDialog.tsx` | Structured `runAction` error propagation surfaces `priority-override-dialog` for managers/owners/captains (showing target table(s), displaced parties, required reason input) and inline `priority-blocked-alert` without override button for hosts. Verified by Playwright `e2e/r7_6_priority_override.spec.ts`. |
| **R7.7 (migration 011)** | `apps/api/migrations/versions/011_r7_7_analytics_attribution.py` | Made `visits.arrived_at` nullable, widened `visits.status` CHECK with `ARRIVED_LEFT` and `UNABLE_TO_HONOUR`, added nullable attribution columns (`arrival_observed`, `guest_lateness_minutes`, `post_arrival_wait_minutes`, `schedule_lateness_minutes`, `disposition`). No fabricated historical timestamps. Round-trip verified on `tablepilot_test`. |
| **R7.7 (timestamp & outcome attribution)** | `actions_service.py`, `r4_actions.py`, `intelligence_service.py`, `reporting.py`, `owner/page.tsx` | No-shows and unknown-arrival direct seats record `arrived_at = NULL`, `arrival_observed = false`, never fabricating `0`-min delay. Arrived-then-cancelled and new `mark_arrived_left` record `ARRIVED_LEFT` failures with `on_time_seated = false` when eligible. `on_time_seating_pct` uses observed-arrival eligible denominator only (`value = None`, `completeness = "UNAVAILABLE"` when denominator is 0). Owner dashboard separates measured restaurant delay (median/p90/p95), schedule lateness, coverage denominators, and explicit outcome counts. Verified by `tests/test_r7_7_analytics_and_contract.py` (9/9). |
| **Hardcoded 10m grace UI** | `reservations/page.tsx`, `ContextPanel.tsx`, `operations_service.py`, `r4_queries.py` | Exposed `policy.late_grace_minutes` on `/floor`, `/context`, and `/reservations`; replaced hardcoded `>= 10` late thresholds with policy grace. |
| **Flaky screenshot specs** | `e2e/r7_screenshots.spec.ts`, `e2e/r7_screenshots_remaining.spec.ts` | Scoped `Recommended table: M7` locator, reset BLR-03 fixture cleanly, departed/reset occupied `M8` before `M8 + M9` combo assertion, handled R7.6 override dialog, and separated automatic offline→online recovery from manual `Retry sync` click via `page.route`. |
| **Test DB hygiene** | `tests/test_outlet_switch.py` | Added `try ... finally` cleanup for temporary `blr01-host` memberships/credentials inserted into `BLR-02`/`BLR-03`. |

## Fixed in R8 & R9 (Command Centre, Atomic Reassignment & Pilot Readiness, 2026-12-29)

| ID | File / Function | Resolution & Evidence |
| --- | --- | --- |
| **R8.1 (risk detection)** | `domain/reservation_risk.py` | Honest dual-mode estimator (`EMPIRICAL_SURVIVAL` Kaplan-Meier when `n>=20` else `DETERMINISTIC_RULES`), max-component combination readiness, assigned-table vs fulfilment risk, zero uncalibrated percentages. |
| **R8.2 (atomic reassignment)** | `domain/reassignment_optimizer.py`, `services/reassignment_service.py`, `migrations/012` | Bounded solver (`0.05–0.65ms` at 10–100 tables), direct move (`host+`) & 2-booking swap (`manager+`), single `SAVEPOINT` all-or-nothing swap with `assert_booking_version` + `SUPERSEDED` on conflict. |
| **R8.3 (mobile & timeline)** | `ReservationTimeline.tsx`, `reservations/page.tsx`, `EndOfServiceModal.tsx` | Natural numeric sorting (`T1..T10`), interactive block popover (no dead buttons), mobile reservation cards (`md:hidden`, zero overflow at `360px`/`390px`), persistent alert ack/snooze, end-of-service closeout without auto-cancel. |
| **R9 (pilot tooling & CSV import)** | `pilot_mode_service.py`, `reservation_import_service.py`, `api/v1/pilot.py`, `migrations/013`, `ReservationImportModal.tsx`, `owner/page.tsx`, `app/page.tsx` | Outlet `pilot_mode`/`is_synthetic`, strict `SHADOW` mode blocks (`403 SHADOW_MODE_BLOCKED` & `SUPPRESSED_SHADOW_MODE`), 5-check Pre-Activation Gate (`409 ACTIVATION_GATE_FAILED`), idempotent CSV import routing conflicts to `NEEDS_REVIEW`, Baseline vs Assisted metrics comparison, production homepage cleanup, reconciled `qa/r9/BENCHMARK_REPORT.md` & 8 guides in `docs/pilot/`. |
| **CI tie-break flake** | `tests/test_r7_operational_decisions.py` | Advanced demo clock 1m between `Party A` and `Party B` in `test_later_compatible_offer_records_eligible_skip`. |
| **Seed reset hygiene** | `scripts/seed_demo.py`, `scripts/seed_blr03.py` | Added R8/R9 tables to reset clearing list before `bookings` and reset `pilot_mode='DEMO', is_synthetic=true` for `BLR-01..03`. |

## Open High Severity

*None remaining in R7 scope.*

## Open Medium Severity

| ID | File / Function | Root Cause & Impact |
| --- | --- | --- |
| **R7-O02** | `tests/benchmarks/r7_forecast_validation.py` | **Forecast accuracy UNVERIFIED:** Cold start (`observations=1`); no field MAE/WAPE/calibration data. |
| **R7-O03** | `services/integrity_service.py` | **Repair path is dry-run only:** `GET /integrity-repair` never mutates. |
| **R7-O05..O08** | `qa/r7/REMAINING_ISSUES.md` | Independent full onboarding activation audit, non-dinner simulation profiles, physical devices, and live IdP/partner sandboxes remain unverified or blocked. |
| **PROD-BOOK-01** | `apps/web/src/app/book/[slug]/page.tsx`, production `services` | With `DEMO_CLOCK_ENABLED=false`, guest booking defaults to the calendar date. Production BLR fixtures currently have dinner services on `2027-01-09`, so `2026-12-28` returns `CLOSED_FOR_DATE`. API availability for `2027-01-09` returned 15 slots. |

## Open Low Severity

| ID | File / Issue | Summary |
| --- | --- | --- |
| **AUD-L01 (remaining)** | `core/rate_limit.py` | Rate limiter is in-memory per process (`get_settings()` caching fixed in Phase 2). |
| **AUD-L03 (remaining)** | `floor/page.tsx`, `owner/page.tsx` | 8 KPI cards wrap in 6-col grid; `/owner` pre-fills demo CSV. |
| **R7-O09..O12** | `auth.py:249`, `qa/r7/REMAINING_ISSUES.md` | Local `/auth/demo-outlets` can still list leftover `NEW-*` onboarding outlets in the dev DB; dinner-end leaves unclosed waiting/late entries; no automated axe scan beyond A10 360px guest check. |
| **WORKER-LOG-01** | `apps/api/app/worker/__main__.py` | Production worker ticks about every 10s and refreshes BLR-03 waiting estimates, but logs a tick only when holds expire, wait values change, or outbox work is processed. Startup currently logs only `Starting TablePilot worker loop`. |
