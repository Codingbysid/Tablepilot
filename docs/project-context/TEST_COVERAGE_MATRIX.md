# TablePilot AI — Test Coverage Matrix

Updated after **Final R7 Polish (`AUD-H06`, `AUD-M01`, `AUD-M02`, `AUD-M07`)** on 2026-12-28.

## Verification Matrix

| Suite / Check | Source | Status | Duration / Metric | Executed Here? |
| --- | --- | --- | --- | :---: |
| `alembic upgrade head` → `downgrade -1` → `upgrade head` (`tablepilot_test`) | `apps/api/migrations/` | **PASS** | `010_r7_integrity_constraints (head)` | **Yes** |
| `ruff check .` | `apps/api` | **PASS** | 0 errors | **Yes** |
| `mypy app` | `apps/api` | **PASS** | 62 source files, 0 issues | **Yes** |
| `eslint . --max-warnings=0` | `apps/web` | **PASS** | 0 warnings, 0 errors | **Yes** |
| `tsc --noEmit` | `apps/web` | **PASS** | 0 errors | **Yes** |
| `pytest -q ../../tests` (all 20 files) | `tests/` | **PASS** | **110/110** (PG 16.16) | **Yes** |
| Playwright Chromium (all 10 regression specs, excl. screenshot capture) | `apps/web/e2e/` | **12/12 PASS** | `reference_demo` 2/2, `r7_onboarding` 1/1, `restaurant_guard` 1/1 (updated to `/context`) | **Yes** |
| `pilot_acceptance.py` 15m open-loop (Phase 2) | `tests/load/` | **PASS** | `18,000/4,500`, read p95 `256.82ms`, write p95 `321.25ms`, 0 missed/dropped/timeouts/5xx | **Yes** |
| `multi_instance_sse.py` (Phase 2) | `tests/load/` | **PASS** | `target_table="T1"`, `pg_notify_arrival_ms=270.27ms`, `floor_fetch=31.85ms`, cross-outlet `403` | **Yes** |
| `r7_forecast_validation.py` | `tests/benchmarks/` | **UNVERIFIED** | `observations=1`, `COLD_START` | No (JSON) |

## Regression Tests Added Across R7 Hardening
- `test_password_lockout_persists_failed_attempts` (`AUD-H01`)
- `test_combo_reset_releases_all_visit_claims_and_reseats` (`AUD-H02`)
- `e2e/r7_onboarding.spec.ts` (`AUD-H03`)
- `test_auth_me_rejects_stale_session_version`, `test_cookie_auth_write_requires_origin_or_referer` (`AUD-M04`)
- `test_priority_override_elevates_queue_rank` (`AUD-M01`)
- `test_forecast_engine_units_unmet_and_cleaning_decay`, `test_forecast_cleaning_queue_decays_after_departures` (`AUD-M02`)

## Remaining Gaps
- Scheduled `run_retention_job()` trigger test inside `worker_loop`.
- Field forecast calibration (`R7-O02`).
- Automated axe scan beyond A10 360px guest check.
- Live browser DOM paint latency over multi-instance SSE.
- `asyncio_default_fixture_loop_scope` pytest deprecation warning.
