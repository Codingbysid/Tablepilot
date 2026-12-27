# TablePilot AI — Restaurant Readiness Assessment (`integration/r1-r6-audit`)

## Overall Verdict: **CONDITIONAL GO — Ready for Controlled Single-Outlet Staging Pilot (NOT Yet Authorized for Production)**

The core operational engine, database integrity constraints, multi-tenant RLS isolation, floor-plan builder with versioning, and R3–R5 restaurant workspace UX are **coherent, verified, and free of critical/high defects** on local PostgreSQL 16 and Chromium.

### What Is Ready Now
- **Booking & Seating Integrity:** Zero overlapping claims under 50-connection races, atomic booking edits, `Guests left → CLEANING → Table ready` lifecycle, protected upcoming reservations, verified step-free access cannot be bypassed by preferences or manager overrides.
- **Live Restaurant Operations:** 40-table / 150-seat `BLR-03` workspace, live walk-in calculator (no QR scan required), interactive waitlist edit/offer/acknowledge drawer, reservation list + 15-min timeline + late `Mark no-show`, server mobile section view (no guest directory leak).
- **Floor-Plan Builder:** Single SVG engine with drag/resize/rotate, multi-floor/sections, approved combinations, starter templates, manual PNG/JPEG tracing (≤ 2 MB), undo/redo, keyboard shortcuts, version history, restore-to-draft, optimistic concurrency (`409 DRAFT_CONFLICT`), and Publish Preview stranding checks (`0.07 ms` avg drag latency on 100 tables).
- **Reliability & Security:** Fixed the P0 `OutletSwitcher` infinite render loop (`0` console errors verified), forced RLS, rate limits, strict CORS, clean `pg_dump`/`pg_restore` recovery, `51/51` pytest, `10/10` Playwright E2E specs.

### Required Before Live Production Rollout
1. **Replace demo auth with real SSO / password / OTP staff authentication** (`APP_ENV=production` already disables demo login/clock/simulators).
2. **Connect & verify live external credentials in staging:** Meta WhatsApp Cloud API (`WHATSAPP_MODE=live`), live Gemini API (`GEMINI_API_KEY`, `gemini-helium`), and real partner webhooks/contracts for Swiggy Dineout, Zomato, and District.
3. **Move background floor-plan tracing images out of inline base64 JSONB** to private object storage (S3/GCS) before scaling across many multi-floor restaurants.
4. **Device & Accessibility QA:** Test on physical iPad/Android tablets (Safari WebKit + Chrome touch gestures) and run a manual screen-reader pass.
5. **Multi-worker Load Tuning:** Tune Uvicorn worker count and PgBouncer/Cloud SQL pooling to bring write/read p95 well below 250 ms under sustained peak bursts.
6. **Minor copy polish (`OBS-01`, `OBS-02`):** Shorten `Seated Covers` card truncation at 1440px and map `NO_ELIGIBLE_SURPLUS_DONOR` to plain English.
