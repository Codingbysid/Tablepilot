"""Default new outlets to SHADOW pilot mode (R9.1 M-01).

Revision ID: 014_r9_1_pilot_stabilisation
Revises: 013_r9_pilot_readiness
"""

from __future__ import annotations

from alembic import op

revision = "014_r9_1_pilot_stabilisation"
down_revision = "013_r9_pilot_readiness"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("outlets", "pilot_mode", server_default="SHADOW")


def downgrade() -> None:
    op.alter_column("outlets", "pilot_mode", server_default="ASSISTED")
