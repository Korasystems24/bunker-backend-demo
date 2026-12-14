"""/stats: код сбоя датчика в точке серии — для красных полос на графиках «Истории».

В точке часа `sensor_status` = наибольший код >= 1 среди замеров часа, иначе null.
"""

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from tests.conftest import refresh_hourly_cagg

if TYPE_CHECKING:
    from src.bootstrap import Container

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("clean_query_database")]


async def _seed_bunkers(app: FastAPI) -> None:
    container: Container = app.state.container
    async with container.engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO bunkers (id, name) VALUES ('bunker-1', 'Б1'), ('bunker-2', 'Б2')")
        )


async def _insert(
    app: FastAPI,
    ts: datetime,
    *,
    avg_level: float | None,
    sensor_status: int | None,
    bunker_id: str = "bunker-1",
) -> None:
    container: Container = app.state.container
    async with container.engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO measurements "
                "(bunker_id, event_id, ts, avg_level, mass, sensor_status) "
                "VALUES (:b, gen_random_uuid(), :ts, :avg, :mass, :s)"
            ),
            {
                "b": bunker_id,
                "ts": ts,
                "avg": avg_level,
                "mass": None if avg_level is None else avg_level * 5,
                "s": sensor_status,
            },
        )


def _hour(hours_back: int) -> datetime:
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    return now - timedelta(hours=hours_back)


async def _series(client: AsyncClient) -> list[dict[str, Any]]:
    response = await client.get("/api/v1/bunkers/bunker-1/stats", params={"period": "day"})
    assert response.status_code == 200
    return response.json()["series"]


def _point(series: list[dict[str, Any]], hour: datetime) -> dict[str, Any]:
    matches = [p for p in series if datetime.fromisoformat(p["ts"]) == hour]
    assert len(matches) == 1, f"нет точки {hour.isoformat()} в {[p['ts'] for p in series]}"
    return matches[0]


async def test_normal_hours_have_null_status(client: AsyncClient, app: FastAPI) -> None:
    await _seed_bunkers(app)
    await _insert(app, _hour(3) + timedelta(minutes=5), avg_level=2.0, sensor_status=0)
    await _insert(app, _hour(3) + timedelta(minutes=25), avg_level=2.1, sensor_status=None)
    await refresh_hourly_cagg(app)

    point = _point(await _series(client), _hour(3))

    assert point["sensor_status"] is None
    assert point["avg_level"] == pytest.approx(2.05)


async def test_fully_faulty_hour_is_present_with_code(client: AsyncClient, app: FastAPI) -> None:
    await _seed_bunkers(app)
    await _insert(app, _hour(4) + timedelta(minutes=10), avg_level=2.0, sensor_status=0)
    for minute in (5, 25, 45):
        await _insert(app, _hour(3) + timedelta(minutes=minute), avg_level=None, sensor_status=98)
    await _insert(app, _hour(2) + timedelta(minutes=10), avg_level=2.2, sensor_status=0)
    await refresh_hourly_cagg(app)

    series = await _series(client)
    faulty = _point(series, _hour(3))

    assert faulty["sensor_status"] == 98
    assert faulty["avg_level"] is None
    assert faulty["mass"] is None
    assert _point(series, _hour(4))["sensor_status"] is None
    assert _point(series, _hour(2))["sensor_status"] is None


async def test_partly_faulty_hour_gets_highest_code(client: AsyncClient, app: FastAPI) -> None:
    await _seed_bunkers(app)
    await _insert(app, _hour(3) + timedelta(minutes=5), avg_level=None, sensor_status=2)
    await _insert(app, _hour(3) + timedelta(minutes=15), avg_level=None, sensor_status=99)
    await _insert(app, _hour(3) + timedelta(minutes=45), avg_level=2.0, sensor_status=0)
    await refresh_hourly_cagg(app)

    point = _point(await _series(client), _hour(3))

    assert point["sensor_status"] == 99
    assert point["avg_level"] == pytest.approx(2.0)


async def test_fresh_unmaterialized_hour_has_code(client: AsyncClient, app: FastAPI) -> None:
    # Текущий час без refresh агрегата (real-time часть) — код тоже есть.
    await _seed_bunkers(app)
    await refresh_hourly_cagg(app)
    await _insert(app, datetime.now(UTC) - timedelta(seconds=30), avg_level=None, sensor_status=1)

    point = _point(await _series(client), _hour(0))

    assert point["sensor_status"] == 1


async def test_other_bunker_faults_do_not_leak(client: AsyncClient, app: FastAPI) -> None:
    await _seed_bunkers(app)
    await _insert(app, _hour(3) + timedelta(minutes=5), avg_level=2.0, sensor_status=0)
    await _insert(
        app,
        _hour(3) + timedelta(minutes=6),
        avg_level=None,
        sensor_status=2,
        bunker_id="bunker-2",
    )
    await refresh_hourly_cagg(app)

    point = _point(await _series(client), _hour(3))

    assert point["sensor_status"] is None
