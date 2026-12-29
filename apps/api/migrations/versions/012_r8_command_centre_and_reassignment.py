"""R8 command centre: reassignment recommendations, alert states, service reconciliations.

Revision ID: 012_r8_command_centre
Revises: 011_r7_7_analytics_attribution
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "012_r8_command_centre"
down_revision: str | None = "011_r7_7_analytics_attribution"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _tenant_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_policies
                WHERE tablename = '{table}' AND policyname = '{table}_tenant_isolation'
            ) THEN
                CREATE POLICY {table}_tenant_isolation ON {table}
                USING (
                    current_setting('app.bypass_rls', true) = 'on'
                    OR outlet_id = NULLIF(current_setting('app.current_outlet_id', true), '')::uuid
                )
                WITH CHECK (
                    current_setting('app.bypass_rls', true) = 'on'
                    OR outlet_id = NULLIF(current_setting('app.current_outlet_id', true), '')::uuid
                );
            END IF;
        END
        $$
        """
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO tablepilot_runtime")


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS reassignment_recommendations (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            input_revision bigint NOT NULL,
            trigger_booking_id uuid NOT NULL,
            booking_versions jsonb NOT NULL,
            proposed_moves jsonb NOT NULL,
            affected_queue_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
            delay_before_minutes integer NOT NULL,
            delay_after_minutes integer NOT NULL,
            estimated_delay_reduction_minutes integer NOT NULL,
            evidence_mode text NOT NULL
                CHECK (evidence_mode IN ('DETERMINISTIC_RULES', 'EMPIRICAL_SURVIVAL')),
            risk_level text NOT NULL
                CHECK (risk_level IN ('WATCH', 'AT_RISK', 'CRITICAL', 'BLOCKED')),
            explanation text NOT NULL,
            required_role text NOT NULL DEFAULT 'host'
                CHECK (required_role IN ('host', 'captain', 'manager', 'owner')),
            status text NOT NULL DEFAULT 'PENDING'
                CHECK (status IN ('PENDING', 'ACCEPTED', 'DISMISSED', 'EXPIRED', 'SUPERSEDED')),
            expires_at timestamptz NOT NULL,
            decided_by text NULL,
            decided_at timestamptz NULL,
            decision_note text NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id),
            CONSTRAINT fk_reassignment_trigger_booking
                FOREIGN KEY (outlet_id, trigger_booking_id)
                REFERENCES bookings(outlet_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_reassignment_recs_status_exp
            ON reassignment_recommendations (outlet_id, status, expires_at)
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_reassignment_recs_trigger_booking
            ON reassignment_recommendations (outlet_id, trigger_booking_id)
        """
    )
    _tenant_rls("reassignment_recommendations")

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS alert_states (
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            alert_key text NOT NULL,
            status text NOT NULL DEFAULT 'OPEN'
                CHECK (status IN ('OPEN', 'ACKNOWLEDGED', 'SNOOZED', 'RESOLVED')),
            assigned_to_user_id text NULL,
            snoozed_until_utc timestamptz NULL,
            acknowledged_by text NULL,
            acknowledged_at timestamptz NULL,
            resolved_by text NULL,
            resolved_at timestamptz NULL,
            note text NULL,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, alert_key)
        )
        """
    )
    _tenant_rls("alert_states")

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS service_reconciliations (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            service_date date NOT NULL,
            shift_name text NOT NULL,
            summary_json jsonb NOT NULL,
            closed_by text NOT NULL,
            closed_at timestamptz NOT NULL DEFAULT now(),
            notes text NULL,
            PRIMARY KEY (outlet_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_service_reconciliations_date
            ON service_reconciliations (outlet_id, service_date DESC)
        """
    )
    _tenant_rls("service_reconciliations")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS service_reconciliations")
    op.execute("DROP TABLE IF EXISTS alert_states")
    op.execute("DROP TABLE IF EXISTS reassignment_recommendations")
