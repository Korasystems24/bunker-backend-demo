"""Журнал событий бункера: время, тип и полезная нагрузка.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            CREATE TABLE bunker_events (
                id        BIGSERIAL PRIMARY KEY,
                bunker_id TEXT NOT NULL REFERENCES bunkers(id) ON DELETE CASCADE,
                ts        TIMESTAMPTZ NOT NULL DEFAULT now(),
                type      TEXT NOT NULL,
                payload   JSONB NOT NULL
            )
            """
        )
    )
    op.execute(
        sa.text("CREATE INDEX ix_bunker_events_bunker_ts ON bunker_events (bunker_id, ts DESC)")
    )


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS bunker_events CASCADE"))
