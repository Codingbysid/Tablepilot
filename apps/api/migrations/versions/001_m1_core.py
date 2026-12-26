"""M1 core relational schema, constraints, composite FKs, and tenant RLS.

Revision ID: 001_m1_core
Revises:
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "001_m1_core"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OUTLET_SCOPED_TABLES = [
    "outlet_state",
    "memberships",
    "policies",
    "services",
    "floor_versions",
    "sections",
    "physical_tables",
    "tables",
    "combinations",
    "combination_members",
    "contacts",
    "bookings",
    "claims",
    "table_sessions",
    "closures",
    "guest_grants",
    "commands",
    "events",
    "outbox",
]


def _exec_many(statements: list[str]) -> None:
    for stmt in statements:
        op.execute(stmt.strip())


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tablepilot_runtime') THEN
                CREATE ROLE tablepilot_runtime LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD 'tablepilot_runtime';
            END IF;
        END
        $$
        """
    )

    _exec_many(
        [
            """
            CREATE TABLE organizations (
                id uuid PRIMARY KEY,
                name text NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now()
            )
            """,
            """
            CREATE TABLE outlets (
                id uuid PRIMARY KEY,
                organization_id uuid NOT NULL REFERENCES organizations(id),
                slug text NOT NULL UNIQUE,
                code text NOT NULL UNIQUE,
                name text NOT NULL,
                timezone text NOT NULL DEFAULT 'Asia/Kolkata',
                currency text NOT NULL DEFAULT 'INR',
                support_contact text NOT NULL DEFAULT 'Front desk',
                active boolean NOT NULL DEFAULT true,
                created_at timestamptz NOT NULL DEFAULT now()
            )
            """,
            """
            CREATE TABLE outlet_state (
                outlet_id uuid PRIMARY KEY REFERENCES outlets(id),
                revision bigint NOT NULL DEFAULT 0,
                demo_clock_utc timestamptz NULL,
                sales_paused boolean NOT NULL DEFAULT false,
                updated_at timestamptz NOT NULL DEFAULT now()
            )
            """,
            """
            CREATE TABLE memberships (
                id uuid NOT NULL,
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                user_id text NOT NULL,
                display_name text NOT NULL,
                role text NOT NULL CHECK (role IN ('guest', 'server', 'host', 'manager', 'owner')),
                section_scope text NULL,
                active boolean NOT NULL DEFAULT true,
                created_at timestamptz NOT NULL DEFAULT now(),
                revoked_at timestamptz NULL,
                PRIMARY KEY (outlet_id, id)
            )
            """,
            """
            CREATE UNIQUE INDEX uq_active_membership_per_user_outlet
                ON memberships (outlet_id, user_id) WHERE active
            """,
            """
            CREATE TABLE policies (
                id uuid NOT NULL,
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                version integer NOT NULL,
                effective_from date NOT NULL,
                dining_minutes integer NOT NULL DEFAULT 75 CHECK (dining_minutes > 0),
                reset_minutes integer NOT NULL DEFAULT 10 CHECK (reset_minutes >= 0),
                hold_ttl_seconds integer NOT NULL DEFAULT 180 CHECK (hold_ttl_seconds > 0),
                offer_ttl_seconds integer NOT NULL DEFAULT 300 CHECK (offer_ttl_seconds > 0),
                slot_interval_minutes integer NOT NULL DEFAULT 15 CHECK (slot_interval_minutes > 0),
                early_checkin_minutes integer NOT NULL DEFAULT 15 CHECK (early_checkin_minutes >= 0),
                late_grace_minutes integer NOT NULL DEFAULT 10 CHECK (late_grace_minutes >= 0),
                booking_window_days integer NOT NULL DEFAULT 30 CHECK (booking_window_days > 0),
                max_online_party_size integer NOT NULL DEFAULT 8 CHECK (max_online_party_size > 0),
                verified_features jsonb NOT NULL DEFAULT '["step_free", "high_chair", "accessible_restroom"]'::jsonb,
                optional_preferences jsonb NOT NULL DEFAULT '["rooftop", "window", "indoor", "quiet"]'::jsonb,
                workload_points jsonb NOT NULL DEFAULT '{"arriving": 3, "newly_seated": 3, "ordering": 2, "dining": 1, "finishing": 1, "resetting": 1}'::jsonb,
                points_per_server integer NOT NULL DEFAULT 6 CHECK (points_per_server > 0),
                created_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (outlet_id, id),
                UNIQUE (outlet_id, version)
            )
            """,
            """
            CREATE TABLE services (
                id uuid NOT NULL,
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                service_date date NOT NULL,
                name text NOT NULL,
                open_time time NOT NULL,
                close_time time NOT NULL,
                is_closed boolean NOT NULL DEFAULT false,
                opens_at_utc timestamptz NOT NULL,
                closes_at_utc timestamptz NOT NULL,
                PRIMARY KEY (outlet_id, id),
                CHECK (closes_at_utc > opens_at_utc),
                UNIQUE (outlet_id, service_date, name)
            )
            """,
            """
            CREATE TABLE floor_versions (
                id uuid NOT NULL,
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                version_number integer NOT NULL,
                status text NOT NULL CHECK (status IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')),
                created_by text NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now(),
                published_at timestamptz NULL,
                PRIMARY KEY (outlet_id, id),
                UNIQUE (outlet_id, version_number)
            )
            """,
            """
            CREATE UNIQUE INDEX uq_one_published_floor_per_outlet
                ON floor_versions (outlet_id) WHERE status = 'PUBLISHED'
            """,
            """
            CREATE TABLE sections (
                id uuid NOT NULL,
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                floor_version_id uuid NOT NULL,
                code text NOT NULL,
                name text NOT NULL,
                min_coverage integer NOT NULL DEFAULT 1 CHECK (min_coverage >= 0),
                sort_order integer NOT NULL DEFAULT 0,
                PRIMARY KEY (outlet_id, id),
                FOREIGN KEY (outlet_id, floor_version_id) REFERENCES floor_versions(outlet_id, id),
                UNIQUE (outlet_id, floor_version_id, code)
            )
            """,
            """
            CREATE TABLE physical_tables (
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                id uuid NOT NULL,
                label text NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (outlet_id, id)
            )
            """,
            """
            CREATE TABLE tables (
                id uuid NOT NULL,
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                floor_version_id uuid NOT NULL,
                physical_table_id uuid NOT NULL,
                section_id uuid NOT NULL,
                label text NOT NULL,
                seats integer NOT NULL CHECK (seats > 0),
                x integer NOT NULL DEFAULT 0,
                y integer NOT NULL DEFAULT 0,
                width integer NOT NULL DEFAULT 100,
                height integer NOT NULL DEFAULT 80,
                verified_features jsonb NOT NULL DEFAULT '[]'::jsonb,
                optional_attributes jsonb NOT NULL DEFAULT '[]'::jsonb,
                active boolean NOT NULL DEFAULT true,
                PRIMARY KEY (outlet_id, id),
                FOREIGN KEY (outlet_id, floor_version_id) REFERENCES floor_versions(outlet_id, id),
                FOREIGN KEY (outlet_id, physical_table_id) REFERENCES physical_tables(outlet_id, id),
                FOREIGN KEY (outlet_id, section_id) REFERENCES sections(outlet_id, id),
                UNIQUE (outlet_id, floor_version_id, label),
                UNIQUE (outlet_id, floor_version_id, physical_table_id)
            )
            """,
            """
            CREATE TABLE combinations (
                id uuid NOT NULL,
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                floor_version_id uuid NOT NULL,
                label text NOT NULL,
                effective_seats integer NOT NULL CHECK (effective_seats > 0),
                verified_features jsonb NOT NULL DEFAULT '[]'::jsonb,
                optional_attributes jsonb NOT NULL DEFAULT '[]'::jsonb,
                approved boolean NOT NULL DEFAULT true,
                PRIMARY KEY (outlet_id, id),
                FOREIGN KEY (outlet_id, floor_version_id) REFERENCES floor_versions(outlet_id, id),
                UNIQUE (outlet_id, floor_version_id, label)
            )
            """,
            """
            CREATE TABLE combination_members (
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                combination_id uuid NOT NULL,
                physical_table_id uuid NOT NULL,
                PRIMARY KEY (outlet_id, combination_id, physical_table_id),
                FOREIGN KEY (outlet_id, combination_id) REFERENCES combinations(outlet_id, id) ON DELETE CASCADE,
                FOREIGN KEY (outlet_id, physical_table_id) REFERENCES physical_tables(outlet_id, id)
            )
            """,
            """
            CREATE TABLE contacts (
                id uuid NOT NULL,
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                display_name text NOT NULL,
                contact_method text NOT NULL,
                contact_value text NOT NULL,
                purged_at timestamptz NULL,
                retain_reason text NULL,
                created_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (outlet_id, id)
            )
            """,
            """
            CREATE TABLE bookings (
                id uuid NOT NULL,
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                reference_code text NOT NULL,
                source text NOT NULL CHECK (source IN ('WEB', 'PHONE', 'WALK_IN', 'EXTERNAL')),
                external_provider text NULL,
                external_ref text NULL,
                party_size integer NOT NULL CHECK (party_size > 0),
                service_date date NOT NULL,
                scheduled_start_utc timestamptz NOT NULL,
                scheduled_end_utc timestamptz NOT NULL,
                status text NOT NULL CHECK (
                    status IN ('HELD', 'CONFIRMED', 'CHECKED_IN', 'SEATED', 'COMPLETED', 'CANCELLED', 'EXPIRED', 'NO_SHOW', 'LEFT_UNSEATED', 'NEEDS_REVIEW')
                ),
                hold_expires_at timestamptz NULL,
                active_allocation_id uuid NULL,
                required_features jsonb NOT NULL DEFAULT '[]'::jsonb,
                optional_preferences jsonb NOT NULL DEFAULT '[]'::jsonb,
                relaxed_preferences jsonb NOT NULL DEFAULT '[]'::jsonb,
                service_notes text NULL,
                notes_deleted_at timestamptz NULL,
                notes_acknowledged_at timestamptz NULL,
                notes_acknowledged_by text NULL,
                needs_staff_review boolean NOT NULL DEFAULT false,
                review_reason text NULL,
                policy_snapshot jsonb NOT NULL,
                contact_id uuid NULL,
                guest_display_name text NOT NULL,
                checked_in_at timestamptz NULL,
                seated_at timestamptz NULL,
                completed_at timestamptz NULL,
                cancelled_at timestamptz NULL,
                cancellation_reason text NULL,
                version integer NOT NULL DEFAULT 1,
                created_at timestamptz NOT NULL DEFAULT now(),
                updated_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (outlet_id, id),
                FOREIGN KEY (outlet_id, contact_id) REFERENCES contacts(outlet_id, id),
                UNIQUE (outlet_id, reference_code),
                CHECK (scheduled_end_utc > scheduled_start_utc)
            )
            """,
            """
            CREATE UNIQUE INDEX uq_booking_external_ref
                ON bookings (outlet_id, external_provider, external_ref)
                WHERE external_ref IS NOT NULL
            """,
            """
            CREATE INDEX idx_bookings_outlet_service_status
                ON bookings (outlet_id, service_date, status)
            """,
            """
            CREATE TABLE closures (
                id uuid NOT NULL,
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                table_id uuid NOT NULL,
                allocation_id uuid NULL,
                window_utc tstzrange NOT NULL,
                closure_type text NOT NULL CHECK (closure_type IN ('PLANNED', 'EMERGENCY')),
                reason text NOT NULL,
                created_by text NOT NULL,
                active boolean NOT NULL DEFAULT true,
                created_at timestamptz NOT NULL DEFAULT now(),
                resolved_at timestamptz NULL,
                PRIMARY KEY (outlet_id, id),
                FOREIGN KEY (outlet_id, table_id) REFERENCES physical_tables(outlet_id, id),
                CHECK (NOT isempty(window_utc) AND lower_inc(window_utc) AND NOT upper_inc(window_utc) AND NOT lower_inf(window_utc) AND NOT upper_inf(window_utc))
            )
            """,
            """
            CREATE TABLE claims (
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                allocation_id uuid NOT NULL,
                table_id uuid NOT NULL,
                owner_type text NOT NULL CHECK (owner_type IN ('HOLD', 'BOOKING', 'OFFER', 'VISIT', 'CLOSURE')),
                owner_id uuid NOT NULL,
                window_utc tstzrange NOT NULL,
                active boolean NOT NULL DEFAULT true,
                released_at timestamptz NULL,
                created_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (outlet_id, allocation_id, table_id),
                FOREIGN KEY (outlet_id, table_id) REFERENCES physical_tables(outlet_id, id),
                CHECK (NOT isempty(window_utc) AND lower_inc(window_utc)
                       AND NOT upper_inc(window_utc)
                       AND NOT lower_inf(window_utc) AND NOT upper_inf(window_utc)),
                EXCLUDE USING gist (
                    outlet_id WITH =, table_id WITH =, window_utc WITH &&
                ) WHERE (active)
            )
            """,
            """
            CREATE INDEX idx_claims_active_owner ON claims (outlet_id, owner_type, owner_id) WHERE active
            """,
            """
            CREATE TABLE table_sessions (
                id uuid NOT NULL,
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                table_id uuid NOT NULL,
                visit_id uuid NULL,
                booking_id uuid NULL,
                party_size integer NOT NULL CHECK (party_size > 0),
                section_code text NOT NULL,
                meal_stage text NOT NULL CHECK (
                    meal_stage IN ('NEWLY_SEATED', 'ORDERING', 'DINING', 'DESSERT', 'PAYMENT', 'FINISHING', 'CLEANING')
                ),
                seated_at timestamptz NOT NULL,
                expected_ready_low_utc timestamptz NULL,
                expected_ready_utc timestamptz NULL,
                expected_ready_high_utc timestamptz NULL,
                departed_at timestamptz NULL,
                reset_at timestamptz NULL,
                service_notes text NULL,
                notes_deleted_at timestamptz NULL,
                notes_acknowledged_at timestamptz NULL,
                notes_acknowledged_by text NULL,
                overrun_flagged boolean NOT NULL DEFAULT false,
                version integer NOT NULL DEFAULT 1,
                created_at timestamptz NOT NULL DEFAULT now(),
                updated_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (outlet_id, id),
                FOREIGN KEY (outlet_id, table_id) REFERENCES physical_tables(outlet_id, id),
                FOREIGN KEY (outlet_id, booking_id) REFERENCES bookings(outlet_id, id)
            )
            """,
            """
            CREATE UNIQUE INDEX one_live_session_per_table
                ON table_sessions (outlet_id, table_id)
                WHERE reset_at IS NULL
            """,
            """
            CREATE TABLE guest_grants (
                id uuid NOT NULL,
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                resource_type text NOT NULL CHECK (resource_type IN ('BOOKING', 'QUEUE_ENTRY')),
                resource_id uuid NOT NULL,
                token_digest text NOT NULL UNIQUE,
                expires_at timestamptz NOT NULL,
                revoked_at timestamptz NULL,
                created_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (outlet_id, id)
            )
            """,
            """
            CREATE TABLE commands (
                id uuid NOT NULL,
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                actor_scope text NOT NULL,
                operation text NOT NULL,
                idempotency_key text NOT NULL,
                payload_fingerprint text NOT NULL,
                status_code integer NOT NULL,
                response_body jsonb NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (outlet_id, id),
                UNIQUE (outlet_id, actor_scope, operation, idempotency_key)
            )
            """,
            """
            CREATE TABLE events (
                id uuid NOT NULL,
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                revision bigint NOT NULL,
                actor_id text NOT NULL,
                actor_role text NOT NULL,
                source text NOT NULL,
                action text NOT NULL,
                entity_type text NOT NULL,
                entity_id uuid NULL,
                reason text NULL,
                metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
                occurred_at timestamptz NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (outlet_id, id)
            )
            """,
            """
            CREATE INDEX idx_events_outlet_rev ON events (outlet_id, revision DESC)
            """,
            """
            CREATE TABLE outbox (
                id uuid NOT NULL,
                outlet_id uuid NOT NULL REFERENCES outlets(id),
                delivery_key text NOT NULL,
                channel text NOT NULL,
                event_type text NOT NULL,
                entity_type text NOT NULL,
                entity_id uuid NULL,
                payload jsonb NOT NULL DEFAULT '{}'::jsonb,
                status text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'DELIVERED', 'NEEDS_REVIEW', 'CANCELLED')),
                attempts integer NOT NULL DEFAULT 0,
                last_error text NULL,
                next_run_at timestamptz NOT NULL DEFAULT now(),
                delivered_at timestamptz NULL,
                created_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (outlet_id, id),
                UNIQUE (outlet_id, delivery_key)
            )
            """,
        ]
    )

    for table in OUTLET_SCOPED_TABLES:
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

    op.execute("GRANT USAGE ON SCHEMA public TO tablepilot_runtime")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO tablepilot_runtime")


def downgrade() -> None:
    tables = [
        "outbox",
        "events",
        "commands",
        "guest_grants",
        "table_sessions",
        "claims",
        "closures",
        "bookings",
        "contacts",
        "combination_members",
        "combinations",
        "tables",
        "physical_tables",
        "sections",
        "floor_versions",
        "services",
        "policies",
        "memberships",
        "outlet_state",
        "outlets",
        "organizations",
    ]
    for table in tables:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE;")
