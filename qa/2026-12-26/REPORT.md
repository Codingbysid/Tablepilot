# TablePilot AI — QA & P0 Audit Report

**Date:** 26 December 2026  
**Branch:** `main`  
**Prior Milestone Commits:** M1 `d877d75`, M2 `266bdf3`, M3+Audit `39f5e87`, Gemini read-only `6f15c12`, M4 `14531cb` (M5 Revised committed immediately after this update)  
**Environment:** macOS (Apple Silicon), Python 3.13.9 (`apps/api/.venv`), Node v26.0.0, Next.js **15.5.31** (CVE-2025-66478 patched), `google-genai 3.12.0` (`gemini-helium`), Docker PostgreSQL 16-alpine (`max_connections=200`, `btree_gist 1.7`, host port `5433` via local `.env`).  
**Applied Migrations (dev & test):** `001_m1_core`, `002_m2_live_service`, `003_m3_operations`, `004_m4_whatsapp_and_channels`, `005_m5_aggregators`.

---

## 1. Automated Verification Summary

| Command | Result | Details |
| --- | --- | --- |
| `make migrate` | **PASS** | Applied `001_m1_core` → `002_m2_live_service` → `003_m3_operations` cleanly on `tablepilot` and `tablepilot_test`. |
| `make seed-demo` | **PASS** | Idempotent seed verified twice on `BLR-01` & `BLR-02`; refuses `APP_ENV=production`. |
| `make check` (`ruff`) | **PASS** | `All checks passed!` (0 errors). |
| `make check` (`mypy`) | **PASS** | `Success: no issues found in 39 source files` (0 errors). |
| `make check` (`pytest`) | **PASS** | **17/17 passed** in `12.13s` against real PostgreSQL 16. |
| `make check` (web) | **PASS** | `eslint . --max-warnings=0` (0 errors, 0 warnings), `tsc --noEmit` (0 errors), `next build` (clean production build). |
| `make e2e` | **PASS** | **4/4 Playwright Chromium tests passed** in `44.2s` (`reference_demo.spec.ts` + `m3_operations_and_a10.spec.ts`). |
| `bash infra/test_recovery.sh` | **PASS** | `pg_dump` (122,320 bytes) restored into isolated `tablepilot_recovery_test`; `overlapping_active_claims = 0`; `claims_outlet_id_table_id_window_utc_excl` (`x`) intact. |

---

## 2. Audit Checklist Results (A01–A12)

