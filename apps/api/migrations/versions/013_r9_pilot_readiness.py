"""R9 pilot readiness: outlet pilot_mode/is_synthetic, reservation CSV imports, pilot periods, shadow observations.

Revision ID: 013_r9_pilot_readiness
Revises: 012_r8_command_centre
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "013_r9_pilot_readiness"
down_revision: str | None = "012_r8_command_centre"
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
        ALTER TABLE outlets
            ADD COLUMN IF NOT EXISTS pilot_mode text NOT NULL DEFAULT 'ASSISTED',
            ADD COLUMN IF NOT EXISTS is_synthetic boolean NOT NULL DEFAULT false
        """
    )
    op.execute(
        """
        ALTER TABLE outlets
            DROP CONSTRAINT IF EXISTS chk_outlets_pilot_mode,
            ADD CONSTRAINT chk_outlets_pilot_mode
                CHECK (pilot_mode IN ('DEMO', 'SHADOW', 'ASSISTED', 'LIVE'))
        """
    )
    op.execute(
        """
        UPDATE outlets
        SET is_synthetic = true, pilot_mode = 'DEMO'
        WHERE code IN ('BLR-01', 'BLR-02', 'BLR-03')
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS reservation_imports (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            idempotency_key text NOT NULL,
            source_filename text NULL,
            column_mapping jsonb NOT NULL DEFAULT '{}'::jsonb,
            status text NOT NULL
                CHECK (status IN ('PREVIEW', 'COMMITTED', 'PARTIAL', 'FAILED')),
            total_rows integer NOT NULL DEFAULT 0,
            confirmed_count integer NOT NULL DEFAULT 0,
            needs_review_count integer NOT NULL DEFAULT 0,
            duplicate_count integer NOT NULL DEFAULT 0,
            invalid_count integer NOT NULL DEFAULT 0,
            summary_json jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_by text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            committed_at timestamptz NULL,
            PRIMARY KEY (outlet_id, id),
            UNIQUE (outlet_id, idempotency_key)
        )
        """
    )
    _tenant_rls("reservation_imports")

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS reservation_import_rows (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL,
            import_id uuid NOT NULL,
            row_number integer NOT NULL,
            external_ref text NULL,
            source text NULL,
            guest_display_name text NULL,
            party_size integer NULL,
            scheduled_start_utc timestamptz NULL,
            outcome text NOT NULL
                CHECK (outcome IN (
                    'CONFIRMED',
                    'NEEDS_REVIEW',
                    'DUPLICATE',
                    'INVALID',
                    'PREVIEW_VALID',
                    'PREVIEW_CONFLICT'
                )),
            booking_id uuid NULL,
            reason text NULL,
            raw_row jsonb NOT NULL,
            PRIMARY KEY (outlet_id, id),
            CONSTRAINT fk_import_rows_import
                FOREIGN KEY (outlet_id, import_id)
                REFERENCES reservation_imports(outlet_id, id),
            CONSTRAINT fk_import_rows_booking
                FOREIGN KEY (outlet_id, booking_id)
                REFERENCES bookings(outlet_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_import_rows_import_id
            ON reservation_import_rows (outlet_id, import_id, row_number)
        """
    )
    _tenant_rls("reservation_import_rows")

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS pilot_periods (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            phase text NOT NULL
                CHECK (phase IN ('BASELINE', 'SHADOW', 'ASSISTED', 'LIVE')),
            start_date date NOT NULL,
            end_date date NOT NULL,
            notes text NULL,
            created_by text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id),
            CHECK (end_date >= start_date)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_pilot_periods_outlet_phase
            ON pilot_periods (outlet_id, phase, start_date DESC)
        """
    )
    _tenant_rls("pilot_periods")

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS shadow_observations (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            observed_at timestamptz NOT NULL DEFAULT now(),
            actor_id text NOT NULL,
            decision_type text NOT NULL,
            recommended_json jsonb NOT NULL,
            actual_json jsonb NOT NULL,
            notes text NULL,
            PRIMARY KEY (outlet_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_shadow_observations_outlet_time
            ON shadow_observations (outlet_id, observed_at DESC)
        """
    )
    _tenant_rls("shadow_observations")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS shadow_observations")
    op.execute("DROP TABLE IF EXISTS pilot_periods")
    op.execute("DROP TABLE IF EXISTS reservation_import_rows")
    op.execute("DROP TABLE IF EXISTS reservation_imports")
    op.execute("ALTER TABLE outlets DROP CONSTRAINT IF EXISTS chk_outlets_pilot_mode")
    op.execute("ALTER TABLE outlets DROP COLUMN IF EXISTS is_synthetic")
    op.execute("ALTER TABLE outlets DROP COLUMN IF EXISTS pilot_mode")
