# TablePilot AI — Independent R1–R6 Bug Report

Branch: `integration/r1-r6-final`  
Tests were not weakened to obtain passing results.

## Fixed critical and high defects

### BUG-R6-01 — High: Cleaner privilege escalation
- **Files:** `apps/api/app/core/security.py`, `apps/api/app/services/actions_service.py`, `apps/api/app/services/r6_coordination.py`, `apps/api/app/api/v1/events.py`
- **Cause:** `ROLE_RANK` treated `cleaner` and `server` as equal, so cleaners passed `min_role="server"` checks. SSE also required `server`.
- **Fix:** Rank cleaner below server. Cleaners may only `reset_table` and may only create/act on `TABLE_CLEANING` tasks unless assigned. SSE minimum role is `cleaner` so cleaners still receive live updates.
- **Verification:** `tests/test_r6_server_workspace.py` cleaner forbidden-action assertions.

### BUG-R6-02 — High: Cleaner login missing on BLR-01 and BLR-02
- **File:** `apps/api/app/scripts/seed_demo.py`
- **Cause:** Login UI offered Cleaning Staff for every demo outlet, but only BLR-03 seeded a cleaner.
- **Fix:** Seed a cleaner membership for BLR-01 and BLR-02.
- **Verification:** `test_r6_cleaner_login_available_on_all_demo_outlets`.

### BUG-R6-03 — High: Default BLR-03 server login was unstable
- **File:** `apps/api/app/api/v1/auth.py`
- **Cause:** Several server memberships shared `created_at`, so `LIMIT 1` without a stable order often returned the garden server. Playwright then failed `server-live-section` MAIN.
- **Fix:** `ORDER BY created_at, user_id`.
- **Verification:** `test_r6_default_server_login_is_stable_main_section` and `r6_server_workspace.spec.ts`.

### BUG-R5-01 — High: Floor-plan save raced autosave
- **File:** `apps/web/src/app/staff/[outletId]/editor/page.tsx`
- **Cause:** Manual save and the 2.5s autosave could PUT concurrently and return `409 DRAFT_CONFLICT`.
- **Fix:** Serialize saves through `saveChainRef`, keep draft id/revision in refs, cancel the autosave timer on manual save.
- **Verification:** `r5_floor_builder.spec.ts`.

### BUG-R5-02 — High: Demo reset left draft floor geometry
- **Files:** `apps/api/app/scripts/seed_demo.py`, `apps/api/app/scripts/seed_blr03.py`
- **Cause:** Reset cleared operational rows but not `DRAFT` floor versions. Repeated builder runs left M6 shifted into M7, and Playwright clicks were intercepted.
- **Fix:** Reset deletes draft combinations, tables, sections, and floor versions, restoring the published layout.
- **Verification:** After `demo-reset`, BLR-03 has only a `PUBLISHED` floor; `r5_floor_builder.spec.ts` passed.

### BUG-M2-01 — High: Guest offer status could remain stale
- **Files:** `apps/web/src/app/queue/status/[token]/page.tsx`, `apps/web/src/app/api/v1/[...path]/route.ts`, floor/server SSE open handlers
- **Cause:** Guest page polled every 10s. A missed SSE refresh after `issue_offer` left the guest on WAITING until the next poll, matching the 10s Playwright expect window. The Next proxy also forwarded compressed SSE.
- **Fix:** Poll every 3s, refetch on SSE `onopen`, stream SSE as identity encoding with no-transform cache headers.
- **Verification:** Direct and proxied SSE delivered `connected` then `state_changed`. `reference_demo.spec.ts` Branch 1 passed, including guest acknowledge.

### BUG-R6-04 — High: Host could see manager/owner chrome on restricted routes
- **Files:** `editor/page.tsx`, `staff/page.tsx`, `owner/page.tsx`
- **Cause:** Editor and staff pages defaulted missing snapshot role to `manager`. Owner defaulted to `owner`. Failed manager-only fetches were treated as offline, and the staff page still rendered roster actions after `403`.
- **Fix:** Load `/floor` first so the real role is known. Treat `403` as an authorization error, not a connection failure. Hide manager controls when coordination/analytics cannot be loaded.
- **Verification:** Browser: host `/auth/me` stayed `host`; `/editor`, `/staff`, and `/owner` showed `Requires role manager or higher` with host navigation only. API `floor-draft` returned 403.

### BUG-R3-01 — High: Homepage omitted BLR-03
- **File:** `apps/web/src/app/page.tsx`
- **Cause:** Guest and staff entry copy still described only BLR-01 and BLR-02.
- **Fix:** Added BLR-03 booking and waitlist links and updated staff sign-in copy.
- **Verification:** Browser homepage listed BLR-03; `/book/blr-03` and `/queue/blr-03` loaded The Garden Social.

## Remaining medium / low observations

- **OBS-01:** Server “Synced” time is the device/IST wall clock, while meal timestamps use the demo outlet clock (`07:30 pm`). After the IST timezone fix these clocks can still differ during demo playback.
- **OBS-02:** Ask TablePilot suggested question “Which customers have waited the longest?” cannot return names because staff tools redact guest identity. The live reply correctly refused names and pointed staff to the waitlist.
- **OBS-03:** Captain exists in schema/rank but is not seeded and is absent from the login role list.
- **OBS-04:** Guest status after Leave still shows the previous wait explanation text.
- **OBS-05:** Attention metric counts cleaning/closed/overrun tables; Issues counts all alerts. The two numbers can differ without being a calculation error.
- **OBS-06:** Local A11 p95 remains above 250 ms on a single Uvicorn process.

## Prior audit defects

BUG-01 through BUG-07 from `integration/r1-r6-audit` remain fixed on this branch. This pass re-verified them through Playwright (`Mark no-show`, waitlist drawer, walk-in sections, Mark left, 0 unexpected console errors).
