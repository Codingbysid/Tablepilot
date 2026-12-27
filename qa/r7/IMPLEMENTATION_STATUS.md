# R7 implementation ledger

Canonical measured results: [TEST_RESULTS.csv](TEST_RESULTS.csv).  
Branch: `feature/r7-restaurant-intelligence`.  
R6.1 checkpoint: `9dca798a1226270ee4f77caf494fd880f050ca51`.

## R7.1 — Single source of truth for wait times

- **Original defect:** Waitlist cards could show a stored 15–25 minute quote while the selected-party panel said Ready now / M7.
- **Root cause:** Floor, waitlist, recommendation, walk-in preview and guest status each used different stored or recomputed estimates.
- **Implementation:** Shared `operational_decisions` + `decision_service` overlay. Current status, quoted wait, recommended tables and explanations are computed once per snapshot and reused. Offered parties keep the offer table. Missing waits no longer fall back to 0 minutes. Decision TTL is 45 seconds.
- **Changed files:** `operational_decisions.py`, `decision_service.py`, `operations_service.py`, `r4_queries.py`, floor/waitlist/queue status UI, `workspaceTypes.ts`.
- **New tests:** `test_floor_and_recommendation_share_current_wait`, `test_quoted_wait_survives_recompute`, `test_clock_advance_recomputes_without_queue_write`, `test_offered_party_keeps_offer_table_and_does_not_claim_ready_now`, `e2e/r7_wait_consistency.spec.ts`.
- **Test results:** PASS. Live BLR-03: Meera Ready now M7, quoted 15–25; Kavya Offered G5.
- **Remaining limitations:** Guest public queue still depends on the same backend decision fields; last-sync clock uses browser time, not the demo service clock.
- **Evidence:** Screenshots 05, 06, 09; workflow audit step 13.
- **Final status:** PASS

## R7.2 — Intelligent queue prioritisation

- **Original defect:** A compatible free table could be identified without establishing which waiting party should receive it.
- **Root cause:** Recommendation paths scored tables without compatible FIFO, accessibility preservation or skip accounting.
- **Implementation:** Deterministic `queue_fairness` with compatible FIFO, combination/accessibility look-ahead, skip increments only on lost feasible opportunities, and manager override that cannot bypass hard constraints.
- **Changed files:** `queue_fairness.py`, `staff_admin.py` priority override, waitlist/context explanations.
- **New tests:** compatible FIFO, equal-party FIFO, accessible preservation, combination protection, skip recording, override capacity block.
- **Test results:** PASS on deterministic fixtures. Audit: later 2-top READY_NOW while earlier 6-top WAIT.
- **Remaining limitations:** Live Saturday dinner skip-review UX was not separately filmed beyond existing review thresholds.
- **Evidence:** [QUEUE_FAIRNESS_REPORT.md](QUEUE_FAIRNESS_REPORT.md)
- **Final status:** PASS

## R7.3 — Predictive seating and reservation protection

- **Original defect:** Seating advice did not consistently protect reservations or explain rejected tables.
- **Root cause:** Immediate feasibility was used without a shared ranked recommendation object.
- **Implementation:** Ranked feasible options from the existing planner, reservation protection, combination seating, and recommendation invalidation after another host takes the table. Predicted departure does not free a table.
- **Changed files:** `operational_decisions.py`, `operations_service.py`, ContextPanel, FloorCanvas highlighting.
- **New tests:** `test_recommendation_invalid_after_table_taken`, combination lifecycle tests, allocation benchmark.
- **Test results:** PASS for deterministic recommendations. Benchmark is fixture-only and does not claim a live improvement.
- **Remaining limitations:** Full R6.1 vs FIFO vs R7 dinner simulation comparison with wait percentiles was not executed as a live service replay.
- **Evidence:** [SEATING_OPTIMISATION_REPORT.md](SEATING_OPTIMISATION_REPORT.md), screenshot 06 and 16.
- **Final status:** PARTIAL

