# TablePilot AI — Next Session Handoff

Quick-start context for the next engineering session. Read this plus [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) and [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

## Current State
- **Worktree:** `/Users/siddharthgupta/Downloads/Documents/Tablepilot`
- **Branch:** `main` @ `a4ce6dd7a8ac54772f3389ba79347479261fb4f3`
- **Migration head:** `010_r7_integrity_constraints`
- **Status:** **`R7.3_PILOT_READY`** for the executed CI, local, and production smoke checks. Forecast calibration and live partner sandboxes remain open.
- **Production:** API `tablepilot-api-00009-qcv` / image `main-3636318`; worker `tablepilot-worker-00007-js9`; web alias `https://tablepilot-web.vercel.app` on deployment `dpl_FcyEmMhPnNfDQgfCzWj65Tr4ma82`.
- **Runtime flags:** `APP_ENV=production`, `PROVIDER_MODE=fake`, `WHATSAPP_MODE=fake`, `DEMO_CLOCK_ENABLED=false`, Gemini configured and live-probed.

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
