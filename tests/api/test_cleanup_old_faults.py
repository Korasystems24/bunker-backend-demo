"""Миграция 0015: старые окна сбоев (до sensor_status) — величины NULL, код сбоя.

Окна взяты из данных прода 14.12.2026 (edge-agent docs/plans/cleanup-old-faults.md).
SQL берётся из модуля миграции и выполняется на тестовой БД.
"""

import importlib.util
import uuid
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

import pytest
from fastapi import FastAPI
from sqlalchemy import text
from tests.conftest import refresh_hourly_cagg

if TYPE_CHECKING:
    from src.bootstrap import Container

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("clean_database")]

_MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "alembic"
    / "versions"
    / "2026_12_14_0015_null_old_fault_windows.py"
)


def _load_migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migration_0015", _MIGRATION)
    assert spec is not None and spec.loader is not None, f"нет файла {_MIGRATION}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _insert(
    app: FastAPI,
    ts: str,
    *,
    avg: float | None,
    mn: float | None,
    mx: float | None,
    mass: float | None,
    volume: float | None,
    bunker_id: str = "bunker-1",
    sensor_status: int | None = None,
) -> None:
    container: Container = app.state.container
    async with container.engine.begin() as conn:
        if bunker_id != "bunker-1":
            await conn.execute(
                text("INSERT INTO bunkers (id, name) VALUES (:id, :id) ON CONFLICT DO NOTHING"),
                {"id": bunker_id},
            )
        await conn.execute(
            text(
                "INSERT INTO measurements (bunker_id, event_id, ts, avg_level, min_level, "
                "max_level, volume, mass, sensor_status) VALUES (:b, :e, :ts, :avg, :mn, "
                ":mx, :v, :m, :s)"
            ),
            {
                "b": bunker_id,
                "e": uuid.uuid4(),
                "ts": datetime.fromisoformat(ts),
                "avg": avg,
                "mn": mn,
                "mx": mx,
                "v": volume,
                "m": mass,
                "s": sensor_status,
            },
        )


async def _apply(app: FastAPI) -> None:
    module = _load_migration()
    container: Container = app.state.container
    async with container.engine.begin() as conn:
        for statement in module.UPDATE_STATEMENTS:
            await conn.execute(text(statement))
    connectable = container.engine.execution_options(isolation_level="AUTOCOMMIT")
    async with connectable.connect() as conn:
        for statement in module.REFRESH_STATEMENTS:
            await conn.execute(text(statement))


async def _row(app: FastAPI, ts: str, bunker_id: str = "bunker-1") -> dict[str, Any]:
    container: Container = app.state.container
    async with container.engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT avg_level, min_level, max_level, mass, volume, sensor_status "
                "FROM measurements WHERE bunker_id = :b AND ts = :ts"
            ),
            {"b": bunker_id, "ts": datetime.fromisoformat(ts)},
        )
        return dict(result.mappings().one())


def _nulled(row: dict[str, Any], code: int) -> bool:
    values = (row["avg_level"], row["min_level"], row["max_level"], row["mass"], row["volume"])
    return all(v is None for v in values) and row["sensor_status"] == code


# Времена границ — точные ts прода (с микросекундами): конец окна в SQL должен их захватывать.
# Строки прода: обрыв RS485 (масса 0), нули после перезапуска OPC, MBR 10.2.5 («полка» 1.40),
# нули после перезапуска MBR.
@pytest.mark.parametrize(
    ("ts", "values", "code"),
    [
        ("2026-11-29T18:37:00.912542+00:00", (None, None, None, 0.0, 0.0), 2),
        ("2026-11-30T05:00:00+00:00", (None, None, None, 0.0, 0.0), 2),
        ("2026-11-30T13:44:32.057322+00:00", (None, None, None, 0.0, 0.0), 2),
        ("2026-11-30T13:47:04.102546+00:00", (None, None, None, 0.0, 0.0), 99),
        ("2026-11-30T14:47:03.579114+00:00", (None, None, None, 0.0, 0.0), 99),
        ("2026-12-09T03:41:04.135236+00:00", (0.9329, 0.9329, 0.9329, 4.752, 5.28), 98),
        ("2026-12-09T08:00:00+00:00", (1.39, 1.39, 1.40, 7.22, 8.02), 98),
        ("2026-12-09T09:00:00+00:00", (None, None, None, 0.0, 0.0), 98),
        ("2026-12-09T12:51:38.123934+00:00", (2.2, 1.3, 2.7113, 0.0, 0.0), 98),
        ("2026-12-09T13:14:15.262092+00:00", (None, None, None, 0.0, 0.0), 99),
        ("2026-12-09T13:18:45.321584+00:00", (2.23668, 1.4004, 2.7037, 0.0, 0.0), 99),
    ],
)
async def test_fault_rows_are_nulled_with_code(
    app: FastAPI, ts: str, values: tuple[float | None, ...], code: int
) -> None:
    avg, mn, mx, mass, volume = values
    await _insert(app, ts, avg=avg, mn=mn, mx=mx, mass=mass, volume=volume)

    await _apply(app)

    assert _nulled(await _row(app, ts), code)


