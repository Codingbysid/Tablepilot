"""M2 live dinner service: queue_entries, offers, visits, predictions, recommendations.

Revision ID: 002_m2_live_service
Revises: 001_m1_core
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "002_m2_live_service"
down_revision: str | None = "001_m1_core"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_OUTLET_TABLES = [
    "visits",
    "queue_entries",
    "offers",
    "predictions",
    "recommendations",
]


def upgrade() -> None:
    stmts = [
        """
        CREATE TABLE visits (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            visit_ref text NOT NULL,
            source text NOT NULL CHECK (source IN ('WEB', 'PHONE', 'WALK_IN', 'EXTERNAL')),
            booking_id uuid NULL,
            queue_entry_id uuid NULL,
            party_size integer NOT NULL CHECK (party_size > 0),
            service_date date NOT NULL,
            section_code text NOT NULL,
            promised_at_utc timestamptz NULL,
            arrived_at timestamptz NOT NULL,
            checked_in_at timestamptz NULL,
            seated_at timestamptz NULL,
            departed_at timestamptz NULL,
            completed_at timestamptz NULL,
            status text NOT NULL CHECK (status IN ('SEATED', 'COMPLETED', 'LEFT_UNSEATED', 'NO_SHOW', 'ABANDONED')),
            wait_minutes integer NULL,
            reservation_delay_minutes integer NULL,
            on_time_eligible boolean NOT NULL DEFAULT false,
            on_time_seated boolean NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id),
            FOREIGN KEY (outlet_id, booking_id) REFERENCES bookings(outlet_id, id),
            UNIQUE (outlet_id, visit_ref)
        )
        """,
        """
        ALTER TABLE table_sessions
            ADD CONSTRAINT fk_table_sessions_visit
            FOREIGN KEY (outlet_id, visit_id) REFERENCES visits(outlet_id, id)
        """,
        """
        CREATE TABLE queue_entries (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            reference_code text NOT NULL,
            guest_display_name text NOT NULL,
            contact_id uuid NULL,
            party_size integer NOT NULL CHECK (party_size > 0),
            service_date date NOT NULL,
            joined_at timestamptz NOT NULL,
            required_features jsonb NOT NULL DEFAULT '[]'::jsonb,
            optional_preferences jsonb NOT NULL DEFAULT '[]'::jsonb,
            service_notes text NULL,
            notes_deleted_at timestamptz NULL,
            notes_acknowledged_at timestamptz NULL,
            notes_acknowledged_by text NULL,
            state text NOT NULL CHECK (state IN ('WAITING', 'OFFERED', 'SEATED', 'COMPLETED', 'REVIEW', 'LEFT')),
            active_offer_id uuid NULL,
            wait_low_minutes integer NULL,
            wait_high_minutes integer NULL,
            estimate_status text NOT NULL DEFAULT 'ESTIMATED' CHECK (estimate_status IN ('ESTIMATED', 'HOST_CHECKING', 'READY_OFFERED', 'SEATED')),
            explanation_text text NULL,
            reason_codes jsonb NOT NULL DEFAULT '[]'::jsonb,
            estimate_as_of_utc timestamptz NOT NULL,
            skip_count integer NOT NULL DEFAULT 0,
            skip_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
            review_reason text NULL,
            seated_at timestamptz NULL,
            left_at timestamptz NULL,
            version integer NOT NULL DEFAULT 1,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id),
            FOREIGN KEY (outlet_id, contact_id) REFERENCES contacts(outlet_id, id),
            UNIQUE (outlet_id, reference_code)
        )
        """,
        """
        CREATE INDEX idx_queue_outlet_state_joined
            ON queue_entries (outlet_id, state, joined_at)
        """,
        """
        CREATE TABLE offers (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            queue_entry_id uuid NOT NULL,
            allocation_id uuid NOT NULL,
            table_ids jsonb NOT NULL,
            status text NOT NULL CHECK (status IN ('ACTIVE', 'ACKNOWLEDGED', 'SEATED', 'EXPIRED', 'CANCELLED')),
            issued_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            acknowledged_at timestamptz NULL,
            closed_at timestamptz NULL,
            issued_by text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id),
            FOREIGN KEY (outlet_id, queue_entry_id) REFERENCES queue_entries(outlet_id, id),
            CHECK (expires_at > issued_at)
        )
        """,
        """
        CREATE UNIQUE INDEX one_live_offer_per_queue_entry
            ON offers (outlet_id, queue_entry_id)
            WHERE status IN ('ACTIVE', 'ACKNOWLEDGED')
        """,
        """
        CREATE TABLE predictions (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            input_revision bigint NOT NULL,
            cutoff_utc timestamptz NOT NULL,
            horizon_minutes integer NOT NULL DEFAULT 90,
            model_version text NOT NULL DEFAULT 'baseline-v1',
            prediction_type text NOT NULL,
            payload jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id)
        )
        """,
        """
        CREATE TABLE recommendations (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            input_revision bigint NOT NULL,
            as_of_utc timestamptz NOT NULL,
            target_type text NOT NULL,
            target_id uuid NULL,
            action text NOT NULL,
            range_low_minutes integer NULL,
            range_high_minutes integer NULL,
            reason_codes jsonb NOT NULL DEFAULT '[]'::jsonb,
            explanation text NOT NULL,
            selected_action text NULL,
            override_reason text NULL,
            decided_by text NULL,
            decided_at timestamptz NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id)
        )
        """,
    ]
    for s in stmts:
        op.execute(s.strip())

    for table in NEW_OUTLET_TABLES:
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

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO tablepilot_runtime")


def downgrade() -> None:
    op.execute("ALTER TABLE table_sessions DROP CONSTRAINT IF EXISTS fk_table_sessions_visit")
    for table in ["recommendations", "predictions", "offers", "queue_entries", "visits"]:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
