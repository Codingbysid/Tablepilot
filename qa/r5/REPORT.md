# R5 QA & Performance Report — Interactive Restaurant Floor-Plan Builder

- **Branch:** `feature/r5-floor-plan-builder` (branched from `c87162e` / `feature/r4-restaurant-operations`)
- **Date:** 2026-12-27
- **Primary Rendering Approach:** Single SVG engine (`BuilderCanvas.tsx`), sharing logical coordinate geometry (`0..5000`) with Live Floor (`FloorCanvas.tsx`).

## Migration Details
- **`apps/api/migrations/versions/007_r5_floor_builder.py`**
  - `floor_versions`: added `layout_metadata jsonb DEFAULT '{}'::jsonb`, `draft_revision integer DEFAULT 1`, `notes text NULL`.
  - `sections`: added `floor_name text DEFAULT 'Ground Floor'`, `color text DEFAULT '#0F766E'`, `unavailable boolean DEFAULT false`.
  - `tables`: added `shape text DEFAULT 'rect'`, `rotation integer DEFAULT 0` (`0..359`), `min_party_size integer DEFAULT 1` (`1..seats`), `floor_name text DEFAULT 'Ground Floor'`, `locked boolean DEFAULT false`, `notes text NULL`.
  - Applied cleanly to both `tablepilot` and `tablepilot_test` (`005 -> 006 -> 007`).

## Verification Results
- **Python static checks:** `ruff check .` (0 errors), `mypy app` (0 issues in 52 source files).
- **Pytest suite:** **50/50 passed** (includes `test_r5_floor_builder.py`: 3/3 passed).
  - Multi-floor draft persistence with shapes, rotations, `min_party_size`, non-bookable structural/accessibility markers, and PNG background trace.
  - Strict rejection of invalid background MIME (`422 INVALID_BACKGROUND_IMAGE_TYPE`) and >2 MB payload (`422 BACKGROUND_IMAGE_TOO_LARGE`).
  - Optimistic concurrency: stale `expected_draft_revision` rejected with `409 DRAFT_CONFLICT` on both save and publish.
  - Immutable `physical_table_id`: renaming preserves ID/claims; duplicate ID rejected (`422 DUPLICATE_PHYSICAL_TABLE`).
  - Safe publication blocks removing occupied `T3` and stripping verified `step_free` from protected `T2`; allows adding `T5`, archives prior version, updates live `/floor`.
  - Version history & Restore-to-Draft leaves live published floor untouched.
  - Cross-outlet isolation: `BLR-02` manager receives `403` across all `BLR-01` builder routes.
- **Frontend static checks:** `eslint . --max-warnings=0` (0 warnings), `tsc --noEmit` (0 errors), `next build` (`Next.js 15.5.31`, `/staff/[outletId]/editor` `22.8 kB` / `144 kB` First Load JS).
- **Playwright E2E (`apps/web/e2e/r5_floor_builder.spec.ts`):** **PASSED** (13.3s, idempotent on replay).
  - Verified full 40-table `BLR-03` editing, numeric X/Y/rotation edits, keyboard Shift+Arrow nudge, Undo/Redo, Shift-click combination creation & deletion, Save Draft + browser reload persistence, Publish Preview dialog, tablet `1024×768` layout, and zero horizontal overflow at `1024×768`, `768×1024`, `390×844`, and `360×800`.
  - Regression run (`task-1165`): all 8 pre-existing Playwright specs (`m3`, `m5`, `r3`, `r4`, `reference_demo` both branches) **PASSED**.

## Measured 100-Table Performance (`1024×768` Tablet Viewport)
- **Tables rendered simultaneously:** `100` SVG nodes (40 `BLR-03` + 60 appended non-overlapping `B1–B60`).
- **Pointer drag benchmark (20 consecutive `pointermove` steps):**
  - Samples recorded: `20`
  - **Average update time:** `0.07 ms`
  - **Max update time:** `0.2 ms`
  - **Network requests during `pointermove`:** **`0`** (mutations commit only on `pointerup` / save).

## Screenshots (`qa/r5/SCREENSHOTS/`)
- `r5-builder-desktop-1440x900.png`
- `r5-publish-preview-1440x900.png`
- `r5-builder-100tables-tablet-1024x768.png`
- `r5-builder-mobile-390x844.png`

## Limitations & Follow-ups
- Optional AI floor-plan image recognition remains behind `AI_FLOOR_RECOGNITION_ENABLED = false`; manual PNG/JPEG tracing works fully offline without paid AI services.
- Background reference tracing images are stored inline as validated base64 data URLs (`<= 2 MB`) in `floor_versions.layout_metadata`; migrating large multi-floor raster plans to private object storage (S3/GCS) is recommended before wide multi-tenant rollout.
- Demand/staffing attribution items (`16–18`) remain tracked for a subsequent phase.
