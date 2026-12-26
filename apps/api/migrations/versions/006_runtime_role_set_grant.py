"""Grant SET privilege on tablepilot_runtime for non-superuser owners.

Revision ID: 006_runtime_role_set_grant
Revises: 005_m5_aggregators
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "006_runtime_role_set_grant"
down_revision: str | None = "005_m5_aggregators"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Supabase/Cloud SQL owners are not full superusers. Membership alone is
    # not enough for SET ROLE unless the grant includes the SET option.
    op.execute("GRANT tablepilot_runtime TO CURRENT_USER WITH SET TRUE")


def downgrade() -> None:
    op.execute("GRANT tablepilot_runtime TO CURRENT_USER WITH SET FALSE")
