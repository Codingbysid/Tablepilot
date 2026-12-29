"""R7.7 reservation analytics attribution: nullable arrived_at, explicit outcomes, attribution columns.

Revision ID: 011_r7_7_analytics_attribution
Revises: 010_r7_integrity_constraints
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "011_r7_7_analytics_attribution"
down_revision: str | None = "010_r7_integrity_constraints"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE visits ALTER COLUMN arrived_at DROP NOT NULL")
    op.execute(
        """
        DO $$
        DECLARE
            con_name text;
        BEGIN
            FOR con_name IN
                SELECT c.conname
                FROM pg_constraint c
                JOIN pg_class t ON t.oid = c.conrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                WHERE n.nspname = current_schema()
                  AND t.relname = 'visits'
                  AND c.contype = 'c'
                  AND pg_get_constraintdef(c.oid) ILIKE '%status%'
            LOOP
                EXECUTE format('ALTER TABLE visits DROP CONSTRAINT IF EXISTS %I', con_name);
            END LOOP;
        END
        $$
        """
    )
    op.execute(
        """
        ALTER TABLE visits
            ADD CONSTRAINT chk_visits_status CHECK (
                status IN (
                    'SEATED',
                    'COMPLETED',
                    'LEFT_UNSEATED',
                    'NO_SHOW',
                    'ABANDONED',
                    'ARRIVED_LEFT',
                    'UNABLE_TO_HONOUR'
                )
            )
        """
    )
    op.execute(
        """
        ALTER TABLE visits
            ADD COLUMN IF NOT EXISTS arrival_observed boolean NULL,
            ADD COLUMN IF NOT EXISTS guest_lateness_minutes integer NULL,
            ADD COLUMN IF NOT EXISTS post_arrival_wait_minutes integer NULL,
            ADD COLUMN IF NOT EXISTS schedule_lateness_minutes integer NULL,
            ADD COLUMN IF NOT EXISTS disposition text NULL
        """
    )
    op.execute(
        """
        ALTER TABLE visits
            DROP CONSTRAINT IF EXISTS chk_visits_disposition,
            ADD CONSTRAINT chk_visits_disposition CHECK (
                disposition IS NULL OR disposition IN (
                    'SEATED',
                    'NO_SHOW',
                    'GUEST_CANCELLED',
                    'ARRIVED_LEFT',
                    'UNABLE_TO_HONOUR'
                )
            )
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE visits DROP CONSTRAINT IF EXISTS chk_visits_disposition")
    op.execute(
        """
        ALTER TABLE visits
            DROP COLUMN IF EXISTS disposition,
            DROP COLUMN IF EXISTS schedule_lateness_minutes,
            DROP COLUMN IF EXISTS post_arrival_wait_minutes,
            DROP COLUMN IF EXISTS guest_lateness_minutes,
            DROP COLUMN IF EXISTS arrival_observed
        """
    )
    op.execute("ALTER TABLE visits DROP CONSTRAINT IF EXISTS chk_visits_status")
    op.execute(
        """
        UPDATE visits
        SET status = 'LEFT_UNSEATED'
        WHERE status IN ('ARRIVED_LEFT', 'UNABLE_TO_HONOUR')
        """
    )
    op.execute(
        """
        ALTER TABLE visits
            ADD CONSTRAINT visits_status_check CHECK (
                status IN ('SEATED', 'COMPLETED', 'LEFT_UNSEATED', 'NO_SHOW', 'ABANDONED')
            )
        """
    )
    op.execute(
        """
        UPDATE visits
        SET arrived_at = COALESCE(checked_in_at, seated_at, promised_at_utc, created_at)
        WHERE arrived_at IS NULL
        """
    )
    op.execute("ALTER TABLE visits ALTER COLUMN arrived_at SET NOT NULL")
