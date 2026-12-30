# TablePilot AI — Test Coverage Matrix

Updated after **R9.1.1 Final Pilot Stabilisation** on 2026-12-30 on `main`.

## Verification Matrix

| Suite / Check | Source | Status | Duration / Metric | Executed Here? |
| --- | --- | --- | --- | :---: |
| `alembic upgrade head` | `apps/api/migrations/` | **PASS** | `015_r9_1_1_revocation_trigger (head)` (`014→015→014→015` round-trip verified on `tablepilot_test` & dev DB upgraded) | **Yes** |
| `ruff check .` | `apps/api` | **PASS** | 0 errors | **Yes** |
| `mypy app` | `apps/api` | **PASS** | 71 source files, 0 issues | **Yes** |
| `eslint . --max-warnings=0` | `apps/web` | **PASS** | 0 warnings, 0 errors | **Yes** |
| `tsc --noEmit` | `apps/web` | **PASS** | 0 errors | **Yes** |
| `next build` | `apps/web` | **PASS** | Next.js 15.5.31 (`NEXT_PUBLIC_API_URL=/api/v1`) | **Yes** |
| `pytest` (R9.1.1 + R9.1 targeted) | `tests/` | **PASS** | **22/22** in 15.15s (direct-DB SSE revocation notify latency `6.2ms`) | **Yes** |
| `pytest -q ../../tests` | `tests/` | **PASS** | **180/180** in 255.13s | **Yes** |
| Playwright Chromium (`r9_1_onboarding_login.spec.ts`, demo disabled) | `apps/web/e2e/` | **1/1 PASS** | 14.9s (`E2E_DEMO_CLOCK_ENABLED=false`) | **Yes** |
| Playwright Chromium (full suite) | `apps/web/e2e/` | **26/26 PASS** | Full run in 3.2m (R9 sync latency `p50=250ms`, `p95=504ms`, `max=504ms`) | **Yes** |
| GitHub Actions CI | `.github/workflows/ci.yml` | **PASS** | Run `52261482255`, backend + frontend | **Yes** |
| Production smoke | `https://tablepilot-web.vercel.app` | **PASS** | On `bd98805`: password login and secure cookie, context, reservations, assistant write, SSE connected + keepalive through the route handler. Version-conflict and elapsed-window responses were not exercised in production | **Yes** |
| `pilot_acceptance.py` 15m open-loop (Phase 2) | `tests/load/` | **PASS** | `18,000/4,500`, read p95 `256.82ms`, write p95 `321.25ms`, 0 missed/dropped/timeouts/5xx | Prior session |
| `multi_instance_sse.py` (Phase 2) | `tests/load/` | **PASS** | `target_table="T1"`, `pg_notify_arrival_ms=270.27ms`, `floor_fetch=31.85ms`, cross-outlet `403` | Prior session |
| `r7_forecast_validation.py` | `tests/benchmarks/` | **UNVERIFIED** | `observations=1`, `COLD_START` | No (JSON) |

## Regression Tests Added Across R7 Hardening
- `test_password_lockout_persists_failed_attempts` (`AUD-H01`)
- `test_combo_reset_releases_all_visit_claims_and_reseats` (`AUD-H02`)
- `e2e/r7_onboarding.spec.ts` (`AUD-H03`)
- `test_auth_me_rejects_stale_session_version`, `test_cookie_auth_write_requires_origin_or_referer` (`AUD-M04`)
- `test_priority_override_elevates_queue_rank` (`AUD-M01`)
- `test_forecast_engine_units_unmet_and_cleaning_decay`, `test_forecast_cleaning_queue_decays_after_departures` (`AUD-M02`)
- `tests/test_r7_4_reservation_consistency.py`, `tests/test_r7_5_lifecycle_and_conflicts.py` (stale versions, elapsed windows, lifecycle)
- `e2e/r7_4_dual_host.spec.ts` (two hosts on one reservation)
- `tests/test_gemini_probe.py` (CONNECTED only after live probe)
- `tests/test_r7_6_queue_enforcement.py` (Compatible-FIFO enforcement, override role/reason, hard constraints)
- `e2e/r7_6_priority_override.spec.ts` (host inline block vs manager override modal)
- `tests/test_r7_7_analytics_and_contract.py` (no-show, on-time, late, early, arrived-left, unknown-arrival direct seat, full reservation contract)
- `e2e/r7_screenshots.spec.ts`, `e2e/r7_screenshots_remaining.spec.ts` (scoped M7 locator, `M8 + M9` combo after freeing M8, split offline→online vs manual Retry sync)
- `tests/test_r9_1_pilot_stabilisation.py` (R9.1 H-01, H-02, H-03, M-01, M-02, M-03 — 11 tests)
- `e2e/r9_1_onboarding_login.spec.ts` (R9.1 P0-01, M-04, L-01, L-02 + R9.1.1 demo-disabled `outlet-code-badge` & Owner→Floor check)
- `tests/test_r9_1_1_stabilisation.py` (R9.1.1 H-01 calendar reconciliation & booking conflict flagging, M-01 7 malformed actions → 422, M-02 duplicate/empty shift names, M-03 direct-DB `session_version` revocation notify `6.2ms`)

## Remaining Gaps
- Scheduled `run_retention_job()` trigger test inside `worker_loop`.
- Field forecast calibration (`R7-O02`).
- Automated axe scan beyond A10 360px guest check.
- Live browser DOM paint latency over multi-instance SSE.
- `asyncio_default_fixture_loop_scope` pytest deprecation warning.
- Production guest booking for the current calendar date while seeded BLR services remain on `2027-01-09` (`PROD-BOOK-01`).
