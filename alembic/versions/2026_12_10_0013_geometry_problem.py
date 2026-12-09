"""Признак недостоверной геометрии: причина и время её установки/снятия.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-10
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE geometries "
        "ADD COLUMN mbr_problem TEXT NULL, "
        "ADD COLUMN mbr_problem_at TIMESTAMPTZ NULL"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE geometries DROP COLUMN mbr_problem, DROP COLUMN mbr_problem_at")
