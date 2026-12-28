# TablePilot AI · Phase R6 Report (Mobile Server Workspace & Live Staff Coordination)

- **Branch:** `feature/r6-server-workspace` (branched from `integration/r1-r6-audit` @ `bccda5b`)
- **Database Migration:** `008_r6_server_workspace` (down_revision `007_r5_floor_builder`, applied on `tablepilot` & `tablepilot_test`)
- **Backend Verification:** `ruff check .` (0 errors), `mypy app` (0 issues in 53 files), `pytest -v` (**53/53 passed** in `61.88s`)
- **Frontend Verification:** `eslint . --max-warnings=0`, `tsc --noEmit`, `next build` clean (`Next.js 15.5.31`), `npx playwright test --reporter=list` (**11/11 passed** in `2.2m`)
- **Date:** 2026-12-27

## Scope Delivered

1. **Mobile-first Server PWA (`apps/web/src/app/staff/[outletId]/server/page.tsx`)**
   - Bottom navigation: `My Tables`, `Tasks`, `Floor`, `Profile`.
   - Compact sticky summary strip: `Active`, `Covers`, `Tasks`, `Notes`.
   - Installable PWA manifest (`apps/web/public/manifest.json`, `themeColor: "#0F766E"`); **zero service-worker caching of guest PII**.
   - Low-light dark theme toggle and centralized `en` / `hi` / `kn` dictionary (`apps/web/src/lib/i18n.ts`).
   - Offline / network-failure banner disables all mutation buttons until reconnect succeeds.
   - Server & cleaner views hide revenue analytics, guest contact directories, and manager-only controls.
2. **Table Service Cards (`apps/web/src/components/server/ServerTableCard.tsx`)**
   - ≥48px/52px primary next-stage action, `Stage` skip/audited correction sheet, `Help` quick task sheet, and `Left` / `Table ready` confirmation dialogs.
   - Mandatory/preference/note separation with review-only disclaimer ("Confirming means you reviewed this note; it does not resolve any allergy risk.").
   - Payment completion never releases a table; only confirmed physical departure starts `CLEANING` and creates a deduplicated `TABLE_CLEANING` task.
   - Fixed `stage_updated_at` backfill (`008_r6_server_workspace.py`, `seed_blr03.py`, `seed_demo.py`) so seeded cards report accurate elapsed time relative to the demo clock (`Updated 0m ago` / `Updated 95m ago`).
3. **Deduplicated Service Tasks (`service_tasks` + `apps/api/app/services/r6_coordination.py`)**
   - 9 task types, 6 statuses (`OPEN`, `ACKNOWLEDGED`, `IN_PROGRESS`, `COMPLETED`, `CANCELLED`, `ESCALATED`), optimistic locking (`If-Match`), composite `(outlet_id, id)` foreign keys, forced PostgreSQL RLS, and partial unique dedup index `uq_service_tasks_active_dedup`.
   - Automatic creation of `NEW_GUESTS_SEATED`, `BILL_REQUESTED`, and `TABLE_CLEANING` inside the same transactional writer, plus automatic completion of `TABLE_CLEANING` on `reset_table`.
4. **Manager Live Staff Allocation (`apps/web/src/app/staff/[outletId]/staff/page.tsx`)**
   - Color + text section workload cards (`GREEN`, `AMBER`, `RED`, `GREY`), live shift counts, cleaning backlog, upcoming reservations, `unassigned_future_demand`, and explicit uncovered shortage banners.
   - Live actions (`assign_section`, `reassign_section`, `add_temporary_support`, `mark_unavailable`, `start_shift`, `end_shift`, `approve_transfer`, `dismiss_recommendation`) persisting to both `roster` and `memberships.section_scope`.
5. **Claim-Based, Section-Order-Independent Workload Attribution**
   - Replaced legacy `first_sec = sections[0]["code"]` attribution in `intelligence_service.py` and `r6_coordination.py` with real active-claim allocation lookup, visit-deduplicated combined tables, and explicit `unassigned_future_demand`.
   - Extended `domain/forecasting.py` with `active: bool` section support and deterministic deficit-desc / surplus-desc donor selection.

