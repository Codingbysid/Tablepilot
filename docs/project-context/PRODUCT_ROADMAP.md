# TablePilot AI — Product & Engineering Roadmap

Prioritized milestones based on the 2026-12-27 audit findings.

## Phase 1 — Correctness, Security & Onboarding Fixes (P0 Blockers, ~2–3 days)
- Fix `AUD-H01`: Persist `failed_attempts`/`locked_until` before raising `AppError(401)` (separate commit or nested handling in `auth.py` / `staff_auth_service.py`).
- Fix `AUD-H02`: Align `claims.owner_id` on `handle_seat_combination` with `_handle_reset_table` (release by `visit_id` or store `session_id`) + mark `queue_entries` `SEATED` when `queue_entry_id` is passed.
- Fix `AUD-H03`: Issue `tp_staff_session` cookie on `POST /v1/onboarding/start`, add rate limiting, and verify full Steps 1→6 browser flow.
- Fix `AUD-H04` & `AUD-H05`: Add mobile "More" nav drawer for managers/owners (`Sidebar.tsx`); move `high_chair` into `required_features` (`QuickEntryModals.tsx`).
- Fix `AUD-M04` & `AUD-M05` & `AUD-M06`: Enforce `session_version` in `/auth/me` and periodic SSE recheck; tighten CSRF when headers absent; lock invite row `FOR UPDATE`; add missing `009`/`008` constraints via migration `010`; fix captain `/publish` URL test & `test_two_hosts_cannot_seat_or_offer_same_table`.

## Phase 2 — R7 Performance & Operational Hardening (~3–5 days)
- Replace per-write `asyncpg.connect()` in `adapters/sse.py` with a dedicated pooled/reused publisher connection (or post-commit background task).
- Eliminate double `load_outlet_snapshot()` in `get_floor_snapshot()` and remove N+1 `combination_members` queries + `to_regclass` checks on hot paths.
- Move `recompute_outlet_wait_estimates()` off the `outlet_state` write lock (or compute incrementally / asynchronously via worker).
- Combine `set_tenant_context()` into 1 SQL round trip; add `@lru_cache` to `get_settings()`.
- Add lightweight `GET /v1/outlets/{id}/context` for non-floor pages; stop 5s idle `decisionTick` polling.
- Fix `tests/load/pilot_acceptance.py` fixed-deadline scheduling and `guest_sessions` simulation; re-run 15-min acceptance test targeting **Read p95 < 350ms, Write p95 < 750ms**.
- Schedule `worker/retention.py:run_retention_job()` in worker loop.

## Phase 3 — Forecast Accuracy, UX Polish & Pilot Readiness (~1–2 weeks)
- Fix `forecast_engine.py` / `intelligence_service.py` unit mismatches (cleaning tables vs. seats, `unmet_demand`, completed visit durations instead of open elapsed times).
- Replace hardcoded `"2027-01-09"` booking date, fix password login demo copy, gate SSE on `!authRequired` in `server/page.tsx`, use server clock for `"Synced"`.
- Build real UI & DB semantics for `queue_priority_overrides` (or remove override action until supported).
- Execute live staging migration test (empty + upgrade from `009`), restore drill, physical Android/iPhone/iPad testing, and automated axe scans across all 9 viewports.

## Phase 4 — Controlled Pilot & Real Data Collection (4+ weeks)
- Configure live IdP / password recovery, structured observability (OpenTelemetry + alerts), and Redis-backed rate limiting/fan-out once multi-instance load warrants it.
- Onboard 2–3 real Bengaluru outlets in shadow mode → supervised pilot (2 weeks baseline + 2 weeks assisted).
- Evaluate real turn-time & arrival predictions through `domain/evaluation.py` (I03 gate) before enabling any learned ML model.
- Enable live WhatsApp Cloud API and aggregator webhooks only after sandbox credentials and end-to-end verification pass.
