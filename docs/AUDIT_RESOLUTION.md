# Restaurant audit resolution · 26 December 2026

Source audit: `TablePilot-Restaurant-Audit.md` at commit `2e99de1b`. This pass implements R1 and R2 only.

| ID | Status | What changed |
| --- | --- | --- |
| 01 | Fixed | Browser calls same-origin `/api/v1`. A Next.js route handler proxies to Cloud Run and forwards `Set-Cookie`. Staff cookies stay HttpOnly + SameSite=Lax. Login now requires `/auth/me` before routing. |
| 02 | Fixed | Reset is rejected unless the session has departed / is CLEANING. Host and server UIs show Guests left vs Table ready. |
| 03 | Fixed | Reset/depart complete a visit only when no other dining session still shares that visit. |
| 04 | Fixed | Wait estimates and new seating/offer commands enforce service hours and closure overlap. |
| 05 | Partial | Floor snapshot no longer depends on recommendations. 401 clears invented zeros and asks the host to sign in again. SSE handlers release DB connections before streaming. Demo clock buttons disable while a write is in flight. Full stale-form audit remains. |
| 06–18 | Open | Restaurant UI redesign, walk-in entry, editor, forecasting and staffing attribution are deferred until R1/R2 are live-verified. |

## Local verification · 26 December 2026

- Domain audit tests: 6/6 passed (`tests/test_tablepilot_floor.py`).
- Pytest: 40/40 passed, including `tests/test_restaurant_p0_lifecycle.py`.
- Playwright: 5/5 passed against local Next `/api/v1` proxy.
- Browser: BLR-01 host login on `http://localhost:3000` loaded a populated floor (4 tables, 2 bookings, 1 waiting party). Occupied T3 showed **Guests left** and hid **Table ready**.
## Live verification · 26 December 2026

Deployed API revision `tablepilot-api-00004-85l` and Vercel production alias `https://tablepilot-web.vercel.app`.

- `GET /api/v1/health` through the Vercel proxy returned staging `ok`.
- BLR-01 host login set a first-party `tp_staff_session` cookie (`HttpOnly`, `SameSite=Lax`, `Secure`).
- `/auth/me` and `/floor` succeeded with that cookie; unauthenticated floor returned 401.
- Live floor loaded 4 tables, 2 upcoming bookings, 1 waiting party, and a **Live** sync badge.
- Reset of occupied T3 returned `409 TABLE_STILL_OCCUPIED`. The host UI showed **Guests left (T3)** and hid **Table ready**.
- Server list and owner dashboard loaded on the same deployment. Missing owner metrics rendered as Unavailable.

P1 restaurant redesign items 06–18 remain open.

## R3 Workspace Redesign · 27 December 2026 (`feature/r3-restaurant-workspace`)

| ID | Status | What changed |
| --- | --- | --- |
| 06 | Fixed | Demo clock, fixture reset, WhatsApp simulator, and District conflict simulator moved out of normal shift layout into non-production `DevToolsDrawer`. Live floor fits above the fold at `1024×768` and `1440×900`. |
| 08 | Partial (R3 UI) | Party selection now lives in a reactive `selectedPartyRef` derived from the latest floor snapshot, binding `ContextPanel` and table highlights to the selected guest; full R4 calculator & assignment workflow follows. |
| 09 | Fixed | SVG table nodes display state color + text + `Protected <time>` directly on reserved tables, `Overrun · <m>m` on overrunning tables, and separate verified `Step-free` indicator from section name. |
| 13 | Fixed | Dark `#101828` role-aware sidebar & mobile bottom nav hide unauthorized destinations; Emergency Close hidden from hosts and gated behind `ConfirmationDialog` for managers/owners. |
| 14 | Fixed | Preview selector labeled `Upcoming commitments` with prominent `Back to Live` control; out-of-order responses discarded via request sequence counter. |
| 07, 10–12, 15–18 | Open (R4/R5) | Full walk-in Seat Now / Waitlist calculator, queue-fairness simulation, reservation timeline, interactive floor-plan builder, and demand/staffing attribution move into R4 and R5. |

- Added synthetic 40-table / 150-seat / 4-section outlet **`BLR-03 — The Garden Social`** (`seed_blr03.py`), verified idempotent with 0 overlapping active claims.
- Verification: `ruff`, `mypy` (50 files), `43/43` pytest, `eslint --max-warnings=0`, `tsc --noEmit`, `next build`, and `7/7` Playwright E2E green across all 9 required viewports. See `qa/r3/REPORT.md` and `docs/R3_COMPONENT_ARCHITECTURE.md`.

## R4 Walk-ins, Waitlist & Seating Operations · 27 December 2026 (`feature/r4-restaurant-operations`)

