# Staff Workspace & Live Coordination Architecture (`R6` / `R7`)

This document describes the Phase R6 mobile-first server workspace, extended meal lifecycle, deduplicated service task system, and live claim-based staff coordination architecture.

## 1. Installable PWA & Offline Safety Rules

- **Manifest:** `apps/web/public/manifest.json` (linked in `apps/web/src/app/layout.tsx`, `themeColor: "#0F766E"`).
- **No service-worker PII caching:** Intentionally omits any service worker caching guest names, contact info, or live floor snapshots.
- **Offline read-only guard:** When `/floor`, `/tasks`, or `/auth/me` fails with network/5xx errors, the workspace preserves the last permitted snapshot in memory, renders an amber `Offline — showing last snapshot (read-only)` banner with `Reconnect`, and disables all mutation controls. On `401`, private client state is cleared immediately and staff are prompted to sign in again.
- **Real-time updates:** Subscribes to tenant-scoped SSE revision hints with 10s polling fallback and ignores stale out-of-order responses (`flRes.data.revision >= latestRevRef.current`).

## 2. Meal Lifecycle & Safety Semantics

Supported `table_sessions.meal_stage` values (migration `008_r6_server_workspace`):
- `NEWLY_SEATED`, `MENU_PROVIDED`, `ORDERING`, `ORDER_TAKEN`, `STARTERS_SERVED`, `DINING`, `MAIN_SERVED`, `DESSERT`, `DESSERT_SERVED`, `BILL_REQUESTED`, `PAYMENT`, `PAYMENT_COMPLETED`, `FINISHING`, `CLEANING`.

Key invariants:
- **Legitimate stage skipping** is permitted via the `Stage` sheet (e.g., café jumping from `ORDER_TAKEN` to `BILL_REQUESTED`).
- **Audited corrections** record `previous_stage` and optional `correction_reason` in `events`.
- **Payment never releases a table:** `PAYMENT` / `PAYMENT_COMPLETED` leaves the session `OCCUPIED` and triggers wait-time recomputation only.
- **Explicit departure required:** Direct `update_meal_stage(..., "CLEANING")` returns `422 DEPARTURE_REQUIRED`. Only `mark_departed` enters `CLEANING` and creates a deduplicated `TABLE_CLEANING` task. Only `reset_table` (permitted for `cleaner` and authorized staff) marks the table ready and auto-completes the cleaning task.
- **`stage_updated_at`:** Populated from `seated_at` on migration/seed backfill and updated to effective clock `now_utc` on every stage transition so demo clock deltas remain accurate.

## 3. Roles & Permissions

Migration `008_r6_server_workspace` expands `memberships.role` to:
`guest`, `cleaner`, `server`, `captain`, `host`, `manager`, `owner`.

- `cleaner` (rank 1): read-only floor/tasks access for their outlet; permitted mutation restricted strictly to `reset_table`.
- `server` (rank 1): section-scoped active tables, meal-stage updates, note acknowledgement, task lifecycle, assistance requests, departure; **no bookings directory, revenue metrics, or manager controls**.
- `captain` (rank 2): server capabilities with elevated shift coordination scope.
- `manager` / `owner`: full `/staff` coordination screen including live transfers, temporary support, unavailable/shift controls, and shortage visibility.

## 4. `service_tasks` Schema & Deduplication

Created in `008_r6_server_workspace.py` with:
- Composite primary key `(outlet_id, id)` and composite foreign keys to `physical_tables(outlet_id, id)` and `visits(outlet_id, id)`.
- Forced PostgreSQL RLS policy `service_tasks_tenant_isolation`.
- Partial unique index `uq_service_tasks_active_dedup` on `(outlet_id, dedup_key)` WHERE `status IN ('OPEN', 'ACKNOWLEDGED', 'IN_PROGRESS', 'ESCALATED')`.
- **9 task types:** `NEW_GUESTS_SEATED`, `WATER_REQUESTED`, `HIGH_CHAIR_REQUIRED`, `SERVICE_ASSISTANCE`, `BIRTHDAY_ARRANGEMENT`, `ACCESSIBILITY_ASSISTANCE`, `BILL_REQUESTED`, `TABLE_CLEANING`, `MANAGER_ASSISTANCE`.
- **6 statuses:** `OPEN`, `ACKNOWLEDGED`, `IN_PROGRESS`, `COMPLETED`, `CANCELLED`, `ESCALATED`.

