# TablePilot AI — Test Coverage Matrix

Updated after **R8 Command Centre & R9 Controlled Pilot Readiness** on 2026-12-29 on `main`.

## Verification Matrix

| Suite / Check | Source | Status | Duration / Metric | Executed Here? |
| --- | --- | --- | --- | :---: |
| `alembic upgrade head` | `apps/api/migrations/` | **PASS** | `013_r9_pilot_readiness (head)` (`011→013→011→013` round-trip verified on `tablepilot_test` & dev DB upgraded) | **Yes** |
| `ruff check .` | `apps/api` | **PASS** | 0 errors | **Yes** |
| `mypy app` | `apps/api` | **PASS** | 70 source files, 0 issues | **Yes** |
| `eslint . --max-warnings=0` | `apps/web` | **PASS** | 0 warnings, 0 errors | **Yes** |
| `tsc --noEmit` | `apps/web` | **PASS** | 0 errors | **Yes** |
| `next build` | `apps/web` | **PASS** | Next.js 15.5.31 (`NEXT_PUBLIC_API_URL=/api/v1`) | **Yes** |
| `pytest -q ../../tests` | `tests/` | **PASS** | **158/158** locally (151 initial + 26/26 re-run after `test_r9_live_activation_gate_blocks_incomplete_outlet` cleanup fix) | **Yes** |
| Playwright Chromium (full suite) | `apps/web/e2e/` | **25/25 PASS** | Full run in 2.2m incl. R8 mobile/tablet/EOS, R9 CSV import & Owner Pilot panel, and R9 two-browser sync latency (`p50=156ms`, `p95=190ms`, `max=190ms`) | **Yes** |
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

## Remaining Gaps
- Scheduled `run_retention_job()` trigger test inside `worker_loop`.
- Field forecast calibration (`R7-O02`).
- Automated axe scan beyond A10 360px guest check.
- Live browser DOM paint latency over multi-instance SSE.
- `asyncio_default_fixture_loop_scope` pytest deprecation warning.
- Production guest booking for the current calendar date while seeded BLR services remain on `2027-01-09` (`PROD-BOOK-01`).