| ID | Status | What changed |
| --- | --- | --- |
| 07 | Fixed | Added `staff_join_queue` action and live `AddWalkInSheet` calculator (`1–8, 9+`, `Seat Now` vs `Waitlist` vs `Cancel`) without requiring QR scans. |
| 08 | Fixed | Party-first assignment via `GET /v1/outlets/{id}/walkin-preview` and enriched `GET /v1/outlets/{id}/recommendations` with plain-English explanations. |
| 10 | Fixed | Two-timeline compatibility-aware wait simulation engine across tables & approved combinations; earlier incompatible parties no longer block open smaller tables. |
| 12 | Fixed | `NewReservationSheet` & `modify_staff_booking` use outlet-local service date, preserve entered drafts on conflict, and maintain stable idempotency keys across retries. |
| 15–18 | Open (R5+) | Interactive floor-plan builder moves to R5; advanced demand/staffing attribution remains tracked for next iteration. |

## R5 Interactive Floor-Plan Builder · 27 December 2026 (`feature/r5-floor-plan-builder`)

| ID | Status | What changed |
| --- | --- | --- |
| 15 | Fixed | Full interactive SVG Floor-Plan Builder (`editor/page.tsx`, `components/floor-builder/*`) with drag/resize/rotate, snap/guides, multi-floor sections, non-bookable architectural/accessibility markers, approved combinations, starter templates, manual PNG/JPEG tracing (`<= 2 MB`), undo/redo, keyboard shortcuts, debounced autosave, version history, restore-to-draft, optimistic concurrency (`draft_revision` / `409 DRAFT_CONFLICT`), and Publish Preview stranding checks (`007_r5_floor_builder.py`). |
| 16–18 | Open | Advanced demand forecasting and staffing attribution remain open for a future iteration. |

- Verification: `ruff`, `mypy` (52 files), `50/50` pytest (`test_r5_floor_builder.py` 3/3), `eslint --max-warnings=0`, `tsc --noEmit`, `next build`, and Playwright E2E green (100-table tablet drag perf: `0.07 ms` avg / `0.2 ms` max, `0` network requests during `pointermove`). See `qa/r5/REPORT.md`, `docs/FLOOR_EDITOR_ARCHITECTURE.md`, and `docs/FLOOR_VERSIONING.md`.

## R6 Mobile Server Workspace & Live Staff Coordination · 27 December 2026 (`feature/r6-server-workspace`)

| ID | Status | What changed |
| --- | --- | --- |
| 16 | Fixed | Replaced `first_sec = sections[0]["code"]` attribution in `intelligence_service.py` and `r6_coordination.py` with active-claim section lookup, visit-deduplicated combined tables, and separate `unassigned_future_demand`. Reversing `sections.sort_order` leaves workload and recommendations identical. |
| 17 | Fixed | Added `service_tasks` (`008_r6_server_workspace.py`, forced RLS, composite FKs, partial unique dedup index `uq_service_tasks_active_dedup`), expanded meal lifecycle with stage skipping & audited corrections (`422 DEPARTURE_REQUIRED` blocking direct `CLEANING`), `cleaner` role restricted to `reset_table`, and auto-created/auto-completed cleaning tasks. |
| 18 | Fixed | Delivered installable mobile-first server PWA (`/server`, `manifest.json`, no SW PII cache, low-light dark theme, `en`/`hi`/`kn` i18n, offline read-only guard) and manager `/staff` coordination screen persisting live transfers to both `roster` and `memberships.section_scope`. Also fixed `stage_updated_at` seed backfill and `seed_demo.py` reset deletion order for `service_tasks`. |

- Verification: `ruff`, `mypy` (53 files), `53/53` pytest (`test_r6_server_workspace.py` 2/2), `eslint --max-warnings=0`, `tsc --noEmit`, `next build` (`Next.js 15.5.31`), and `11/11` Playwright E2E green (`R6 Server 1-tap stage update latency: 186ms`, zero overflow across all 6 viewports `360x800`–`1440x900`). See `qa/r6/REPORT.md`, `qa/r6/STAFF_SIMULATION.md`, `qa/r6/PERFORMANCE_REPORT.md`, and `docs/STAFF_WORKSPACE.md`.

## R7 Restaurant intelligence · 27 December 2026 (`feature/r7-restaurant-intelligence`)

Local R7 verification is **PARTIAL**. Shared wait/seating decisions, compatible FIFO, occupancy-carrying forecasts, password staff auth, onboarding gate and migration `009` are implemented. Canonical counts are in `qa/r7/TEST_RESULTS.csv`. The 15-minute load test completed with zero dropped requests but missed p95 targets. Forecast accuracy, physical devices, live IdP and partner sandboxes remain unverified or blocked. See `qa/r7/EXECUTIVE_SUMMARY.md` and `qa/r7/REMAINING_ISSUES.md`.
