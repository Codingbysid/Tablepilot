"""Immediate PG NOTIFY trigger on memberships revocation (R9.1.1 M-03).

Mirrors app/adapters/sse.py notify_staff_revocation(): channel `tablepilot_revisions`,
payload `revoke:{outlet_id}:{user_id}`. Fires on session_version change or deactivation,
so even direct DB updates close live SSE streams on every API replica.

Revision ID: 015_r9_1_1_revocation_trigger
Revises: 014_r9_1_pilot_stabilisation
"""
from __future__ import annotations

from alembic import op

revision = "015_r9_1_1_revocation_trigger"
down_revision = "014_r9_1_pilot_stabilisation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION tp_notify_staff_revocation()
        RETURNS trigger AS $$
        BEGIN
            IF (NEW.session_version IS DISTINCT FROM OLD.session_version)
               OR (OLD.active IS TRUE AND NEW.active IS FALSE)
               OR (NEW.role IS DISTINCT FROM OLD.role) THEN
                PERFORM pg_notify(
                    'tablepilot_revisions',
                    'revoke:' || NEW.outlet_id::text || ':' || NEW.user_id
                );
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute("DROP TRIGGER IF EXISTS trg_memberships_revocation ON memberships")
    op.execute(
        """
        CREATE TRIGGER trg_memberships_revocation
        AFTER UPDATE OF session_version, active, role ON memberships
        FOR EACH ROW
        EXECUTE FUNCTION tp_notify_staff_revocation()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_memberships_revocation ON memberships")
    op.execute("DROP FUNCTION IF EXISTS tp_notify_staff_revocation()")
