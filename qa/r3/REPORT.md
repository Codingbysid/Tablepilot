# TablePilot AI — R3 Restaurant Workspace Redesign Report

**Date:** 27 December 2026  
**Branch:** `feature/r3-restaurant-workspace` (branched from `main` at `1a6c29b`; not merged)  
**Scope:** Redesign restaurant-side application, add `BLR-03 — The Garden Social` (40 tables, 150 seats, 4 sections), isolate dev/simulator controls into `DevToolsDrawer`, preserve all R1/R2 fixes and customer booking flows.

## 1. Automated Verification Summary
| Suite | Result | Details |
| --- | --- | --- |
| `ruff check .` | **PASS** | 0 errors |
| `mypy app` | **PASS** | 0 issues in 50 source files |
| `pytest -v` | **PASS** | **43/43 passed** (includes `test_r3_blr03_fixture.py` and `test_tablepilot_floor.py` 6/6) |
| `apps/web` `eslint --max-warnings=0` | **PASS** | 0 errors, 0 warnings |
| `apps/web` `tsc --noEmit` | **PASS** | 0 errors |
| `apps/web` `next build` | **PASS** | Clean production build (`Next.js 15.5.31`) |
| `make e2e` (Playwright Chromium) | **PASS** | **7/7 passed** (`reference_demo`, `m3_operations_and_a10`, `m5_aggregators`, `r3_workspace`) |

## 2. `BLR-03 — The Garden Social` Verification
- `MAIN` (Main Dining): **14 tables, 52 seats**
- `ROOFTOP` (Rooftop): **10 tables, 40 seats**
- `GARDEN` (Outdoor Garden): **10 tables, 34 seats**
- `PRIVATE` (Private Dining): **6 tables, 24 seats**
- **Total:** **40 tables, 150 seats**, **5 approved combinations**, **17 live/cleaning sessions**, **10 bookings**, **4 queue entries**, **0 overlapping active claims**.
- Cross-outlet isolation verified: `BLR-03` host receives `403` on `BLR-01` and `BLR-02`.

## 3. Responsiveness & Accessibility Matrix
All 9 viewports checked in `apps/web/e2e/r3_workspace.spec.ts` with zero horizontal overflow:
`1920×1080`, `1440×900`, `1366×768`, `1280×800`, `1024×768`, `820×1180`, `768×1024`, `390×844`, `360×800`.

Verified interactions:
- Role-specific navigation (`host` excludes `Floor Layout` / `Staff` / `Analytics`; `server` scoped to assigned section; `owner` sees all management views).
- Outlet switcher (`BLR-01` → `BLR-03`) and visible `Sign out`.
- 40-table SVG canvas + section filtering + synced keyboard-accessible List view (`Enter` selects `M6`).
- Protected reservation time directly displayed on reserved tables (`Protected 7:40 PM`).
- Selecting a party updates `ContextPanel` and highlights compatible tables live without navigating away.
- `401` session expiry clears all metrics and displays a single `Sign in again` action (no invented zeros).
- Stale sync (`503`) switches badge to `Offline / stale`, disables writes, and recovers on `Retry sync`.
- `demo_features_enabled: false` removes `dev-tools-toggle`, demo clock, fixture reset, and simulators completely.

## 4. Screenshots (`qa/r3/SCREENSHOTS/`)
- `blr03-live-floor-desktop-1440x900.png`
- `blr03-party-selected-desktop-1440x900.png`
- `blr03-table-selected-tablet-1024x768.png`
- `blr03-live-floor-tablet-portrait-768x1024.png`
- `blr03-mobile-390x844.png`
- `blr03-server-mobile-390x844.png`
- `blr03-owner-analytics-1440x900.png`

## 5. Remaining Items (Handed Off to R4 & R5)
- **R4 (`feature/r4-restaurant-operations`):** Full staff walk-in live calculator (`Seat Now` vs `Add to Waitlist`), approved combination seating, queue-fairness enforcement, full reservation views + 15-min horizontal timeline, table transfers, and real-time multi-table wait simulation engine.
- **R5 (`feature/r5-floor-plan-builder`):** Full interactive drag/resize/rotate floor editor with structural objects, multi-floor support, live validation engine, draft versioning, image tracing overlay, and starter templates.