| Check | Status | Verified Outcome & Test Reference |
| --- | --- | --- |
| **A01 · C01–C02** | **PASS** | `test_a01_race_50_concurrent_holds_idempotency_and_expiry`: 50 concurrent holds for the final step-free table → exactly **1×201** and **49×409**; winner key replay returns cached 201 (`X-Idempotent-Replay: true`, token omitted); mutated payload returns `409 KEY_REUSED`; expiry at exact deadline returns `410 HOLD_EXPIRED` and commits sweep freeing the slot. |
| **A02 · C03** | **PASS** | `test_a02_atomic_booking_edit_and_idempotent_cancel`: unavailable edit returns `409 EDIT_UNAVAILABLE_ORIGINAL_KEPT` and preserves original booking/claims; valid edit replaces `allocation_id` atomically; repeated cancel returns 200 `already_cancelled: true`. |
| **A03 · C04, F04** | **PASS** | `test_a03_concurrent_offers_ack_and_expiry_to_review`: 2 concurrent offers on T3 → **1×201, 1×409**; guest ack preserves original 5m expiry without auto-seating; worker sweep moves expired acknowledged offer to `REVIEW` and releases offer claim. |
| **A04 · C05, F01** | **PASS** | `test_c01_c05_availability_requirements_vs_preferences` + `test_a04_floor_editor_validation_and_server_section_scope`: `step_free` overrides `rooftop`, unknown features escalate (`UNKNOWN_REQUIREMENT_NEEDS_STAFF`), duplicate table labels rejected (`422`), removing protected T2 blocked (`409 FLOOR_PUBLISH_STRANDS_CLAIMS`), server sees `MAIN` only with zero guest directory. |
| **A05 · F02–F05** | **PASS** | `test_reference_demo_branch1_and_branch2` + `reference_demo.spec.ts` (two browsers): BLR-01 Branch 1 walks 19:30 → 15–25m wait (`T1_TOO_SMALL`, `T2_PROTECTED`, `T3_OCCUPIED`, `T4_PROTECTED`) → T3 depart/cleaning → T4 seated → T3 reset/offer/ack/seat → **22m walk-in wait, 0m reservation delay**; offer cannot be reused; payment never resets table. |
| **A06 · F06–F08** | **PASS** | `test_a05_a06_payment_move_overrun_noshow_revocation_and_blr02_isolation` + Branch 2 E2E: at `19:55:00 IST` T3 triggers `OVERRUN` alert and guest sees `HOST_CHECKING`; stale `If-Match` move fails (`409`); no-show before 10m grace fails (`409 GRACE_PERIOD_ACTIVE`); revoked server membership immediately returns `403`. |
| **A07 · O01–O02** | **PASS** | `test_a07_bill_reconciliation_coverage_idempotency_and_refund`: 10 visits with no bills → `UNAVAILABLE` (never 0); 7×₹1,000 finalized bills → **70% `PARTIAL`**, **₹7,000** idempotent on re-import, **₹6,800** after ₹200 refund revision; cross-outlet CSV row rejected. |
| **A08 · O03–O04** | **PASS** | `test_a08_forecast_sparse_leakage_and_staffing_move`: sparse history → `booked-only`; 4 prior Saturdays + 999 future outlier → `booked+walkin-baseline` with **zero future leakage** (`1.0` walk-in/bucket); 24 pts / budget 6 / 2 servers / 1 donor → **1 proposed move + 1 uncovered vacancy**; accept/dismiss logged. |
| **A09 · All P0** | **PASS** | `test_a09_partial_cross_outlet_isolation_and_pooled_rls` + `test_blocker_cross_outlet_all_routes_and_rls_isolation`: `BLR-02` denied (`403`/`404`) across floor, recommendations, reports, forecast, SSE events, bookings, and CSV imports; pooled connection RLS alternation strictly isolates rows under `tablepilot_runtime`. |
| **A10 · All P0** | **PASS** | `m3_operations_and_a10.spec.ts`: 360px guest booking flow has zero horizontal overflow, labeled inputs, food-safety disclaimer, skip link, focus outlines, keyboard-operable table list alongside SVG floor, and text alongside all status colors. |
| **A11 · All P0** | **PASS (with local perf note)** | `infra/test_recovery.sh` verified isolated `pg_dump`/`pg_restore`. `tests/load/load_test.py` (15s burst, 20 reads/s + 5 writes/s, single-worker local uvicorn): **Reads:** `count=300, errors=0, p50=238.84ms, p95=916.42ms, p99=1019.38ms`; **Writes:** `count=75, errors=0, capacity_409=75, p50=384.23ms, p95=1052.31ms, p99=1161.18ms`. Zero 5xx/connection errors. |
| **A12 · I01–I03** | **DEFERRED** | Optional P1/P2 channels (voice, WhatsApp, learned models) remain disabled; `PROVIDER_MODE=fake` records simulated deliveries only. |

> **A11 Note on Local Load Latency:** The burst run hit a single-process local uvicorn server (no multi-worker pool, firing all 25 req/s simultaneously at the top of each 1-second tick). Even under that spike, error count was **0** (all writes were cleanly rejected `409` once the 2-seat slots filled). **Before full production rollout**, run a 15-minute multi-worker staging soak (3 outlets × 40 tables) with evenly paced arrivals to verify p95 reads <500ms and p95 writes <1,000ms. (Initial load run also caught a test-harness cookie bleed bug returning 150×403s when `BLR-02`'s login overwrote `BLR-01`'s cookie on the shared `httpx.AsyncClient` — fixed by calling `client.cookies.clear()` in `tests/load/load_test.py`, confirming the API properly enforced tenant isolation even during load.)

