# TablePilot AI · R6 Multi-User Staff Simulation (`BLR-03`)

Synthetic disposable-environment simulation executed via `tests/test_r6_server_workspace.py` and `apps/web/e2e/r6_server_workspace.spec.ts` against PostgreSQL 16 (`008_r6_server_workspace`).

## Roster Topology (`BLR-03 — The Garden Social`)

- **Physical layout:** 40 tables, 150 seats, 4 sections (`MAIN` 14 tables/52 seats, `ROOFTOP` 10/40, `GARDEN` 10/34, `PRIVATE` 6/24).
- **Seeded R6 staff (13 operational members + owner):** 1 manager, 2 hosts, 8 servers across the 4 sections, 2 cleaners (`cleaner` role scoped to `reset_table` only).
- **Initial seeded tasks (5 deduplicated):** `M3` cleaning, `R2` cleaning, `G7` cleaning, `M8` urgent allergy note review, `R4` high chair.

## Scenarios Verified

| Scenario | Verified Outcome | Test Source |
| --- | --- | --- |
| New seating & notification | `NEW_GUESTS_SEATED` task auto-created inside seating tx; visible to assigned section scope | `test_r6_full_service_lifecycle_tasks_cleaner_and_concurrency` |
| Meal-stage skipping & audited correction | Skipping stages (e.g., `ORDER_TAKEN` → `BILL_REQUESTED`) permitted; backward correction records `previous_stage` and `correction_reason` | `test_r6_full_service_lifecycle_tasks_cleaner_and_concurrency` |
| Payment without departure | `PAYMENT_COMPLETED` keeps table `OCCUPIED`, never creates a cleaning task, never releases claims, triggers wait-range recompute | `test_r6_full_service_lifecycle_tasks_cleaner_and_concurrency` |
| Direct occupied → cleaning blocked | `update_meal_stage(..., "CLEANING")` rejected with `422 DEPARTURE_REQUIRED` | `test_r6_full_service_lifecycle_tasks_cleaner_and_concurrency` |
| Departure → cleaning → reset | `mark_departed` moves session to `CLEANING` and creates one deduplicated `TABLE_CLEANING` task; `cleaner` marks `reset_table` ready, auto-completing the task | `test_r6_full_service_lifecycle_tasks_cleaner_and_concurrency` |
| Cleaner role enforcement | `cleaner` can read floor and call `reset_table`, denied from bookings directory and seating/stage/departure actions | `test_r6_full_service_lifecycle_tasks_cleaner_and_concurrency` |
| Task deduplication & concurrency | Repeated identical `dedup_key` returns single active task; concurrent stale `If-Match` updates reject conflict | `test_r6_full_service_lifecycle_tasks_cleaner_and_concurrency` |
| Role revocation | Revoking membership immediately returns `403` on subsequent API requests | `test_r6_full_service_lifecycle_tasks_cleaner_and_concurrency` |
| Cross-outlet isolation | `BLR-02` cannot read or mutate `BLR-03` tasks or staff coordination data (RLS + composite FKs) | `test_r6_full_service_lifecycle_tasks_cleaner_and_concurrency` |
| Live staff transfer | `approve_transfer` updates both `roster` and `memberships.section_scope` atomically; source and destination workload counts recalculate immediately | `test_r6_staff_coordination_live_transfer_and_section_order_independence` |
| Section-order independence | Reversing `sections.sort_order` in DB produces identical workload points, required servers, and transfer recommendations (`PRIVATE → MAIN`, `ROOFTOP shortage`) | `test_r6_staff_coordination_live_transfer_and_section_order_independence` |
| Multi-context live browser sync | Server 390×844 mobile + Manager 1440×900 desktop: 1-tap meal-stage change completes in `186ms` (`< 2000ms`), auto-creates `BILL_REQUESTED` task badge | `apps/web/e2e/r6_server_workspace.spec.ts` |
| Offline Wi-Fi loss guard | Simulated `503` shows read-only offline banner and disables all table/task write buttons | `apps/web/e2e/r6_server_workspace.spec.ts` |

## Snapshot Consistency Check (Seeded `BLR-03` @ `2027-01-09 19:30 IST`)

Observed in `qa/r6/SCREENSHOTS/r6-manager-staff-coordination-1440x900.png`:
- **Outdoor Garden (`GARDEN`):** `AMBER` · 3 tables · 10 covers · Load `11 pts` · Staff `2 / req 2 (min 1)`
- **Main Dining (`MAIN`):** `RED` · 5 tables · 18 covers · Load `15 pts` · Staff `2 / req 3 (min 2)`
- **Private Dining (`PRIVATE`):** `GREEN` · 2 tables · 6 covers · Load `3 pts` · Staff `2 / req 1 (min 1)`
- **Rooftop (`ROOFTOP`):** `RED` · 4 tables · 14 covers · Load `13 pts` · Staff `2 / req 3 (min 2)`
- **Recommendation:** `Move 1 server: PRIVATE → MAIN` (both source min coverage and workload capacity preserved)
- **Shortage:** `ROOFTOP shortage (1) — No eligible surplus staff available to transfer`
- **Unassigned future demand:** `0`
