"""M5 (Revised): Swiggy Dineout, Zomato, and District external commitments and aggregator configs.

Revision ID: 005_m5_aggregators
Revises: 004_m4_whatsapp_and_channels
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "005_m5_aggregators"
down_revision: str | None = "004_m4_whatsapp_and_channels"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

M5_TABLES = ["external_commitments", "aggregator_configs"]


def upgrade() -> None:
    stmts = [
        """
        CREATE TABLE aggregator_configs (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            source text NOT NULL CHECK (source IN ('swiggy_dineout', 'zomato', 'district')),
            enabled boolean NOT NULL DEFAULT true,
            auto_confirm_when_available boolean NOT NULL DEFAULT true,
            webhook_secret_hash text NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id),
            UNIQUE (outlet_id, source)
        )
        """,
        """
        CREATE TABLE external_commitments (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            source text NOT NULL CHECK (source IN ('swiggy_dineout', 'zomato', 'district')),
            external_booking_id text NOT NULL,
            status text NOT NULL CHECK (status IN ('RECEIVED', 'MATCHED', 'NEEDS_REVIEW', 'RESOLVED', 'CANCELLED')),
            booking_id uuid NULL,
            guest_name text NOT NULL,
            party_size integer NOT NULL CHECK (party_size > 0),
            scheduled_at timestamptz NOT NULL,
            conflict_window_utc tstzrange NULL,
            is_discount_voucher_only boolean NOT NULL DEFAULT false,
            raw_payload jsonb NOT NULL DEFAULT '{}'::jsonb,
            conflict_reason text NULL,
            interval_paused_until timestamptz NULL,
            resolved_by text NULL,
            resolution_note text NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id),
            FOREIGN KEY (outlet_id, booking_id) REFERENCES bookings(outlet_id, id),
            UNIQUE (outlet_id, source, external_booking_id)
        )
        """,
        """
        CREATE INDEX idx_ext_commit_outlet_status
            ON external_commitments (outlet_id, status)
        """,
    ]
    for s in stmts:
        op.execute(s.strip())

    for table in M5_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY {table}_tenant_isolation ON {table}
            USING (
                current_setting('app.bypass_rls', true) = 'on'
                OR outlet_id = NULLIF(current_setting('app.current_outlet_id', true), '')::uuid
            )
            WITH CHECK (
                current_setting('app.bypass_rls', true) = 'on'
                OR outlet_id = NULLIF(current_setting('app.current_outlet_id', true), '')::uuid
            )
            """
        )

    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO tablepilot_runtime"
    )


def downgrade() -> None:
    for table in ["external_commitments", "aggregator_configs"]:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
