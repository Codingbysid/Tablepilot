# Database integrity

Dinner simulation `BLR03_SIMULATION_SUMMARY`:

- revision 71, events 71
- overlapping_active_claims 0
- duplicate_live_sessions 0
- stale_active_claims 0
- rls_cross_outlet_leaks 0
- combo_seated 1
- queue_skipped 5
- cleaning_tasks_completed 6

Independent audit integrity report after workflow mutations: overlapping=[], duplicate_live_sessions=[], stranded_offers=[], stale claims=[].

Read-only report: `GET /v1/outlets/{id}/integrity-report`.  
Repair preview: `GET /v1/outlets/{id}/integrity-repair` is dry-run and does not mutate.

Status: PASS for live seeded/simulated invariants. Historical shared-data repair apply remains unimplemented.
