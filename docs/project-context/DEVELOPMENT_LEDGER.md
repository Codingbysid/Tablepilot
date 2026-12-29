# TablePilot AI — Development Ledger

Chronological milestone log across phases (newest first).

| Date | Phase | Summary | Migration | Key Evidence |
| --- | --- | --- | --- | --- |
| 2026-12-29 | **R9** | Controlled Pilot Readiness: `pilot_mode`/`is_synthetic`, `SHADOW` guards, Pre-Activation Gate, CSV reservation import (`NEEDS_REVIEW` conflict routing), Baseline vs Assisted pilot metrics, production homepage cleanup, reconciled benchmark report & 8 restaurant pilot playbooks | `013_r9_pilot_readiness` | `test_r9_pilot_readiness.py`, `e2e/r9_pilot_tooling.spec.ts`, `e2e/r9_browser_sync_latency.spec.ts` (p50 `170ms`, p95 `311ms`) |
| 2026-12-29 | **R8** | Command Centre, R8.1 predictive risk detection (Kaplan-Meier + stage-aware rules), R8.2 bounded reassignment optimizer & atomic swap, alert ack/snooze, end-of-service closeout, natural timeline sorting, mobile reservation cards (`360px`/`390px`) | `012_r8_command_centre` | `test_r8_1_reservation_risk.py`, `test_r8_2_reassignment.py` (`0.05–0.65ms` up to 100 tables), `test_r8_command_centre.py`, `e2e/r8_command_centre_and_mobile.spec.ts` |
| 2026-12-29 | **R7.6 & R7.7** | Compatible-FIFO queue priority enforcement + override modal, accurate reservation delay & outcome attribution, policy `late_grace_minutes` UI, flaky screenshot fixes, `test_outlet_switch.py` hygiene | `011_r7_7_analytics_attribution` | `pytest` 140/140, Playwright 22/22, live deploy `bef42f4` |
| 2026-12-28 | **R7.4 & R7.5** | Multi-host reservation optimistic concurrency (`409 RESERVATION_VERSION_CONFLICT`), elapsed-window guard (`422`), reservations SSE sync, `/api/v1/[...path]` route handler proxy | `010_r7_integrity_constraints` | `pytest` 126/126, CI run `52261482255` |
| 2026-12-28 | **R7.3** | GitHub Actions CI, mobile host tabs, server sync clock, 100-table host canvas check, live Gemini probe | `010_r7_integrity_constraints` | CI run `52231808766` |
| 2026-12-27 | **Phase 1 & 2** | `AUD-H01..H06`, `AUD-M01..M07`, pooled `pg_notify`, single-round-trip tenant context, 15m open-loop load hardening (`256.82ms / 321.25ms`) | `010_r7_integrity_constraints` | `pilot_acceptance.py` `18,000/4,500`, 0 dropped |