## R7.4 — Restaurant UI/UX overhaul

- **Original defect:** 40-table floor readability, contradictory wait labels, combination identity, and host/server operational density.
- **Root cause:** SVG aspect-ratio letterboxed the published geometry; offered parties reused Ready-now copy; table selection left a party selected.
- **Implementation:** Floor SVG fills the container from published geometry; waitlist/context share current status; combination panel names M8+M9; table selection clears party selection; mobile/server bottom padding increased; manager transfer vs analytics copy distinguished.
- **Changed files:** FloorCanvas, ContextPanel, floor/waitlist/staff/owner/server pages, ApplicationShell.
- **New tests:** r7 wait consistency; screenshot capture specs; existing r3/r4/r6 viewport tests.
- **Test results:** Chromium/Firefox/WebKit regression PASS. Screenshots 01–34 captured from the running app.
- **Remaining limitations:** Mobile host remains stacked rather than three-region. 100-table live host floor was not screenshot-tested. Automated axe coverage is limited to the existing 360px guest check. Dinner-end still shows waiting parties and late reservations.
- **Evidence:** [UI_UX_AUDIT.md](UI_UX_AUDIT.md), [ACCESSIBILITY_REPORT.md](ACCESSIBILITY_REPORT.md), `qa/r7/SCREENSHOTS/`.
- **Final status:** PARTIAL

## R7.5 — Demand forecasting and staffing intelligence

- **Original defect:** Historical shift median was spread uniformly and occupancy was not carried forward.
- **Root cause:** Interval estimates did not start from current occupied covers/tables.
- **Implementation:** Occupancy-carrying buckets, explicit cold-start modes, heatmap with actual-now labels, staffing recommendations from live coverage. Cleaning tables are not counted as dining covers.
- **Changed files:** `forecast_engine.py`, `intelligence_service.py`, owner heatmap UI, staff transfer confirmation.
- **New tests:** occupancy carry, forecast occupancy matches floor, staffing transfer audit.
- **Test results:** Forecast mode BOOKED_ONLY / COLD_START on demo data. MAE/WAPE UNVERIFIED.
- **Remaining limitations:** Insufficient chronological history for calibration. Fixture performance is not field evidence.
- **Evidence:** [FORECAST_VALIDATION.md](FORECAST_VALIDATION.md), [STAFFING_VALIDATION.md](STAFFING_VALIDATION.md), screenshot 23–25.
- **Final status:** PARTIAL

## R7.6 — Staff authentication and onboarding

- **Original defect:** Demo role selector is insufficient for a real restaurant.
- **Root cause:** No password credentials, invitations, deactivation or onboarding gate.
- **Implementation:** PBKDF2-SHA256 credentials, invitations, deactivation/session_version, permission matrix, onboarding that blocks live queue until activation, captain fixture, production 404 for demo login/clock.
- **Changed files:** `passwords.py`, `staff_auth_service.py`, `onboarding_service.py`, `staff_admin.py`, login/onboarding UI, migration 009.
- **New tests:** password login/deactivation, captain publish forbidden, onboarding blocks activation, missing booking start returns 422.
- **Test results:** Local password path PASS. Live identity provider BLOCKED (none configured).
- **Remaining limitations:** Account recovery depends on a future configured provider. Demo selector remains in local/demo mode.
- **Evidence:** [AUTHENTICATION_REPORT.md](AUTHENTICATION_REPORT.md), screenshots 01–02, 21.
- **Final status:** PARTIAL

## R7.7 — Database and dinner simulation integrity

