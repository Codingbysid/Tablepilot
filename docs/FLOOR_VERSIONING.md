# TablePilot AI — Floor Versioning, Drafts & Safe Publication (R5)

## 1. Database Schema (`007_r5_floor_builder.py`)
Additive, backward-compatible migration extending existing floor tables:
- `floor_versions`:
  - `layout_metadata jsonb NOT NULL DEFAULT '{}'::jsonb` — stores `floors`, non-bookable `elements`, `section_bounds`, and validated `background_image` metadata.
  - `draft_revision integer NOT NULL DEFAULT 1` — monotonically incremented on every draft save for optimistic concurrency control.
  - `notes text NULL` — optional draft/restore note.
- `sections`:
  - `floor_name text NOT NULL DEFAULT 'Ground Floor'`
  - `color text NOT NULL DEFAULT '#0F766E'`
  - `unavailable boolean NOT NULL DEFAULT false`
- `tables`:
  - `shape text NOT NULL DEFAULT 'rect'` (`square`, `rect`, `circle`, `booth`, `communal`, `bar`)
  - `rotation integer NOT NULL DEFAULT 0` (`CHECK (rotation >= 0 AND rotation < 360)`)
  - `min_party_size integer NOT NULL DEFAULT 1` (`CHECK (min_party_size >= 1 AND min_party_size <= seats)`)
  - `floor_name text NOT NULL DEFAULT 'Ground Floor'`
  - `locked boolean NOT NULL DEFAULT false`
  - `notes text NULL`

## 2. Draft Isolation & Physical Identity
- Live service always reads the single `status = 'PUBLISHED'` version (`uq_one_published_floor_per_outlet`).
- Edits occur exclusively inside the `status = 'DRAFT'` version.
- Renaming a table preserves its `physical_table_id`, keeping all active/future `claims` and `table_sessions` intact.
- Duplicating or copy-pasting clears `physical_table_id` and sets `is_new: true`, guaranteeing a fresh UUID.
- Duplicate `physical_table_id` values in one draft payload are rejected with `422 DUPLICATE_PHYSICAL_TABLE`.

## 3. Optimistic Concurrency & API Endpoints
All routes are mounted under `/v1/outlets/{outlet_id}` and require `manager`/`owner` role:
- `GET /floor-draft` — returns current `DRAFT` (or a read-only copy of `PUBLISHED` if no draft exists) with `draft_revision`.
- `PUT /floor-draft` — requires `Idempotency-Key`. If `expected_draft_revision` is supplied and differs from the stored `draft_revision`, returns `409 DRAFT_CONFLICT` without overwriting another manager's work.
- `POST /floor-draft/preview` — computes exact publication diff (`tables_added`, `tables_removed`, `capacity_changes`, `section_changes`, `affected_bookings`, `total_seats_before`, `total_seats_after`, `blocking_errors`, `warnings`, `can_publish`) without mutating state.
- `POST /publish` — accepts optional `draft_id` and `expected_draft_revision`. Rejects stale drafts (`409 DRAFT_CONFLICT`) and blocks publishing (`409 FLOOR_PUBLISH_STRANDS_CLAIMS`) if any active claim (`BOOKING`, `HOLD`, `OFFER`, `VISIT`) or live `table_sessions` row (`reset_at IS NULL`) would lose its table, drop below party size, or lose a required verified feature. On commit, archives the previous `PUBLISHED` version, promotes the draft, bumps `outlet_state.revision`, and notifies SSE clients (`notify_outlet_revision`).
- `GET /floor-versions` — lists all versions (`DRAFT`, `PUBLISHED`, `ARCHIVED`) with table and active seat counts.
- `POST /floor-versions/{version_id}/restore` — copies any historical version into the `DRAFT` slot without altering live service until explicitly published.
