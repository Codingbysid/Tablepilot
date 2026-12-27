# Migration report

Head: `009_r7_restaurant_intelligence`  
Revises: `008_r6_server_workspace`

Adds quoted wait columns, `memberships.session_version`, `staff_credentials`, `staff_invitations`, `staff_audit_events`, `onboarding_progress`, `queue_priority_overrides`. Quoted waits are backfilled from existing wait columns. RLS is forced on new tenant tables.

Demo DB `alembic current`: `009_r7_restaurant_intelligence (head)`.

Downgrade drops the new tables/columns. Quoted-wait backfill is additive; dropping those columns loses the historical quote copy but does not delete queue rows.

Fresh-database migration from empty and upgrade-from-008 were part of earlier R7 work; this pass confirmed the demo database is on head. Status: PASS for local head; staging migration UNVERIFIED.
