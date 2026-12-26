# TablePilot AI — Interactive Floor-Plan Builder Architecture (R5)

## 1. Single Geometry Rendering Approach
The Floor-Plan Builder (`apps/web/src/components/floor-builder/`) uses **SVG** as its single primary rendering engine—matching the Live Floor (`FloorCanvas.tsx`). There are **no duplicated Canvas/WebGL geometry systems** and no heavy third-party canvas runtime dependencies. Logical coordinates (`0..5000`) are stored independently of browser viewport size, zoom level, and pan offset.

## 2. Module Breakdown
- `apps/web/src/components/floor-builder/builderTypes.ts`
  - Shared TypeScript interfaces for `BuilderTable`, `BuilderSection`, `BuilderCombo`, `BuilderElement` (non-bookable structural/restaurant/accessibility objects), `BackgroundTraceConfig`, `LayoutMetadata`, `ValidationIssue`, `PublishPreviewData`, and `FloorVersionItem`.
  - Complete object library presets: 10 operational table types, 9 structural markers, 8 restaurant zones, and 6 accessibility markers.
  - Client live validation engine (`validateBuilderDocument`) detecting blocking errors (duplicates, invalid capacities, bounds, unknown sections, stranded protected/occupied tables, invalid combinations) and warnings (overlaps, tight spacing, distant combinations, missing entrance, physical accessibility verification reminder).
  - Starter draft templates: Compact Cafe (12), Casual Dining (25), Premium Restaurant (40), Multi-Section Restaurant (60 across 2 floors), Rooftop Restaurant (20), and Blank Canvas.
  - `AI_FLOOR_RECOGNITION_ENABLED = false` feature flag keeps optional AI floor tracing disabled with zero fabricated detection; manual PNG/JPEG tracing works offline.
- `apps/web/src/components/floor-builder/ToolboxPanel.tsx`
  - Pointer mode (`Select` / `Pan`), draggable/clickable libraries, multi-floor and section manager (colors, min staffing, paused toggle, live table/seat/accessible/combo stats), background PNG/JPEG upload (`<= 2 MB`), and starter templates.
- `apps/web/src/components/floor-builder/BuilderCanvas.tsx`
  - Interactive SVG canvas with grid, snap-to-grid (`20px`), smart alignment guides (`6px` threshold), 4-corner resize handles, top rotation handle, Shift+click multi-select, combination link overlays, and reference background tracing image.
  - **Performance invariant:** `pointermove` updates only local in-memory preview maps (`liveTables`, `liveElements`) with **zero network calls**. History snapshots and debounced autosave trigger only on `pointerup` when geometry actually changed.
  - **Touch guard:** On touch pointers, dragging only begins on already-selected objects to prevent accidental displacement while scrolling/panning.
- `apps/web/src/components/floor-builder/PropertiesPanel.tsx`
  - Single-object inspector with accessible numeric X/Y/W/H/rotation inputs, `physical_table_id` badge, verified physical features vs optional preferences, lock toggle, duplicate (new identity), delete, and multi-select combination builder (custom `effective_seats` independent of arithmetic sum).
- `apps/web/src/components/floor-builder/PublishPreviewDialog.tsx`
  - Modal rendering server `/floor-draft/preview` diffs (seats before/after, tables added/removed, capacity changes, protected booking verification, blocking errors, warnings) plus Version History dialog with one-click Restore-to-Draft.
- `apps/web/src/app/staff/[outletId]/editor/page.tsx`
  - Full-bleed workspace inside `ApplicationShell` with top toolbar, desktop 3-column layout, responsive tablet/mobile tabs + accessible list view fallback, keyboard shortcuts (disabled inside form inputs), debounced autosave (`2500ms`), and bottom status bar with clickable validation issues.

## 3. Non-Bookable vs Operational Objects
- Operational tables are stored in `tables` (referencing immutable `physical_tables.id`).
- Structural, restaurant, and accessibility markers live strictly in `floor_versions.layout_metadata.elements` and **never** enter bookable inventory, planner capacity, or `claims`.
- Drawings never imply legal accessibility compliance; managers must explicitly verify physical capabilities (`verified_features`).

## 4. Security & Tenant Isolation
- All floor-builder endpoints enforce `manager`/`owner` authorization and `(outlet_id, ...)` scoping via PostgreSQL RLS (`set_tenant_context`).
- Background tracing images are strictly validated for `image/png` or `image/jpeg` data URLs and `<= 2 MB` size on both client and server.
