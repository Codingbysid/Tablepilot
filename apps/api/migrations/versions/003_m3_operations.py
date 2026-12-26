"""M3 operations, forecasting, staffing, bills, and imports.

Revision ID: 003_m3_operations
Revises: 002_m2_live_service
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "003_m3_operations"
down_revision: str | None = "002_m2_live_service"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

M3_TABLES = ["roster", "workload_snapshots", "imports", "checks"]


def upgrade() -> None:
    stmts = [
        """
        CREATE TABLE roster (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            service_date date NOT NULL,
            shift_name text NOT NULL DEFAULT 'Dinner',
            staff_user_id text NOT NULL,
            staff_name text NOT NULL,
            section_code text NOT NULL,
            role text NOT NULL DEFAULT 'server',
            eligible_donor boolean NOT NULL DEFAULT false,
            active boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id),
            UNIQUE (outlet_id, service_date, shift_name, staff_user_id)
        )
        """,
        """
        CREATE TABLE workload_snapshots (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            service_date date NOT NULL,
            shift_name text NOT NULL DEFAULT 'Dinner',
            as_of_utc timestamptz NOT NULL,
            points_per_server integer NOT NULL DEFAULT 6,
            section_loads jsonb NOT NULL,
            recommendations jsonb NOT NULL,
            uncovered_positions jsonb NOT NULL,
            decision text NULL CHECK (decision IN ('ACCEPTED', 'DISMISSED')),
            decision_reason text NULL,
            decided_by text NULL,
            decided_at timestamptz NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id)
        )
        """,
        """
        CREATE TABLE imports (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            source text NOT NULL,
            mode text NOT NULL CHECK (mode IN ('MANUAL', 'CSV')),
            row_count integer NOT NULL DEFAULT 0,
            applied_count integer NOT NULL DEFAULT 0,
            noop_count integer NOT NULL DEFAULT 0,
            rejected_count integer NOT NULL DEFAULT 0,
            status text NOT NULL CHECK (status IN ('PREVIEW', 'COMMITTED', 'REJECTED')),
            summary jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_by text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id)
        )
        """,
        """
        CREATE TABLE checks (
            id uuid NOT NULL,
            outlet_id uuid NOT NULL REFERENCES outlets(id),
            visit_id uuid NOT NULL,
            source text NOT NULL,
            bill_id text NOT NULL,
            revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
            net_paise bigint NOT NULL CHECK (net_paise >= 0),
            refund_paise bigint NOT NULL DEFAULT 0 CHECK (refund_paise >= 0 AND refund_paise <= net_paise),
            currency text NOT NULL DEFAULT 'INR',
            finalized boolean NOT NULL DEFAULT false,
            service_date date NOT NULL,
            import_id uuid NULL,
            updated_at timestamptz NOT NULL DEFAULT now(),
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (outlet_id, id),
            FOREIGN KEY (outlet_id, visit_id) REFERENCES visits(outlet_id, id),
            FOREIGN KEY (outlet_id, import_id) REFERENCES imports(outlet_id, id),
            UNIQUE (outlet_id, source, bill_id)
        )
        """,
    ]
    for s in stmts:
        op.execute(s.strip())

    for table in M3_TABLES:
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
    for table in ["checks", "imports", "workload_snapshots", "roster"]:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