- **Original defect:** Dinner simulation counters for combo seating, cleaning completion and queue skips were reported as zero.
- **Root cause:** Scenario paths were not guaranteed and counters were not derived from successful actions.
- **Implementation:** Simulation now exercises combo seat, skips and cleaner resets. Read-only integrity report plus dry-run repair preview. Migration 009.
- **Changed files:** `test_r1_r6_integration_audit.py`, `test_r7_simulation_integrity.py`, `integrity_service.py`, migration 009.
- **New tests:** combo/cleaning/skip/stale command/withdraw/duplicate transfer.
- **Test results:** Dinner sim PASS, revision 71, combo_seated=1, queue_skipped=5, cleaning_tasks_completed=6.
- **Remaining limitations:** Additional named profiles (quiet lunch, surge, network disruption) were not all independently run. Repair apply path is dry-run only.
- **Evidence:** [DATABASE_INTEGRITY.md](DATABASE_INTEGRITY.md), [MIGRATION_REPORT.md](MIGRATION_REPORT.md)
- **Final status:** PARTIAL

## R7.8 — Performance and multi-instance SSE

- **Original defect:** Prior load evidence was a 15-second smoke test.
- **Root cause:** No open-loop 15-minute acceptance harness or cross-instance visibility measurement.
- **Implementation:** Separate 15-minute open-loop harness, two-instance SSE probe, 50-way concurrency tests. Consistency was not weakened.
- **Changed files:** `tests/load/pilot_acceptance.py`, `tests/load/multi_instance_sse.py`, `test_r7_concurrency.py`, SSE adapter.
- **New tests:** 50 concurrent holds/seats/offers/resets/transfers/edits/publishes.
- **Test results:** 15-minute run completed with 0 dropped/timeouts, but read p95 665.16 ms and write p95 1195.5 ms missed targets. 90s smoke met p95. SSE second-client visibility 57.45 ms.
- **Remaining limitations:** Pilot p95 targets not met on the 15-minute run. Redis was not introduced.
- **Evidence:** [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md), [MULTI_INSTANCE_SSE_REPORT.md](MULTI_INSTANCE_SSE_REPORT.md), [CONCURRENCY_REPORT.md](CONCURRENCY_REPORT.md)
- **Final status:** PARTIAL

## R7.9 — Device and partner integration readiness

- **Original defect:** Browser/device coverage and honest integration state were incomplete.
- **Root cause:** Simulated partners could be confused with live connections; Gemini configured-unverified was shown too optimistically.
- **Implementation:** Integration health view; simulated partners stay SIMULATED; Gemini is DEGRADED unless live-verified. Playwright Chromium/Firefox/WebKit.
- **Changed files:** integrations page, `staff_admin.py` health, Sidebar.
- **New tests:** `test_integration_health_never_marks_simulated_connected`.
- **Test results:** Three browser engines PASS. Physical devices BLOCKED. Live partner sandboxes BLOCKED.
- **Remaining limitations:** Emulation is not physical-device verification.
- **Evidence:** [MOBILE_REPORT.md](MOBILE_REPORT.md), [DEVICE_TEST_CHECKLIST.md](DEVICE_TEST_CHECKLIST.md), [PARTNER_INTEGRATION_STATUS.md](PARTNER_INTEGRATION_STATUS.md)
- **Final status:** PARTIAL

## R7.10 — Final independent audit

- **Original defect:** Required 40-step restaurant workflow evidence.
- **Root cause:** Implementation tests alone are not an independent audit.
- **Implementation:** API workflow audit plus live browser checks against disposable local Postgres. Booking 500 from a missing `start_utc` now returns 422. Server meal-stage audit uses a MAIN table.
- **Changed files:** `qa/r7/SIMULATIONS/r7_workflow_audit.py`, `actions_service.py`.
- **New tests:** missing start validation; audit script.
- **Test results:** 26/26 API steps PASS. Browser verified host floor, Meera/Kavya wait consistency, combination label.
- **Remaining limitations:** Not every one of the 40 steps has a dedicated screenshot and database dump. See [RESTAURANT_WORKFLOW_RESULTS.md](RESTAURANT_WORKFLOW_RESULTS.md).
- **Evidence:** `qa/r7/SIMULATIONS/workflow_audit.json`, [FULL_AUDIT_REPORT.md](FULL_AUDIT_REPORT.md)
- **Final status:** PARTIAL