## 5. Claim-Based, Section-Order-Independent Staffing Attribution

Both `apps/api/app/services/r6_coordination.py` and `apps/api/app/services/intelligence_service.py` compute section load from real physical table allocations rather than `sections[0]`:
- Active sessions are deduplicated by `visit_id` so combined-table parties are counted **once**.
- Upcoming confirmed bookings resolve their section via active `claims` → `physical_tables` → `sections`; bookings without an assigned claim are reported separately in `unassigned_future_demand`.
- Default pilot workload weights: `NEWLY_SEATED=3`, `MENU_PROVIDED/ORDERING/ORDER_TAKEN/BILL_REQUESTED/PAYMENT/PAYMENT_COMPLETED=2`, `STARTERS_SERVED/DINING/MAIN_SERVED/DESSERT/DESSERT_SERVED/FINISHING/CLEANING=1`; budget `6` pts/server.
- `required = max(min_coverage, ceil(workload_points / points_per_server))`.
- Section indicators: `GREEN` (surplus/healthy), `AMBER` (at capacity / elevated), `RED` (deficit / shortage), `GREY` (inactive section).
- Transfer proposals only pick donors that retain both `min_coverage` and sufficient workload budget, ordered deterministically by deficit descending / surplus descending — completely invariant to database `sections.sort_order`.

## 6. R6 API Endpoints (`/v1/outlets/{outlet_id}/...`)

All write endpoints require `Idempotency-Key` and support optimistic locking via `If-Match`.

| Method | Path | Role | Purpose |
| --- | --- | --- | --- |
| `GET` | `/tasks` | `cleaner`+ | List tasks filtered by `status`, `section`, `include_completed` (section-scoped for `server`) |
| `POST` | `/tasks` | `cleaner`+ | Create a deduplicated service task (`dedup_key` optional) |
| `POST` | `/tasks/{task_id}/actions` | `cleaner`+ | `accept`, `start`, `complete`, `cancel`, `reassign`, `escalate` |
| `GET` | `/staff-coordination` | `manager`+ | Section workload cards, roster, recommendations, shortages, `unassigned_future_demand` |
| `POST` | `/staff-coordination/actions` | `manager`+ | `assign_section`, `reassign_section`, `add_temporary_support`, `mark_unavailable`, `start_shift`, `end_shift`, `approve_transfer`, `dismiss_recommendation` (persists both `roster` and `memberships.section_scope`) |

## 7. Localization (`apps/web/src/lib/i18n.ts`)

Centralized translation dictionary supporting English (`en`), Hindi (`hi`), and Kannada (`kn`) for bottom navigation, KPI counters, offline warnings, meal stages, task actions, and profile controls.

## 8. Database Migration Instructions

```bash
cd apps/api
alembic upgrade head  # Applies 009_r7_restaurant_intelligence on top of 008_r6_server_workspace
python -m app.scripts.seed_demo  # Seeds BLR-01, BLR-02, and BLR-03 idempotently incl. 13 R6 staff & 5 tasks
```

## 9. R7 operational decisions and staff identity

- Floor, waitlist, walk-in preview and recommendations share one current decision snapshot. Quoted waits remain historical.
- Host table selection clears the selected party so combination seating can show `M8+M9`.
- Local demo still offers the role selector. Password login, invitations, deactivation and onboarding are available. Production disables demo login and the demo clock.
- Captain can read the floor and cannot publish a layout. Cleaner remains limited to reset.
- Integration health never marks simulated partners as connected.
