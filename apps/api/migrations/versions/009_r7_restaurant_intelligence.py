"""R7 restaurant intelligence: quoted waits, staff auth, invitations, onboarding.

Revision ID: 009_r7_restaurant_intelligence
Revises: 008_r6_server_workspace
Create Date: 2026-12-27
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "009_r7_restaurant_intelligence"
down_revision: str | None = "008_r6_server_workspace"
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
        ALTER TABLE queue_entries
            ADD COLUMN IF NOT EXISTS quoted_wait_low_minutes integer NULL,
            ADD COLUMN IF NOT EXISTS quoted_wait_high_minutes integer NULL,
            ADD COLUMN IF NOT EXISTS quoted_at timestamptz NULL
        """
    )
    op.execute(
        """
        UPDATE queue_entries
        SET quoted_wait_low_minutes = COALESCE(quoted_wait_low_minutes, wait_low_minutes),
            quoted_wait_high_minutes = COALESCE(quoted_wait_high_minutes, wait_high_minutes),
            quoted_at = COALESCE(quoted_at, joined_at)
        WHERE quoted_at IS NULL
        """
    )
    op.execute(
        """
        ALTER TABLE memberships
            ADD COLUMN IF NOT EXISTS session_version integer NOT NULL DEFAULT 1
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staff_credentials (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            user_id text NOT NULL,
            password_hash text NOT NULL,
            password_updated_at timestamptz NOT NULL DEFAULT now(),
            failed_attempts integer NOT NULL DEFAULT 0,
            locked_until timestamptz NULL,
            PRIMARY KEY (outlet_id, id),
            UNIQUE (outlet_id, user_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staff_invitations (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            email text NOT NULL,
            display_name text NOT NULL,
            role text NOT NULL,
            section_scope text NULL,
            token_digest text NOT NULL,
            invited_by text NOT NULL,
            status text NOT NULL DEFAULT 'PENDING'
                CHECK (status IN ('PENDING', 'ACCEPTED', 'REVOKED', 'EXPIRED')),
            expires_at timestamptz NOT NULL,
            accepted_at timestamptz NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staff_audit_events (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            actor_user_id text NOT NULL,
            action text NOT NULL,
            target_user_id text NULL,
            details jsonb NOT NULL DEFAULT '{}'::jsonb,
            occurred_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS onboarding_progress (
            outlet_id uuid PRIMARY KEY REFERENCES outlets(id),
            organization_id uuid NOT NULL REFERENCES organizations(id),
            current_step integer NOT NULL DEFAULT 1,
            status text NOT NULL DEFAULT 'IN_PROGRESS'
                CHECK (status IN ('IN_PROGRESS', 'READY', 'ACTIVE')),
            payload jsonb NOT NULL DEFAULT '{}'::jsonb,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS queue_priority_overrides (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            actor_user_id text NOT NULL,
            queue_entry_id uuid NOT NULL,
            table_id uuid NULL,
            reason text NOT NULL,
            previous_recommendation jsonb NOT NULL DEFAULT '{}'::jsonb,
            new_recommendation jsonb NOT NULL DEFAULT '{}'::jsonb,
            affected_party_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
            occurred_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_staff_invitations_outlet_status ON staff_invitations (outlet_id, status)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_staff_audit_outlet_time ON staff_audit_events (outlet_id, occurred_at DESC)"
    )
    for table in (
        "staff_credentials",
        "staff_invitations",
        "staff_audit_events",
        "queue_priority_overrides",
    ):
        _tenant_rls(table)
    op.execute("ALTER TABLE onboarding_progress ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE onboarding_progress FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_policies
                WHERE tablename = 'onboarding_progress'
                  AND policyname = 'onboarding_progress_tenant_isolation'
            ) THEN
                CREATE POLICY onboarding_progress_tenant_isolation ON onboarding_progress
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
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON onboarding_progress TO tablepilot_runtime")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS queue_priority_overrides CASCADE")
    op.execute("DROP TABLE IF EXISTS onboarding_progress CASCADE")
    op.execute("DROP TABLE IF EXISTS staff_audit_events CASCADE")
    op.execute("DROP TABLE IF EXISTS staff_invitations CASCADE")
    op.execute("DROP TABLE IF EXISTS staff_credentials CASCADE")
    op.execute("ALTER TABLE memberships DROP COLUMN IF EXISTS session_version")
    op.execute(
        """
        ALTER TABLE queue_entries
            DROP COLUMN IF EXISTS quoted_wait_low_minutes,
            DROP COLUMN IF EXISTS quoted_wait_high_minutes,
            DROP COLUMN IF EXISTS quoted_at
        """
    )
