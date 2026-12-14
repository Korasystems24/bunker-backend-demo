"""Чистка старых окон сбоев (до sensor_status): величины NULL, код сбоя.

В окнах старых ложных данных (29.11–30.11 и 09.12.2026) обнуляем величины
замеров и проставляем sensor_status. Пересчитываем measurements_hourly
только за затронутые промежутки. Данные необратимы: откат — дамп прода
bunker-db-2026-12-14-before-0014.dump.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ZERO = "mass = 0"
MBR_1025 = "(mass = 0 OR max_level <= 1.41 OR (avg_level IS NULL AND max_level IS NULL))"

# (начало включительно, конец включительно, код sensor_status, признак сбоя в SQL).
# ts на проде хранится с микросекундами, поэтому концы окон — до конца секунды
# (x.999999), иначе последний замер секунды (например 13:44:32.057322) не попадает.
FAULT_WINDOWS: tuple[tuple[str, str, int, str], ...] = (
    ("2026-11-29T18:37:00+00:00", "2026-11-30T13:44:32.999999+00:00", 2, ZERO),
    ("2026-11-30T13:47:04+00:00", "2026-11-30T14:47:03.999999+00:00", 99, ZERO),
    ("2026-12-09T03:41:04+00:00", "2026-12-09T12:51:38.999999+00:00", 98, MBR_1025),
    ("2026-12-09T13:14:15+00:00", "2026-12-09T13:18:45.999999+00:00", 99, MBR_1025),
)

UPDATE_STATEMENTS: tuple[str, ...] = tuple(
    f"""
    UPDATE measurements
       SET avg_level = NULL,
           min_level = NULL,
           max_level = NULL,
           mass = NULL,
           volume = NULL,
           sensor_status = {code}
     WHERE bunker_id = 'bunker-1'
       AND ts BETWEEN '{start}' AND '{end}'
       AND (sensor_status IS NULL OR sensor_status = 0)
       AND {feature}
    """
    for start, end, code, feature in FAULT_WINDOWS
)

REFRESH_STATEMENTS: tuple[str, ...] = (
    "CALL refresh_continuous_aggregate("
    "'measurements_hourly', '2026-11-29T18:00:00+00:00', '2026-11-30T15:00:00+00:00')",
    "CALL refresh_continuous_aggregate("
    "'measurements_hourly', '2026-12-09T03:00:00+00:00', '2026-12-09T14:00:00+00:00')",
)


def upgrade() -> None:
    for statement in UPDATE_STATEMENTS:
        op.execute(statement)
    with op.get_context().autocommit_block():
        for statement in REFRESH_STATEMENTS:
            op.execute(statement)


def downgrade() -> None:
    # Данные необратимы: исходные величины затёрты. Откат — дамп прода от 14.12
    # bunker-db-2026-12-14-before-0014.dump.
    pass
