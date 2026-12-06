"""Геометрия MBR от edgepc: сырые настройки и время получения.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-06
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE geometries "
        "ADD COLUMN mbr JSONB NULL, "
        "ADD COLUMN mbr_received_at TIMESTAMPTZ NULL"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE geometries "
        "DROP COLUMN mbr, "
        "DROP COLUMN mbr_received_at"
    )
