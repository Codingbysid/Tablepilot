"""M4 WhatsApp Cloud API, consents, usage caps, threads, provider webhooks, and I03 model evaluations.

Revision ID: 004_m4_whatsapp_and_channels
Revises: 003_m3_operations
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "004_m4_whatsapp_and_channels"
down_revision: str | None = "003_m3_operations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

M4_TABLES = [
    "channel_consents",
    "channel_usage_caps",
    "whatsapp_threads",
    "whatsapp_messages",
    "provider_webhooks",
    "model_evaluations",
]


def upgrade() -> None:
    stmts = [
        "ALTER TABLE bookings DROP CONSTRAINT IF EXISTS bookings_source_check",
        """
        ALTER TABLE bookings ADD CONSTRAINT bookings_source_check
            CHECK (source IN ('WEB', 'PHONE', 'WALK_IN', 'EXTERNAL', 'WHATSAPP', 'SWIGGY_DINEOUT', 'ZOMATO', 'DISTRICT'))
        """,
        "ALTER TABLE visits DROP CONSTRAINT IF EXISTS visits_source_check",
        """
        ALTER TABLE visits ADD CONSTRAINT visits_source_check
            CHECK (source IN ('WEB', 'PHONE', 'WALK_IN', 'EXTERNAL', 'WHATSAPP', 'SWIGGY_DINEOUT', 'ZOMATO', 'DISTRICT'))
        """,
        """
        CREATE TABLE channel_consents (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            phone_hash text NOT NULL,
            channel text NOT NULL,
            opted_in boolean NOT NULL DEFAULT true,
            opted_out_at timestamptz NULL,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id),
            UNIQUE (outlet_id, phone_hash, channel)
        )
        """,
        """
        CREATE TABLE channel_usage_caps (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            channel text NOT NULL,
            period_month text NOT NULL,
            limit_count integer NOT NULL CHECK (limit_count >= 0),
            used_count integer NOT NULL DEFAULT 0 CHECK (used_count >= 0),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id),
            UNIQUE (outlet_id, channel, period_month)
        )
        """,
        """
        CREATE TABLE whatsapp_threads (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            thread_id text NOT NULL,
            guest_phone_ref text NOT NULL,
            state_json jsonb NOT NULL DEFAULT '{}'::jsonb,
            pending_hold_id uuid NULL,
            escalated boolean NOT NULL DEFAULT false,
            escalation_reason text NULL,
            captured_context jsonb NULL,
            last_message_at timestamptz NOT NULL DEFAULT now(),
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id),
            UNIQUE (outlet_id, thread_id)
        )
        """,
        """
        CREATE TABLE whatsapp_messages (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            thread_id text NOT NULL,
            direction text NOT NULL CHECK (direction IN ('INBOUND', 'OUTBOUND')),
            provider_message_id text NULL,
            body text NOT NULL,
            delivery_status text NOT NULL DEFAULT 'DELIVERED',
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id)
        )
        """,
        """
        CREATE INDEX idx_wa_messages_outlet_thread
            ON whatsapp_messages (outlet_id, thread_id, created_at)
        """,
        """
        CREATE TABLE provider_webhooks (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            provider text NOT NULL,
            provider_event_id text NOT NULL,
            payload_hash text NOT NULL,
            received_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id),
            UNIQUE (outlet_id, provider, provider_event_id)
        )
        """,
        """
        CREATE TABLE model_evaluations (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            model_version text NOT NULL,
            baseline_version text NOT NULL,
            sample_size integer NOT NULL CHECK (sample_size >= 0),
            mae_minutes double precision NOT NULL,
            baseline_mae_minutes double precision NOT NULL,
            interval_coverage_pct double precision NOT NULL,
            worst_section text NULL,
            stale_inputs boolean NOT NULL DEFAULT false,
            promoted boolean NOT NULL DEFAULT false,
            decision_reason text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id)
        )
        """,
    ]
    for s in stmts:
        op.execute(s.strip())

    for table in M4_TABLES:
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
    for table in [
        "model_evaluations",
        "provider_webhooks",
        "whatsapp_messages",
        "whatsapp_threads",
        "channel_usage_caps",
        "channel_consents",
    ]:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    op.execute("ALTER TABLE bookings DROP CONSTRAINT IF EXISTS bookings_source_check")
    op.execute(
        "ALTER TABLE bookings ADD CONSTRAINT bookings_source_check CHECK (source IN ('WEB', 'PHONE', 'WALK_IN', 'EXTERNAL'))"
    )
    op.execute("ALTER TABLE visits DROP CONSTRAINT IF EXISTS visits_source_check")
    op.execute(
        "ALTER TABLE visits ADD CONSTRAINT visits_source_check CHECK (source IN ('WEB', 'PHONE', 'WALK_IN', 'EXTERNAL'))"
    )
