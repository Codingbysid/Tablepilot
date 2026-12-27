# TablePilot AI — Database Integrity & Recovery Report (`integration/r1-r6-audit`)

## 1. Migrations Verified (`001`–`007`)
Executed against both `tablepilot` (dev) and `tablepilot_test` (test) on PostgreSQL 16 (`btree_gist` enabled):
- `001_m1_core` — core schema, composite `(outlet_id, id)` FKs, `claims` GiST exclusion constraint, `one_live_session_per_table`, RLS policies
- `002_m2_live_service` — queue, offers, visits, predictions, recommendations
- `003_m3_operations` — roster, workload snapshots, checks, imports
- `004_m4_whatsapp_and_channels` — channel consents, usage caps, WhatsApp threads, webhook dedup
- `005_m5_aggregators` — external commitments, aggregator configs
- `006_runtime_role_set_grant` — non-superuser `SET ROLE tablepilot_runtime` grant
- `007_r5_floor_builder` — `floor_versions.layout_metadata`/`draft_revision`/`notes`, `sections.floor_name`/`color`/`unavailable`, `tables.shape`/`rotation`/`min_party_size`/`floor_name`/`locked`/`notes`

## 2. Seed Idempotency
Executed `python3 -m app.scripts.seed_demo` **twice consecutively**:
- `BLR-01`, `BLR-02`, and `BLR-03` (`40 tables`, `150 seats`, `4 sections`) seeded cleanly with zero duplicate key errors or overlapping claims.

## 3. BLR-03 Full Dinner Shift Simulation (18:00 IST → 23:00 IST)
Source: `tests/test_r1_r6_integration_audit.py::test_blr03_full_dinner_shift_6pm_to_11pm_and_db_integrity` (**PASSED**, `2.55s`)

| Metric | Value |
| --- | ---: |
| Outlet / Tables | `BLR-03` / `40` tables (`150` seats) |
| Final `outlet_state.revision` | `55` |
| Audit `events` recorded | `55` (exact 1:1 monotonic match) |
| Walk-ins seated immediately | `3` |
| Waitlist joined / offered / acked / seated / left | `4 / 1 / 1 / 1 / 1` |
| Phone bookings created / modified / rejected (out-of-hours) | `4 / 1 / 1` |
| Bookings checked in / seated / no-show (post-10m grace) | `1 / 1 / 1` |
| Allergy note acked / meal stage updated | `1 / 1` |
| Direct occupied resets blocked (`409 TABLE_STILL_OCCUPIED`) | `1` |
| Transfers completed (`move_party`) | `1` |
| Tables departed / reset cleanly | `3 / 4` |
| Emergency closures created / host reopen blocked (`403`) / manager reopened | `1 / 1 / 1` |
| Overlapping active `claims` | **`0`** |
| Duplicate live `table_sessions` (`reset_at IS NULL`) | **`0`** |
| Stale active `claims` on cancelled/no-show/expired bookings | **`0`** |
| Cross-outlet RLS leaks (`BLR-03` → `BLR-02` context) | **`0`** |

## 4. Isolated Backup & Restore Recovery (`infra/test_recovery.sh`)
- Dump file size: `151,583 bytes` (`pg_dump -Fc tablepilot`)
- Restored into isolated database `tablepilot_recovery_test`
- Verified row counts: `outlets=3`, `bookings=13`, `claims=32`, `table_sessions=18`
- `overlapping_active_claims`: **`0`**
- GiST constraint present & active: `claims_outlet_id_table_id_window_utc_excl` (`contype = 'x'`)
- Result: **SUCCESS**

## 5. Additional Concurrency & Security Invariants Verified
- 50-connection concurrent hold race (`test_a01_race_50_concurrent_holds_idempotency_and_expiry`): **PASS**
- Forced RLS on every tenant-owned table (`test_all_tenant_tables_have_forced_rls`): **PASS**
- Production disables demo auth, demo clock, demo outlets, and simulator routes: **PASS**
