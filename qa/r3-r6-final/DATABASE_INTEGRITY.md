# TablePilot AI — Database Integrity Report (`integration/r1-r6-final`)

## Migrations

Independently executed:

- Fresh database `tablepilot_migrate_audit`: `alembic upgrade head` applied `001` through `008_r6_server_workspace`.
- `tablepilot` and `tablepilot_test`: `alembic current` = `008_r6_server_workspace`.
- GiST exclusion `claims_outlet_id_table_id_window_utc_excl` present after upgrade.

`008` adds R6 service tasks, cleaner/captain roles, expanded meal stages, and roster live status.

## Seed and reset

- `demo-reset` for BLR-01/02/03 returned 200.
- `seed_demo` ran twice with no duplicate-key errors.
- After reset, floor versions were published only: BLR-01 1, BLR-02 1, BLR-03 1. No leftover DRAFT floors.
- Published tables/seats: BLR-01 4/16, BLR-02 4/16, BLR-03 40/150.

## Live invariants after reset (`tablepilot`)

| Check | Result |
| --- | --- |
| Overlapping active claims | 0 |
| Duplicate live sessions | 0 |
| Stale active claims on cancelled/no-show/expired bookings | 0 |
| Forced RLS on bookings, claims, queue_entries, service_tasks, table_sessions | enabled + forced |

## Dinner simulation invariants (`tablepilot_test`)

`test_blr03_full_dinner_shift_6pm_to_11pm_and_db_integrity` independently executed and printed:

```
BLR03_SIMULATION_SUMMARY={"outlet": "BLR-03", "tables": 40, "revision": 56, "events_recorded": 56, "overlapping_active_claims": 0, "duplicate_live_sessions": 0, "stale_active_claims": 0, "rls_cross_outlet_leaks": 0, "metrics": {"walkins_seated": 3, "combo_seated": 0, "waitlist_joined": 4, "offers_issued": 1, "offers_acked": 1, "queue_seated": 1, "queue_skipped": 0, "queue_left": 1, "bookings_created": 4, "bookings_modified": 1, "bookings_mod_rejected": 1, "bookings_checked_in": 1, "bookings_seated": 1, "no_shows_marked": 1, "stage_updates": 1, "notes_acked": 1, "tables_departed": 3, "tables_reset": 4, "direct_reset_blocked": 1, "transfers_completed": 1, "closures_created": 1, "closures_reopened": 1, "staff_transfers": 1, "cleaner_resets": 3, "cleaning_tasks_completed": 0}}
```

Clock points exercised: 18:00, 18:45, 19:30, 20:15, 21:00, 22:30, 23:00 IST. Includes walk-ins, reservations, waitlist offer/ack/seat, delay/no-show, meal stage, table transfer, cleaner resets, staff section transfer, emergency closure/reopen.

`combo_seated=0` because no approved combination was fully open at 19:30. Combination seating is covered separately by `test_r4_combination_seating_and_component_lifecycle`.

## Recovery

Independent dump/restore, not the compose helper (`docker compose` plugin was unavailable; `docker-compose` and `docker exec tablepilot-postgres` were used):

- Dump size: 164,471 bytes
- Restored outlets 3, bookings 29, claims 48, table_sessions 18, service_tasks 5
- Overlapping active claims: 0
- GiST exclusion intact