# Нормальные замеры: между окнами 09.12, сразу за окнами, внутри окна без признака сбоя,
# нулевая масса вне окон, другой бункер в окне, уже размеченная строка.
@pytest.mark.parametrize(
    ("ts", "values", "bunker_id", "status"),
    [
        ("2026-12-09T12:51:43+00:00", (2.2, 1.3, 2.7113, 10.422, 11.58), "bunker-1", None),
        ("2026-12-09T13:00:00+00:00", (2.2, 1.3, 2.70, 10.5, 11.6), "bunker-1", None),
        ("2026-12-09T03:29:16+00:00", (2.20988, 1.26, 2.6626, 9.261, 10.29), "bunker-1", None),
        ("2026-12-09T13:18:50+00:00", (2.2383, 1.3798, 2.7113, 10.467, 11.63), "bunker-1", None),
        ("2026-11-30T14:48:00+00:00", (None, None, None, 0.0, 0.0), "bunker-1", None),
        ("2026-11-29T18:36:59+00:00", (None, None, None, 0.0, 0.0), "bunker-1", None),
        ("2026-12-01T10:00:00+00:00", (None, None, None, 0.0, 0.0), "bunker-1", None),
        ("2026-12-09T08:00:00+00:00", (2.1, 1.0, 2.6, 10.0, 11.1), "bunker-1", None),
        ("2026-12-09T08:00:00+00:00", (1.39, 1.39, 1.40, 7.22, 8.02), "bunker-001", None),
        ("2026-11-30T05:00:00+00:00", (None, None, None, 0.0, 0.0), "bunker-1", 1),
    ],
)
async def test_other_rows_are_untouched(
    app: FastAPI,
    ts: str,
    values: tuple[float | None, ...],
    bunker_id: str,
    status: int | None,
) -> None:
    avg, mn, mx, mass, volume = values
    await _insert(
        app,
        ts,
        avg=avg,
        mn=mn,
        mx=mx,
        mass=mass,
        volume=volume,
        bunker_id=bunker_id,
        sensor_status=status,
    )
    before = await _row(app, ts, bunker_id)

    await _apply(app)

    assert await _row(app, ts, bunker_id) == before


async def test_hourly_bucket_of_fully_faulty_hour_is_empty(app: FastAPI) -> None:
    # Весь час 09.12 08:00 — «полка» MBR 10.2.5: после чистки часовая точка пустая (разрыв графика).
    for minute in (0, 20, 40):
        await _insert(
            app,
            f"2026-12-09T08:{minute:02d}:00+00:00",
            avg=1.39,
            mn=1.39,
            mx=1.40,
            mass=7.22,
            volume=8.02,
        )
    await refresh_hourly_cagg(app)

    await _apply(app)

    container: Container = app.state.container
    async with container.engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT avg_level, min_level, max_level, mass, volume FROM measurements_hourly "
                "WHERE bunker_id = 'bunker-1' AND bucket = '2026-12-09T08:00:00+00:00'"
            )
        )
        bucket = result.one()
    assert all(value is None for value in bucket)


async def test_migration_is_after_sensor_status() -> None:
    module = _load_migration()
    assert module.revision == "0015"
    assert module.down_revision == "0014"
