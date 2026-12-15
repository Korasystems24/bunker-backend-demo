"""/stats: интервалы сбоев датчика с точным временем — для полосы сбоев под графиками.

Интервал — подряд идущие сбойные замеры с одним кодом. Его обрывает смена кода или
нормальные замеры дольше минуты; пропуск телеметрии (строк нет) интервал не обрывает.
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

STEP = timedelta(seconds=5)


async def _seed_bunkers(app: FastAPI) -> None:
    container: Container = app.state.container
    async with container.engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO bunkers (id, name) VALUES ('bunker-1', 'Б1'), ('bunker-2', 'Б2')")
        )


async def _insert_run(
    app: FastAPI,
    start: datetime,
    count: int,
    *,
    sensor_status: int | None,
    step: timedelta = STEP,
    bunker_id: str = "bunker-1",
) -> datetime:
    """Вставляет count замеров с шагом step; возвращает время последнего."""
    faulty = sensor_status is not None and sensor_status >= 1
    rows = [
        {
            "b": bunker_id,
            "ts": start + step * i,
            "avg": None if faulty else 2.0,
            "mass": None if faulty else 10.0,
            "s": sensor_status,
        }
        for i in range(count)
    ]
    container: Container = app.state.container
    async with container.engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO measurements "
                "(bunker_id, event_id, ts, avg_level, mass, sensor_status) "
                "VALUES (:b, gen_random_uuid(), :ts, :avg, :mass, :s)"
            ),
            rows,
        )
    return start + step * (count - 1)


async def _faults(client: AsyncClient, app: FastAPI, period: str = "day") -> list[dict[str, Any]]:
    # Серия /stats читает часовую сводку: без refresh старые строки в неё не попадут (404).
    await refresh_hourly_cagg(app)
    response = await client.get("/api/v1/bunkers/bunker-1/stats", params={"period": period})
    assert response.status_code == 200
    return response.json()["faults"]


def _t(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _base() -> datetime:
    return (datetime.now(UTC) - timedelta(hours=6)).replace(microsecond=0)


async def test_no_faults_gives_empty_list(client: AsyncClient, app: FastAPI) -> None:
    await _seed_bunkers(app)
    await _insert_run(app, _base(), 20, sensor_status=0)
    await _insert_run(app, _base() + timedelta(minutes=5), 20, sensor_status=None)

    assert await _faults(client, app) == []


async def test_continuous_fault_is_one_interval_with_exact_bounds(
    client: AsyncClient, app: FastAPI
) -> None:
    await _seed_bunkers(app)
    start = _base()
    await _insert_run(app, start - timedelta(minutes=1), 12, sensor_status=0)
    end = await _insert_run(app, start, 121, sensor_status=98)
    await _insert_run(app, end + STEP, 12, sensor_status=0)

    faults = await _faults(client, app)

    assert len(faults) == 1
    assert _t(faults[0]["start"]) == start
    assert _t(faults[0]["end"]) == end
    assert faults[0]["sensor_status"] == 98
    assert faults[0]["samples"] == 121


async def test_code_change_splits_intervals(client: AsyncClient, app: FastAPI) -> None:
    await _seed_bunkers(app)
    start = _base()
    end_2 = await _insert_run(app, start, 60, sensor_status=2)
    end_99 = await _insert_run(app, end_2 + STEP, 24, sensor_status=99)

    faults = await _faults(client, app)

    assert [(f["sensor_status"], f["samples"]) for f in faults] == [(2, 60), (99, 24)]
    assert _t(faults[0]["end"]) == end_2
    assert _t(faults[1]["start"]) == end_2 + STEP
    assert _t(faults[1]["end"]) == end_99


async def test_normal_stretch_longer_than_a_minute_splits(
    client: AsyncClient, app: FastAPI
) -> None:
    await _seed_bunkers(app)
    start = _base()
    end_a = await _insert_run(app, start, 30, sensor_status=98)
    # Две минуты нормальных замеров между сбоями.
    end_ok = await _insert_run(app, end_a + STEP, 24, sensor_status=0)
    await _insert_run(app, end_ok + STEP, 30, sensor_status=98)

    faults = await _faults(client, app)

    assert [(f["sensor_status"], f["samples"]) for f in faults] == [(98, 30), (98, 30)]


async def test_short_normal_blip_does_not_split(client: AsyncClient, app: FastAPI) -> None:
    await _seed_bunkers(app)
    start = _base()
    end_a = await _insert_run(app, start, 30, sensor_status=98)
    # Три нормальных замера (15 с) — дребезг, а не конец сбоя.
    end_ok = await _insert_run(app, end_a + STEP, 3, sensor_status=0)
    end_b = await _insert_run(app, end_ok + STEP, 30, sensor_status=98)

    faults = await _faults(client, app)

    assert len(faults) == 1
    assert _t(faults[0]["start"]) == start
    assert _t(faults[0]["end"]) == end_b
    assert faults[0]["samples"] == 60


async def test_missing_telemetry_does_not_split(client: AsyncClient, app: FastAPI) -> None:
    # Как 29.11 на проде: телеметрия приходила кусками, а связи с радаром не было всё время.
    await _seed_bunkers(app)
    start = _base()
    end_a = await _insert_run(app, start, 240, sensor_status=2)
    end_b = await _insert_run(app, end_a + timedelta(minutes=40), 240, sensor_status=2)

    faults = await _faults(client, app)

    assert len(faults) == 1
    assert _t(faults[0]["start"]) == start
    assert _t(faults[0]["end"]) == end_b
    assert faults[0]["samples"] == 480


async def test_other_bunker_and_rows_before_period_are_excluded(
    client: AsyncClient, app: FastAPI
) -> None:
    await _seed_bunkers(app)
    await _insert_run(app, _base(), 20, sensor_status=0)
    await _insert_run(app, _base(), 20, sensor_status=2, bunker_id="bunker-2")
    old = datetime.now(UTC) - timedelta(days=2)
    await _insert_run(app, old, 20, sensor_status=98)

    assert await _faults(client, app, "day") == []
    week = await _faults(client, app, "week")
    assert [(f["sensor_status"], f["samples"]) for f in week] == [(98, 20)]


async def test_faults_are_ordered_by_start(client: AsyncClient, app: FastAPI) -> None:
    await _seed_bunkers(app)
    base = _base()
    await _insert_run(app, base + timedelta(hours=2), 10, sensor_status=99)
    await _insert_run(app, base, 10, sensor_status=1)
    await _insert_run(app, base + timedelta(hours=1), 10, sensor_status=0)

    faults = await _faults(client, app)

    assert [f["sensor_status"] for f in faults] == [1, 99]
