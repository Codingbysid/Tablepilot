"""R7 integrity constraints: composite FKs, staff_invitations role check and token uniqueness.

Revision ID: 010_r7_integrity_constraints
Revises: 009_r7_restaurant_intelligence
Create Date: 2026-12-27
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "010_r7_integrity_constraints"
down_revision: str | None = "009_r7_restaurant_intelligence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE queue_priority_overrides
            ADD CONSTRAINT fk_qpo_outlet_queue_entry
                FOREIGN KEY (outlet_id, queue_entry_id) REFERENCES queue_entries(outlet_id, id),
            ADD CONSTRAINT fk_qpo_outlet_table
                FOREIGN KEY (outlet_id, table_id) REFERENCES physical_tables(outlet_id, id)
        """
    )
    op.execute(
        """
        ALTER TABLE staff_invitations
            ADD CONSTRAINT chk_staff_invitations_role
                CHECK (role IN ('guest', 'cleaner', 'server', 'captain', 'host', 'manager', 'owner')),
            ADD CONSTRAINT uq_staff_invitations_token_digest
                UNIQUE (token_digest)
        """
    )
    op.execute(
        """
        ALTER TABLE service_tasks
            ADD CONSTRAINT fk_service_tasks_outlet_session
                FOREIGN KEY (outlet_id, session_id) REFERENCES table_sessions(outlet_id, id)
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE service_tasks
            DROP CONSTRAINT IF EXISTS fk_service_tasks_outlet_session
        """
    )
    op.execute(
        """
        ALTER TABLE staff_invitations
            DROP CONSTRAINT IF EXISTS uq_staff_invitations_token_digest,
            DROP CONSTRAINT IF EXISTS chk_staff_invitations_role
        """
    )
    op.execute(
        """
        ALTER TABLE queue_priority_overrides
            DROP CONSTRAINT IF EXISTS fk_qpo_outlet_table,
            DROP CONSTRAINT IF EXISTS fk_qpo_outlet_queue_entry
        """
    )