## Automated Test Results

| Suite | Command | Result | Highlights |
| --- | --- | --- | --- |
| Python lint & types | `ruff check . && mypy app` | PASS | 0 lint errors, 0 type issues across 53 files |
| Full Pytest suite | `pytest -v` | **53/53 PASS** (`61.88s`) | Includes `test_r6_server_workspace.py` (2/2) + M1–M5, R1–R5, audit P0 & security suites |
| Web lint & types | `eslint . --max-warnings=0 && tsc --noEmit` | PASS | 0 warnings, 0 errors |
| Production build | `next build` | PASS | `Next.js 15.5.31`, `/server` `13.3 kB` (`119 kB` first load), `/staff` `5.42 kB` (`126 kB` first load) |
| Playwright E2E | `npx playwright test --reporter=list` | **11/11 PASS** (`2.2m`) | Includes `r6_server_workspace.spec.ts` (`186ms` 1-tap stage update latency), `r5` (`0.07ms` avg drag), `r1_r6_final_audit`, `reference_demo` Branch 1 & 2 |

## 6-Viewport Mobile Overflow Audit (`r6_server_workspace.spec.ts`)

| Viewport | Overflow | Status |
| --- | --- | --- |
| `360x800` | `false` | PASS |
| `390x844` | `false` | PASS |
| `412x915` | `false` | PASS |
| `768x1024` | `false` | PASS |
| `1024x768` | `false` | PASS |
| `1440x900` | `false` | PASS |

## Screenshots (`qa/r6/SCREENSHOTS/`)

| File | What it shows |
| --- | --- |
| `r6-server-mobile-light-390x844.png` | Server `MAIN` workspace light theme (`M1` `Updated 0m ago`, `Bill requested` 52px button, `M10` `OVERRUNNING` + unacknowledged note disclaimer, `Tasks: 2`) |
| `r6-server-mobile-dark-390x844.png` | Low-light dark theme after 1-tap stage transition (`M1` shows `Bill requested`, `1 task` badge, `Payment completed` next button, `Tasks: 3`) |
| `r6-server-tasks-390x844.png` | Seeded `MAIN` service tasks (`M8` urgent allergy review, `M3` cleaning) with touch actions |
| `r6-server-profile-kn-390x844.png` | Dark theme + Kannada (`ಕನ್ನಡ`) translation verified across nav and profile controls |
| `r6-server-offline-390x844.png` | Simulated `503` offline banner (`read-only`) disabling all mutation buttons |
| `r6-manager-staff-coordination-1440x900.png` | Manager allocation screen (`GREEN`/`AMBER`/`RED` cards, `PRIVATE → MAIN` recommendation, `ROOFTOP shortage (1)`, live 10-person roster) |

## Remaining Gaps & Limitations

- Live push notifications (Web Push / APNs / FCM) and background sync queues are intentionally excluded; SSE + 10s polling provides live visibility while keeping safety-critical mutations strictly online-validated.
- Voice intake and live external Meta Cloud / partner aggregator API credentials remain outside R6 scope.
- Hindi (`hi`) and Kannada (`kn`) dictionaries cover navigation, summary KPIs, meal stages, and task actions; dynamic operational notes and manager analytics remain English.
- Dev overlay disabled via `devIndicators: false` in `apps/web/next.config.ts` so mobile bottom navigation is unobstructed in local testing.

## Pilot Readiness Verdict

**GO for supervised single-outlet pilot (staff coordination & server mobile workspace).** All P0 capacity invariants, task deduplication, meal-stage safety rules, role scoping, offline read-only guards, cross-outlet isolation, and 6-viewport mobile checks passed cleanly on real PostgreSQL 16 and Chromium. Complete live TLS/staging rollout and physical-device Wi-Fi interruption testing on restaurant tablets/phones before unsupervised Saturday dinner service.
