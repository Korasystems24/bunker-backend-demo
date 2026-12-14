"""Поле surface в GET /bunkers/{id}/measurements/latest (шаг 6 плана отрисовки)."""

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from tests.conftest import auth_headers, load_fixture

if TYPE_CHECKING:
    from src.bootstrap import Container

LATEST_URL = "/api/v1/bunkers/bunker-1/measurements/latest"


@pytest_asyncio.fixture
async def fresh_bunkers(app: FastAPI) -> AsyncIterator[None]:
    container: Container = app.state.container
    async with container.engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE measurements, beam_readings, buildup_zones, edge_events, "
                "ingest_ledger, edge_nodes, alerts, geometries, bunkers CASCADE"
            )
        )
    yield


pytestmark = pytest.mark.usefixtures("fresh_bunkers")


async def post_telemetry(client: AsyncClient, app: FastAPI) -> None:
    response = await client.post(
        "/api/v1/telemetry", json=load_fixture("telemetry-valid.json"), headers=auth_headers(app)
    )
    assert response.status_code == 200


async def test_surface_with_mbr_geometry(client: AsyncClient, app: FastAPI) -> None:
    await client.post(
        "/api/v1/geometry", json=load_fixture("geometry-mbr-umb01.json"), headers=auth_headers(app)
    )
    await post_telemetry(client, app)

    response = await client.get(LATEST_URL)

    assert response.status_code == 200
    surface = response.json()["surface"]
    assert surface is not None
    assert surface["grid"] == "rect"
    assert (surface["nx"], surface["ny"]) == (18, 18)
    assert len(surface["x"]) == 18 and len(surface["y"]) == 18
    assert len(surface["z"]) == 18 and all(len(row) == 18 for row in surface["z"])
    flat = [z for row in surface["z"] for z in row]
    assert surface["min"] == pytest.approx(min(flat))
    assert surface["max"] == pytest.approx(max(flat))
    assert 0.0 <= surface["min"] <= surface["max"] <= 3.4
    assert len(response.json()["beams"]) == 64  # лучи как раньше


@pytest.mark.parametrize("status", [1, 2, 98, 99])
async def test_surface_null_on_sensor_fault(client: AsyncClient, app: FastAPI, status: int) -> None:
    """План sensor-status-alarm: при sensor_status >= 1 лучи недостоверны (при 98 —
    подмена MBR 1.40 м), поверхность по ним не строится; лучи отдаются как есть."""
    await client.post(
        "/api/v1/geometry", json=load_fixture("geometry-mbr-umb01.json"), headers=auth_headers(app)
    )
    fixture = load_fixture("telemetry-valid.json")
    fixture["packets"][0]["sensor_status"] = status
    response = await client.post("/api/v1/telemetry", json=fixture, headers=auth_headers(app))
    assert response.status_code == 200

    body = (await client.get(LATEST_URL)).json()

    assert body["sensor_status"] == status
    assert body["surface"] is None
    assert len(body["beams"]) == 64


async def test_surface_built_on_normal_status(client: AsyncClient, app: FastAPI) -> None:
    await client.post(
        "/api/v1/geometry", json=load_fixture("geometry-mbr-umb01.json"), headers=auth_headers(app)
    )
    fixture = load_fixture("telemetry-valid.json")
    fixture["packets"][0]["sensor_status"] = 0
    await client.post("/api/v1/telemetry", json=fixture, headers=auth_headers(app))

    assert (await client.get(LATEST_URL)).json()["surface"] is not None


async def test_surface_null_without_mbr_geometry(client: AsyncClient, app: FastAPI) -> None:
    await post_telemetry(client, app)

    response = await client.get(LATEST_URL)

    assert response.status_code == 200
    assert response.json()["surface"] is None


async def test_round_polar_surface(client: AsyncClient, app: FastAPI) -> None:
    """Круг (шаг 7а): поверхность — полярная сетка 36 × 9 до радиуса средней части."""
    response = await client.post(
        "/api/v1/geometry", json=load_fixture("geometry-mbr-round.json"), headers=auth_headers(app)
    )
    assert response.status_code in (200, 201, 202)
    await post_telemetry(client, app)

    response = await client.get(LATEST_URL)

    assert response.status_code == 200
    surface = response.json()["surface"]
    assert surface is not None
    assert surface["grid"] == "polar"
    assert (surface["n_angle"], surface["n_ring"]) == (36, 9)
    assert len(surface["z"]) == 9 and all(len(row) == 36 for row in surface["z"])
    assert surface["radius_m"][-1] == pytest.approx(1.2)
    assert 0.0 <= surface["min"] <= surface["max"] <= 3.4
