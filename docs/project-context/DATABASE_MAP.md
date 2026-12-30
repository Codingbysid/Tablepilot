# TablePilot AI — Database Map

Schema reconstructed directly from Alembic migrations `001_m1_core.py` through `015_r9_1_1_revocation_trigger.py` (PostgreSQL 16 + `btree_gist`). Current head: `015_r9_1_1_revocation_trigger`.

## Entity-Relationship Diagram

```mermaid
erDiagram
  organizations ||--o{ outlets : owns
  outlets ||--|| outlet_state : "lock & revision"
  outlets ||--o{ memberships : "staff access"
  outlets ||--o{ policies : versions
  outlets ||--o{ services : hours
  outlets ||--o{ floor_versions : layouts
  floor_versions ||--o{ sections : contains
  floor_versions ||--o{ tables : places
  floor_versions ||--o{ combinations : approves
  physical_tables ||--o{ tables : "stable identity"
  physical_tables ||--o{ combination_members : joins
  combinations ||--o{ combination_members : groups
  physical_tables ||--o{ claims : reserves
  physical_tables ||--o{ closures : blocks
  physical_tables ||--o{ table_sessions : occupies
  contacts ||--o{ bookings : links
  contacts ||--o{ queue_entries : links
  bookings ||--o{ visits : seats
  queue_entries ||--o{ offers : receives
  visits ||--o{ table_sessions : spans
  visits ||--o{ checks : billed
  imports ||--o{ checks : batches
  physical_tables ||--o{ service_tasks : triggers
  visits ||--o{ service_tasks : tracks
  table_sessions ||--o{ service_tasks : links
  outlets ||--o{ staff_credentials : auth
  outlets ||--o{ staff_invitations : invites
  outlets ||--o{ staff_audit_events : audits
  outlets ||--o| onboarding_progress : gates
  outlets ||--o{ queue_priority_overrides : logs
  queue_entries ||--o{ queue_priority_overrides : overrides
  physical_tables ||--o{ queue_priority_overrides : targets
  bookings ||--o{ external_commitments : reconciles
```

## Double-Booking & Integrity Guarantees

| Table | Constraint / Index | Exact Protection |
| --- | --- | --- |
| `claims` | `EXCLUDE USING gist (outlet_id WITH =, table_id WITH =, window_utc WITH &&) WHERE (active)` | Hard DB-level prevention of overlapping active holds, bookings, offers, visits, or closures on any physical table. |
| `claims` | `CHECK (NOT isempty(window_utc) AND lower_inc(window_utc) AND NOT upper_inc(window_utc) AND NOT lower_inf(window_utc) AND NOT upper_inf(window_utc))` | Half-open bounded `[start, end)` intervals only. |
| `table_sessions` | `UNIQUE INDEX one_live_session_per_table (outlet_id, table_id) WHERE reset_at IS NULL` | At most one physically seated/cleaning session per table. |
| `offers` | `UNIQUE INDEX one_live_offer_per_queue_entry (outlet_id, queue_entry_id) WHERE status IN ('ACTIVE', 'ACKNOWLEDGED')` | One active/acknowledged offer per waiting party. |
| `floor_versions` | `UNIQUE INDEX uq_one_published_floor_per_outlet (outlet_id) WHERE status = 'PUBLISHED'` | Exactly one live published floor per outlet. |
| `memberships` | `UNIQUE INDEX uq_active_membership_per_user_outlet (outlet_id, user_id) WHERE active` | No duplicate active memberships. |
| `bookings` | `UNIQUE INDEX uq_booking_external_ref (outlet_id, external_provider, external_ref) WHERE external_ref IS NOT NULL` | Deduplicates external bookings. |
| `commands` | `UNIQUE (outlet_id, actor_scope, operation, idempotency_key)` | Replay-safe idempotency store. |
| `checks` | `UNIQUE (outlet_id, source, bill_id)` + `CHECK (refund_paise <= net_paise)` | Prevents duplicate revenue on CSV re-import. |
| `service_tasks` | `UNIQUE INDEX uq_service_tasks_active_dedup (outlet_id, dedup_key) WHERE dedup_key IS NOT NULL AND status IN ('OPEN','ACKNOWLEDGED','IN_PROGRESS','ESCALATED')` | Deduplicates open cleaning/bill/greeting tasks. |
| `service_tasks` | `fk_service_tasks_outlet_session (outlet_id, session_id) REFERENCES table_sessions(outlet_id, id)` | Tenant-scoped FK to active/historical table session (`010`). |
| `queue_priority_overrides` | `fk_qpo_outlet_queue_entry (outlet_id, queue_entry_id)`, `fk_qpo_outlet_table (outlet_id, table_id)` | Tenant-scoped composite FKs (`010`). |
| `staff_invitations` | `chk_staff_invitations_role`, `uq_staff_invitations_token_digest` | Valid role enum check + unique invitation token digest (`010`). |
| `tables` | `CHECK (min_party_size >= 1 AND min_party_size <= seats)`, `CHECK (rotation >= 0 AND rotation < 360)` | Floor builder invariants (`007`). |
| `outbox` | `UNIQUE (outlet_id, delivery_key)` | Deduplicated outbound delivery jobs. |

