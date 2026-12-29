# TablePilot AI — Next Session Handoff

Quick-start context for the next engineering session. Read this plus [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) and [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

## Current State
- **Worktree:** `/Users/siddharthgupta/Downloads/Documents/Tablepilot`
- **Branch:** `main` (R8 Command Centre + R9 Pilot Readiness ready for deploy)
- **Migration head:** `013_r9_pilot_readiness`
- **Status:** **`CONTROLLED_PILOT_CANDIDATE`** (for a single supervised Bengaluru venue starting in `SHADOW` mode with `WHATSAPP_MODE=fake` and printed shift backup). External gates remain: live Meta WhatsApp approval, physical tablet/venue Wi-Fi audit, and real venue Baseline vs Assisted data.
- **Production:** API `tablepilot-api-00010-hz8` and worker `tablepilot-worker-00008-5bh`, both on image `main-bd98805`; web alias `https://tablepilot-web.vercel.app` on deployment `dpl_7UG4Z7aT3yPGQvSCbkopVUcTCQos`.
- **Runtime flags:** `APP_ENV=production`, `PROVIDER_MODE=fake`, `WHATSAPP_MODE=fake`, `DEMO_CLOCK_ENABLED=false`, Gemini configured and live-probed.

## What R7.6 / R7.7 Closed
1. Authoritative Compatible-FIFO queue enforcement across `issue_offer`, `seat_queue`, `seat_walkin`, and `seat_combination` (`409 QUEUE_PRIORITY_VIOLATION`) plus manager/owner/captain override confirmation modal and host inline block.
2. Migration `011_r7_7_analytics_attribution` separating observed arrival, promised time, seating, and departure timestamps; eliminating fabricated `arrived_at` and fake `0`-min restaurant delays.
3. Corrected Owner Dashboard metrics (`on_time_seating_pct` denominator/UNAVAILABLE, measured restaurant delay vs schedule lateness, explicit outcome counts).
4. Policy-driven `late_grace_minutes` in Reservations and Context Panel UI; all 22 Chromium E2E specs passing (including screenshot specs).

## What R7.4 / R7.5 Closed
1. Reservation commands reject a stale booking version with `409 RESERVATION_VERSION_CONFLICT`.
2. Staff bookings and reschedules into an elapsed window return `422 ELAPSED_BOOKING_WINDOW`.
3. The reservations page live-syncs over SSE with 10s polling as fallback, and shows conflict banners.
4. The `/api/v1` rewrite was removed. All browser API and SSE traffic goes through `app/api/v1/[...path]/route.ts`.

## What R7.3 Closed
1. GitHub Actions CI on `main` (PostgreSQL 16 + `btree_gist`, ruff, mypy, pytest, web lint/typecheck/build).
2. Mobile host Floor / Queue / Alerts tabs, server-clock last sync, and a 100-table host canvas Playwright check.
3. Gemini marked `CONNECTED` only after a live probe; WhatsApp remains simulated/fake.
4. Production staff login no longer requests `/auth/demo-outlets`.
5. Reference-demo Offer T3 waits for table reset and keeps a waiting party selected while the table is still cleaning.

## First Priorities (Next Sprint)
1. Seed or generate production `services` for the current calendar date, or make guest booking open on the next dated service (`PROD-BOOK-01`).
2. Field-calibrate forecasts (`R7-O02`) and keep integrity repair dry-run until an apply path is explicitly authorized (`R7-O03`).
3. Finish remaining R7 verification: independent onboarding activation audit, non-dinner simulations, physical devices, live IdP/partner sandboxes (`R7-O05`..`R7-O08`).
4. Clean leftover local `NEW-*` demo outlets (`R7-O09`) and add an automated axe scan beyond A10 (`R7-O12`).

## Guardrails Reminder
- Preserve `claims` GiST exclusion constraint, `FORCE ROW LEVEL SECURITY` on all tenant tables, and single-writer `execute_capacity_command()`.
- Never weaken tests to match bugs; never mark simulated integrations `CONNECTED`.
- Keep `WHATSAPP_MODE=fake` until a live WhatsApp sandbox is authorized.
- Update `docs/project-context/` (`CODE_REVIEW_PROGRESS.md`, `KNOWN_ISSUES.md`, `TEST_COVERAGE_MATRIX.md`, `PERFORMANCE_BASELINE.md`) after code changes.
