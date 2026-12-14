"""Приём и выдача статуса датчика (план sensor-status-alarm, шаг 1).

При `sensor_status` >= 1 величины недостоверны: avg/min/max_level, volume, mass
сохраняются как NULL, лучи — как есть, детектор налипаний не запускается.
При 0 и без поля — как раньше.
"""

import copy
from typing import TYPE_CHECKING, Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from tests.conftest import auth_headers, load_fixture

if TYPE_CHECKING:
    from src.bootstrap import Container

pytestmark = pytest.mark.usefixtures("clean_database")

VALUE_COLUMNS = ("avg_level", "min_level", "max_level", "volume", "mass")


def batch(**overrides: Any) -> dict[str, Any]:
    fixture = copy.deepcopy(load_fixture("telemetry-valid.json"))
    fixture["packets"][0].update(overrides)
    return fixture


async def fetch_row(app: FastAPI, sql: str) -> dict[str, Any]:
    container: Container = app.state.container
    async with container.engine.begin() as conn:
        row = (await conn.execute(text(sql))).mappings().one()
        return dict(row)


async def fetch_scalar(app: FastAPI, sql: str) -> object:
    container: Container = app.state.container
    async with container.engine.begin() as conn:
        return await conn.scalar(text(sql))


async def post(client: AsyncClient, app: FastAPI, payload: dict[str, Any]) -> None:
    response = await client.post("/api/v1/telemetry", json=payload, headers=auth_headers(app))
    assert response.status_code == 200, response.text
    assert response.json()["inserted"] == 1


class TestIngest:
    @pytest.mark.parametrize("status", [1, 2, 3, 98, 99])
    async def test_fault_nulls_values_keeps_beams(
        self, client: AsyncClient, app: FastAPI, status: int
    ) -> None:
        # В фикстуре величины ненулевые (3.14 м, 1187.4 т, 1425.8 м³) — их нельзя показывать.
        await post(client, app, batch(sensor_status=status))

        row = await fetch_row(
            app, f"SELECT sensor_status, {', '.join(VALUE_COLUMNS)} FROM measurements"
        )
        assert row["sensor_status"] == status
        assert {key: row[key] for key in VALUE_COLUMNS} == dict.fromkeys(VALUE_COLUMNS)
        # Пакет и лучи сохраняются: в истории видно, когда был сбой.
        assert await fetch_scalar(app, "SELECT count(*) FROM beam_readings") == 64
        assert await fetch_scalar(app, "SELECT count(*) FROM buildup_zones") == 0

    @pytest.mark.parametrize("overrides", [{"sensor_status": 0}, {}], ids=["status-0", "absent"])
    async def test_normal_or_absent_status_keeps_values(
        self, client: AsyncClient, app: FastAPI, overrides: dict[str, Any]
    ) -> None:
        await post(client, app, batch(**overrides))

        row = await fetch_row(
            app, f"SELECT sensor_status, {', '.join(VALUE_COLUMNS)} FROM measurements"
        )
        assert row["sensor_status"] == overrides.get("sensor_status")
        assert row["avg_level"] == pytest.approx(3.14)
        assert row["mass"] == pytest.approx(1187.4)
        assert row["volume"] == pytest.approx(1425.8)
        # min/max по надёжным лучам — как в test_ingest.py::test_min_max_computed_on_ingest.
        assert row["min_level"] == pytest.approx(2.01)
        assert row["max_level"] == pytest.approx(99.5)
        assert await fetch_scalar(app, "SELECT count(*) FROM buildup_zones") == 8

    async def test_negative_status_rejected_without_writes(
        self, client: AsyncClient, app: FastAPI
    ) -> None:
        response = await client.post(
            "/api/v1/telemetry", json=batch(sensor_status=-1), headers=auth_headers(app)
        )

        assert response.status_code == 422
        assert await fetch_scalar(app, "SELECT count(*) FROM measurements") == 0


class TestQuery:
    async def test_latest_returns_fault_status_and_null_values(
        self, client: AsyncClient, app: FastAPI
    ) -> None:
        await post(client, app, batch(sensor_status=2))

        response = await client.get("/api/v1/bunkers/bunker-1/measurements/latest")

        assert response.status_code == 200
        body = response.json()
        assert body["sensor_status"] == 2
        assert {key: body[key] for key in VALUE_COLUMNS} == dict.fromkeys(VALUE_COLUMNS)
        assert len(body["beams"]) == 64

    async def test_latest_returns_null_status_for_old_edge(
        self, client: AsyncClient, app: FastAPI
    ) -> None:
        await post(client, app, batch())

        body = (await client.get("/api/v1/bunkers/bunker-1/measurements/latest")).json()

        assert "sensor_status" in body
        assert body["sensor_status"] is None
        assert body["mass"] == pytest.approx(1187.4)

    async def test_measurements_page_returns_status(
        self, client: AsyncClient, app: FastAPI
    ) -> None:
        await post(client, app, batch(sensor_status=0))

        response = await client.get(
            "/api/v1/bunkers/bunker-1/measurements",
            params={"from": "2026-08-25T00:00:00Z", "to": "2026-08-26T00:00:00Z"},
        )

        assert response.status_code == 200, response.text
        items = response.json()["items"]
        assert len(items) == 1
        assert items[0]["sensor_status"] == 0