---

## 3. Release Blocker Audit Matrix

| Blocker Check | Result | Verification |
| --- | --- | --- |
| Can any race condition cause double allocation in `claims` or `table_sessions`? | **NO (BLOCKED)** | 50-request hold race (`test_a01_...`), 2-request offer race (`test_a03_...`), 2-request physical seating race (`test_blocker_concurrent_physical_seating_race`), plus raw SQL DB constraint check (`test_blocker_db_gist_and_one_live_session_constraints`). |
| Can any API route, SSE stream, or CSV export leak data between `BLR-01` and `BLR-02`? | **NO (BLOCKED)** | `test_blocker_cross_outlet_all_routes_and_rls_isolation` verifies `403` on all team/SSE routes, `404` on cross-tenant bookings, CSV `OUTLET_MISMATCH` rejection, and forced PostgreSQL RLS under non-superuser `tablepilot_runtime`. |
| Can a failed booking edit or emergency closure silently erase a confirmed booking? | **NO (BLOCKED)** | `test_a02_...` confirms atomic savepoint edit preserves original on conflict; `emergency_closure` flags `BLR01-STEP4` (`bookings_preserved: true`) without deleting or cancelling. |
| Can a preference or staff override bypass mandatory verified accessibility features (`step_free`)? | **NO (BLOCKED)** | `test_c01_...` and `test_blocker_mandatory_step_free_cannot_be_bypassed_by_manager_override` verify `step_free` overrides `rooftop` and manager override onto non-step-free `T4` fails with `409 OVERRIDE_BLOCKED_BY_INVARIANT`. |
| Are demo auth and demo clock controls strictly disabled when `APP_ENV=production`? | **YES (BLOCKED)** | `test_seed_demo_refuses_production` (non-zero exit) and `test_blocker_production_disables_demo_auth_and_clock` verify `demo-login`, `demo-clock`, and `demo-reset` all return `404` in production even with a signed staff token. |

---

## 4. Known Limitations & Go / No-Go Decision

1. **External Integrations Unverified:** `PROVIDER_MODE=fake` only. WhatsApp delivery, POS live sync, and voice intake (I01–I03) are not enabled and must be validated separately before turning on.
2. **In-Process SSE Broker:** Current SSE uses an in-process `OutletEventBroker` (safe for single-worker pilot; pair with Redis pub/sub or PostgreSQL `LISTEN/NOTIFY` before horizontal multi-replica API scaling).
3. **Single-Worker Local Load Profile:** Local burst load test exceeded the 500ms/1000ms staging p95 targets on a single uvicorn worker (`916ms` reads / `1052ms` writes, `0` errors). Run the full 15-minute multi-worker staging soak before unassisted traffic.
4. **Dependency Security Advisory:** `npm install` warned on `next@15.1.6` (CVE-2025-66478). Upgrade `next` to the patched 15.x release before public internet exposure.
5. **Pilot Operational Readiness:** Open PRD decisions (actual outlet dining times, reset practices, workload budgets, support phone, real guest privacy notice, retention schedule) must be confirmed with each venue manager prior to live guests.

### Decision: **GO — Supervised Pilot Ready (Manual & Web Channels Only)**
## 5. Milestone M4 & M5 (Revised) Verification Addendum

