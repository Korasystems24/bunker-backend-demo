"""Статус датчика в измерениях: 0 норма, 1/2/3 — сбои, 98/99 — коды edgepc.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE measurements ADD COLUMN sensor_status SMALLINT NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE measurements DROP COLUMN sensor_status")
