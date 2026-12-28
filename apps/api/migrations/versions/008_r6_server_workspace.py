"""R6 mobile server workspace, extended meal stages, service tasks, and live roster coordination.

Revision ID: 008_r6_server_workspace
Revises: 007_r5_floor_builder
Create Date: 2026-12-27
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "008_r6_server_workspace"
down_revision: str | None = "007_r5_floor_builder"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Expand table_sessions.meal_stage safely (preserving all legacy stage names)
    op.execute(
        """
        ALTER TABLE table_sessions
            ADD COLUMN IF NOT EXISTS stage_updated_at timestamptz NULL
        """
    )
    op.execute("UPDATE table_sessions SET stage_updated_at = seated_at WHERE stage_updated_at IS NULL")
    op.execute(
        """
        ALTER TABLE table_sessions
            DROP CONSTRAINT IF EXISTS table_sessions_meal_stage_check
        """
    )
    op.execute(
        """
        ALTER TABLE table_sessions
            ADD CONSTRAINT table_sessions_meal_stage_check
            CHECK (
                meal_stage IN (
                    'NEWLY_SEATED',
                    'MENU_PROVIDED',
                    'ORDERING',
                    'ORDER_TAKEN',
                    'STARTERS_SERVED',
                    'DINING',
                    'MAIN_SERVED',
                    'DESSERT',
                    'DESSERT_SERVED',
                    'BILL_REQUESTED',
                    'PAYMENT',
                    'PAYMENT_COMPLETED',
                    'FINISHING',
                    'CLEANING'
                )
            )
        """
    )

    # 2. Expand memberships.role to include 'cleaner' and 'captain'
    op.execute(
        """
        ALTER TABLE memberships
            DROP CONSTRAINT IF EXISTS memberships_role_check
        """
    )
    op.execute(
        """
        ALTER TABLE memberships
            ADD CONSTRAINT memberships_role_check
            CHECK (role IN ('guest', 'cleaner', 'server', 'captain', 'host', 'manager', 'owner'))
        """
    )

    # 3. Extend roster with live shift & reassignment tracking
    op.execute(
        """
        ALTER TABLE roster
            ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'ON_SHIFT',
            ADD COLUMN IF NOT EXISTS is_temporary_support boolean NOT NULL DEFAULT false,
            ADD COLUMN IF NOT EXISTS reassigned_from_section text NULL,
            ADD COLUMN IF NOT EXISTS shift_started_at timestamptz NULL,
            ADD COLUMN IF NOT EXISTS shift_ended_at timestamptz NULL,
            ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now(),
            ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'chk_roster_status'
            ) THEN
                ALTER TABLE roster
                    ADD CONSTRAINT chk_roster_status
                    CHECK (status IN ('ON_SHIFT', 'TEMPORARY_SUPPORT', 'UNAVAILABLE', 'OFF_SHIFT'));
            END IF;
        END
        $$
        """
    )

    # 4. Create service_tasks with composite tenant FKs, deduplication index, and forced RLS
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS service_tasks (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            section_code text NOT NULL,
            table_id uuid NULL,
            session_id uuid NULL,
            visit_id uuid NULL,
            task_type text NOT NULL CHECK (
                task_type IN (
                    'NEW_GUESTS_SEATED',
                    'WATER_REQUESTED',
                    'HIGH_CHAIR_REQUIRED',
                    'SERVICE_ASSISTANCE',
                    'BIRTHDAY_ARRANGEMENT',
                    'ACCESSIBILITY_ASSISTANCE',
                    'BILL_REQUESTED',
                    'TABLE_CLEANING',
                    'MANAGER_ASSISTANCE'
                )
            ),
            title text NOT NULL,
            notes text NULL,
            priority text NOT NULL DEFAULT 'NORMAL' CHECK (
                priority IN ('LOW', 'NORMAL', 'HIGH', 'URGENT')
            ),
            status text NOT NULL DEFAULT 'OPEN' CHECK (
                status IN ('OPEN', 'ACKNOWLEDGED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED', 'ESCALATED')
            ),
            assigned_to_user_id text NULL,
            assigned_to_name text NULL,
            created_by text NOT NULL,
            dedup_key text NULL,
            due_at_utc timestamptz NULL,
            completed_at_utc timestamptz NULL,
            completed_by text NULL,
            version integer NOT NULL DEFAULT 1,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id),
            FOREIGN KEY (outlet_id, table_id) REFERENCES physical_tables(outlet_id, id),
            FOREIGN KEY (outlet_id, visit_id) REFERENCES visits(outlet_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_service_tasks_active_dedup
            ON service_tasks (outlet_id, dedup_key)
            WHERE dedup_key IS NOT NULL
              AND status IN ('OPEN', 'ACKNOWLEDGED', 'IN_PROGRESS', 'ESCALATED')
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_service_tasks_outlet_status
            ON service_tasks (outlet_id, status, section_code)
        """
    )
    op.execute("ALTER TABLE service_tasks ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE service_tasks FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_policies WHERE tablename = 'service_tasks' AND policyname = 'service_tasks_tenant_isolation'
            ) THEN
                CREATE POLICY service_tasks_tenant_isolation ON service_tasks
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
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON service_tasks TO tablepilot_runtime")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS service_tasks CASCADE")
    op.execute("ALTER TABLE roster DROP CONSTRAINT IF EXISTS chk_roster_status")
    op.execute(
        """
        ALTER TABLE roster
            DROP COLUMN IF EXISTS version,
            DROP COLUMN IF EXISTS updated_at,
            DROP COLUMN IF EXISTS shift_ended_at,
            DROP COLUMN IF EXISTS shift_started_at,
            DROP COLUMN IF EXISTS reassigned_from_section,
            DROP COLUMN IF EXISTS is_temporary_support,
            DROP COLUMN IF EXISTS status
        """
    )
    op.execute("ALTER TABLE table_sessions DROP COLUMN IF EXISTS stage_updated_at")