## Row-Level Security (RLS) & Runtime Role

- Non-superuser role `tablepilot_runtime` (`LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE`) created in `infra/init-db.sql` and `001_m1_core.py`.
- Migration `006_runtime_role_set_grant.py` grants `tablepilot_runtime TO CURRENT_USER WITH SET TRUE` for managed Postgres owners (Supabase/Cloud SQL).
- **Every outlet-scoped table (36 total across `001`–`010`)** has both `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` with policy `<table>_tenant_isolation`:
  - `USING` / `WITH CHECK`: `current_setting('app.bypass_rls', true) = 'on' OR outlet_id = NULLIF(current_setting('app.current_outlet_id', true), '')::uuid`.
- Verified non-tenant tables: `organizations`, `outlets`, `alembic_version`.

## Schema Evolution Summary (`001` → `015`)

1. **`001_m1_core`:** 21 core tables (`organizations`, `outlets`, `outlet_state`, `memberships`, `policies`, `services`, `floor_versions`, `sections`, `physical_tables`, `tables`, `combinations`, `combination_members`, `contacts`, `bookings`, `closures`, `claims`, `table_sessions`, `guest_grants`, `commands`, `events`, `outbox`).
2. **`002_m2_live_service`:** `visits`, `queue_entries`, `offers`, `predictions`, `recommendations` + `fk_table_sessions_visit`.
3. **`003_m3_operations`:** `roster`, `workload_snapshots`, `imports`, `checks`.
4. **`004_m4_whatsapp_and_channels`:** `channel_consents`, `channel_usage_caps`, `whatsapp_threads`, `whatsapp_messages`, `provider_webhooks`, `model_evaluations`; widens `bookings`/`visits` `source` CHECK to include `WHATSAPP`, `SWIGGY_DINEOUT`, `ZOMATO`, `DISTRICT`.
5. **`005_m5_aggregators`:** `aggregator_configs`, `external_commitments` (with `conflict_window_utc tstzrange`).
6. **`006_runtime_role_set_grant`:** `WITH SET TRUE` role grant.
7. **`007_r5_floor_builder`:** Adds `layout_metadata`, `draft_revision`, `notes` to `floor_versions`; `floor_name`, `color`, `unavailable` to `sections`; `shape`, `rotation`, `min_party_size`, `floor_name`, `locked`, `notes` to `tables`.
8. **`008_r6_server_workspace`:** Adds `stage_updated_at` and 14 meal stages to `table_sessions`; widens `memberships.role` to include `cleaner`, `captain`; extends `roster` (`status`, `is_temporary_support`, `reassigned_from_section`, `shift_started_at`, `shift_ended_at`, `version`); adds `service_tasks`.
9. **`009_r7_restaurant_intelligence`:** Adds `quoted_wait_low_minutes`, `quoted_wait_high_minutes`, `quoted_at` to `queue_entries` (backfilled); adds `memberships.session_version`; adds `staff_credentials`, `staff_invitations`, `staff_audit_events`, `onboarding_progress`, `queue_priority_overrides`.
10. **`010_r7_integrity_constraints`:** Adds composite FKs on `queue_priority_overrides` (`fk_qpo_outlet_queue_entry`, `fk_qpo_outlet_table`), `CHECK` on `staff_invitations.role` (`chk_staff_invitations_role`), `UNIQUE` on `staff_invitations.token_digest` (`uq_staff_invitations_token_digest`), and composite FK on `service_tasks (outlet_id, session_id)` (`fk_service_tasks_outlet_session`). Clean `downgrade()` verified against `tablepilot_test`.
11. **`011_r7_7_analytics_attribution`:** Makes `visits.arrived_at` nullable so no-shows and direct seats without prior check-in never fabricate an arrival time; widens `visits.status` CHECK to include `'ARRIVED_LEFT'` and `'UNABLE_TO_HONOUR'`; adds nullable attribution columns (`arrival_observed`, `guest_lateness_minutes`, `post_arrival_wait_minutes`, `schedule_lateness_minutes`, `disposition`) without fabricating legacy rows. Clean round-trip `upgrade -> downgrade -1 -> upgrade` verified against `tablepilot_test`.
12. **`012_r8_command_centre` (`012_r8_command_centre_and_reassignment.py`):** Adds `reassignment_recommendations` (composite FK to `bookings`, `booking_versions`, `proposed_moves`, TTL, status CHECK), `alert_states` (persistent ack/snooze/assign/resolve without hiding unresolved truth), and `service_reconciliations` (end-of-service ledger). All with `ENABLE` + `FORCE ROW LEVEL SECURITY` and `tablepilot_runtime` grants.
13. **`013_r9_pilot_readiness` (`013_r9_pilot_readiness.py`):** Extends `outlets` with `pilot_mode` (`DEMO`/`SHADOW`/`ASSISTED`/`LIVE`) and `is_synthetic` (backfills `BLR-01..03` to `DEMO` + `true`). Adds `reservation_imports`, `reservation_import_rows` (composite FKs to imports/bookings), `pilot_periods`, and `shadow_observations`. All with `ENABLE` + `FORCE ROW LEVEL SECURITY`. Full round-trip `upgrade -> downgrade 011 -> upgrade` verified on `tablepilot_test`.
14. **`014_r9_1_pilot_stabilisation` (`014_r9_1_pilot_stabilisation.py`):** Changes `outlets.pilot_mode` server default from `'ASSISTED'` to `'SHADOW'` without modifying existing rows (`downgrade()` restores `'ASSISTED'`). Round-trip `013 -> 014 -> 013 -> 014` verified on `tablepilot_test` and dev DB upgraded.
15. **`015_r9_1_1_revocation_trigger` (`015_r9_1_1_revocation_trigger.py`):** Installs `AFTER UPDATE OF session_version, active, role ON memberships` trigger (`trg_memberships_revocation`) invoking `tp_notify_staff_revocation()` to emit `pg_notify('tablepilot_revisions', 'revoke:' || NEW.outlet_id::text || ':' || NEW.user_id)`. Clean `downgrade()` drops trigger and function. Round-trip `014 -> 015 -> 014 -> 015` verified on `tablepilot_test` and dev DB upgraded.

## Constraint Gaps & Downgrade Notes

- **Resolved in `010`:** Composite FKs on `queue_priority_overrides`, `CHECK` on `staff_invitations.role`, `UNIQUE` on `staff_invitations.token_digest`, and composite FK on `service_tasks.session_id`.
- **`008` downgrade:** `downgrade()` still omits reverting `table_sessions_meal_stage_check` and `memberships_role_check` (left unchanged in Phase 1).
- **`claims`:** No FK on `claims.owner_id` (polymorphic across `HOLD`/`BOOKING`/`OFFER`/`VISIT`/`CLOSURE`). Application-level `owner_id` mismatch for combination seating was fixed in Phase 1 (`AUD-H02`).
- **Unbounded growth:** `commands`, `events`, `predictions`, `whatsapp_messages`, and `provider_webhooks` have no retention/partitioning policy. (`run_retention_job()` for notes/contacts PII is now scheduled in `worker/__main__.py` via `AUD-M03`.)
