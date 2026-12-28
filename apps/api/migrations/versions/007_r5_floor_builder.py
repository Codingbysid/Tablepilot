"""R5 interactive floor-plan builder metadata, geometry, and draft versioning.

Revision ID: 007_r5_floor_builder
Revises: 006_runtime_role_set_grant
Create Date: 2026-12-27
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "007_r5_floor_builder"
down_revision: str | None = "006_runtime_role_set_grant"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE floor_versions
            ADD COLUMN IF NOT EXISTS layout_metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
            ADD COLUMN IF NOT EXISTS draft_revision integer NOT NULL DEFAULT 1,
            ADD COLUMN IF NOT EXISTS notes text NULL
        """
    )
    op.execute(
        """
        ALTER TABLE sections
            ADD COLUMN IF NOT EXISTS floor_name text NOT NULL DEFAULT 'Ground Floor',
            ADD COLUMN IF NOT EXISTS color text NOT NULL DEFAULT '#0F766E',
            ADD COLUMN IF NOT EXISTS unavailable boolean NOT NULL DEFAULT false
        """
    )
    op.execute(
        """
        ALTER TABLE tables
            ADD COLUMN IF NOT EXISTS shape text NOT NULL DEFAULT 'rect',
            ADD COLUMN IF NOT EXISTS rotation integer NOT NULL DEFAULT 0,
            ADD COLUMN IF NOT EXISTS min_party_size integer NOT NULL DEFAULT 1,
            ADD COLUMN IF NOT EXISTS floor_name text NOT NULL DEFAULT 'Ground Floor',
            ADD COLUMN IF NOT EXISTS locked boolean NOT NULL DEFAULT false,
            ADD COLUMN IF NOT EXISTS notes text NULL
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'chk_tables_min_party_size'
            ) THEN
                ALTER TABLE tables
                    ADD CONSTRAINT chk_tables_min_party_size
                    CHECK (min_party_size >= 1 AND min_party_size <= seats);
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'chk_tables_rotation'
            ) THEN
                ALTER TABLE tables
                    ADD CONSTRAINT chk_tables_rotation
                    CHECK (rotation >= 0 AND rotation < 360);
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE tables DROP CONSTRAINT IF EXISTS chk_tables_rotation")
    op.execute("ALTER TABLE tables DROP CONSTRAINT IF EXISTS chk_tables_min_party_size")
    op.execute(
        """
        ALTER TABLE tables
            DROP COLUMN IF EXISTS notes,
            DROP COLUMN IF EXISTS locked,
            DROP COLUMN IF EXISTS floor_name,
            DROP COLUMN IF EXISTS min_party_size,
            DROP COLUMN IF EXISTS rotation,
            DROP COLUMN IF EXISTS shape
        """
    )
    op.execute(
        """
        ALTER TABLE sections
            DROP COLUMN IF EXISTS unavailable,
            DROP COLUMN IF EXISTS color,
            DROP COLUMN IF EXISTS floor_name
        """
    )
    op.execute(
        """
        ALTER TABLE floor_versions
            DROP COLUMN IF EXISTS notes,
            DROP COLUMN IF EXISTS draft_revision,
            DROP COLUMN IF EXISTS layout_metadata
        """
    )