- **Next.js Security Advisory Resolved:** Upgraded `next` and `eslint-config-next` from `15.1.6` to **`15.5.31`** (and `@playwright/test` to `^1.51.1`).
- **Gemini Model Substitution:** Kept `GEMINI_MODEL=gemini-helium` (instead of deprecated `gemini-2.5-flash`) with `google-genai==3.12.0`. Real `GEMINI_API_KEY` lives strictly in gitignored `.env`; `git grep` confirmed zero secrets in tracked files.
- **M4 (`14531cb`) — WhatsApp Cloud API + Gemini Receptionist + I03 Gate:** `tests/test_m4_whatsapp.py` verified Meta `hub.challenge` & HMAC-SHA256 signature verification, duplicate webhook deduplication, immediate `STOP` opt-out suppression, monthly usage cap exhaustion (blocking outbound while keeping web booking live), multi-turn availability → hold → **explicit read-back** → `YES` confirm (`WHATSAPP` source visible on Host Floor), `WHATSAPP_ESCALATION` alerts, cross-outlet isolation, and I03 stale-input fallback to `baseline-v1`.
- **M5 (Revised) — Swiggy Dineout, Zomato & District Ingestion:** `tests/test_m5_aggregators.py` and `apps/web/e2e/m5_aggregators.spec.ts` verified HMAC-signed webhooks, idempotent replay, `CANCELLED` claim release, discount-voucher-only logging without claiming capacity, conflicting Zomato/District bookings pausing overlapping web holds (`409 INTERVAL_PAUSED_CONFLICT_REVIEW`) while protecting T2 and isolating `BLR-02`, quick-paste preview parsing, and live host resolution clearing the reconciliation banner.
- **Final Totals (M4 + M5):** `ruff check .` (0 errors), `mypy app` (0 issues in 48 source files), `pytest -v` (**25/25 passed**), web `lint` / `typecheck` / `next build` (0 errors, 0 warnings), Playwright `make e2e` (**5/5 passed**).

## 6. Full Pipeline, Security Hardening & CI Audit Addendum

- **Standing Rules:** Added [CODING_AND_SECURITY_RULES.md](../../CODING_AND_SECURITY_RULES.md) at repo root.
- **Python Dependencies Patched (`pip-audit`):** Aligned `pydantic==2.14.4` with `google-genai==3.12.0` and upgraded `fastapi==0.168.5`, `starlette==1.11.2`, `python-multipart==0.0.37`, `pytest==9.2.0`, and `pytest-asyncio==1.5.0`. Both `pip-audit --path .venv/...` and `pip-audit -r apps/api/requirements.txt` report **No known vulnerabilities found** (0 drift, 0 advisories).
- **Web Dependencies (`npm audit`):** Upgraded `eslint` to `^9.39.5` (4 → 2 advisories: 0 critical, 1 high bundled `postcss`, 1 moderate `next@15.5.31`, both fixable only via breaking major `next@16.5.3`).
- **API & Security Hardening:** Tightened CORS (explicit methods/headers, no localhost in production), added `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, and `Retry-After` headers, added sliding-window rate limiter (`apps/api/app/core/rate_limit.py`), hardened WhatsApp/aggregator webhooks against malformed JSON/missing fields and removed silent `"blr-01"` default slug, and refactored `actions_service.py` into 17 single-responsibility handlers.
- **DB, Migrations, Seed & Worker:** Verified `001`–`005` migrations on both existing and fresh PostgreSQL 16 DBs, verified `make seed-demo` idempotency and `APP_ENV=production` refusal, added `python -m app.worker --once` CLI flag + regression test, and verified `bash infra/test_recovery.sh` (**145,355 bytes**, **0 overlapping active claims**, GiST constraint intact).
- **CI Workflow:** Deferred from repository push until the GitHub OAuth token includes the `workflow` scope (local `make check`, `make e2e`, and `infra/test_recovery.sh` all pass).
- **Final Audit Totals:** `ruff check .` (0 errors), `mypy app` (0 issues in 49 source files), `pytest -v` (**31/31 passed** in 13.65s), web `lint` (`--max-warnings=0`) / `typecheck` / `next build` (Next.js `15.5.31`, 0 errors, 0 warnings), Playwright `make e2e` (**5/5 passed** in 28.4s), `infra/test_recovery.sh` (**PASS**, 0 overlaps).

