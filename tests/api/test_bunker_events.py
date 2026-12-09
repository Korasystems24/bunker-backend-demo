"""Журнал событий бункера: событие geometry_changed и GET /bunkers/{id}/events (шаг 2а)."""

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from tests.conftest import auth_headers, load_fixture

if TYPE_CHECKING:
    from src.bootstrap import Container

URL = "/api/v1/geometry"
EVENTS_URL = "/api/v1/bunkers/bunker-1/events"


def mbr_payload() -> dict[str, Any]:
    return load_fixture("geometry-mbr-umb01.json")


@pytest_asyncio.fixture
async def fresh_bunkers(app: FastAPI) -> AsyncIterator[None]:
    container: Container = app.state.container
    async with container.engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE measurements, beam_readings, buildup_zones, edge_events, "
                "ingest_ledger, edge_nodes, alerts, bunker_events, geometries, bunkers CASCADE"
            )
        )
    yield


pytestmark = pytest.mark.usefixtures("fresh_bunkers")


async def test_first_geometry_no_event(client: AsyncClient, app: FastAPI) -> None:
    await client.post(URL, json=mbr_payload(), headers=auth_headers(app))

    response = await client.get(EVENTS_URL)

    assert response.status_code == 200
    assert response.json() == []


async def test_same_geometry_again_no_event(client: AsyncClient, app: FastAPI) -> None:
    await client.post(URL, json=mbr_payload(), headers=auth_headers(app))
    await client.post(URL, json=mbr_payload(), headers=auth_headers(app))

    assert (await client.get(EVENTS_URL)).json() == []


async def test_changed_geometry_one_event_with_diff(client: AsyncClient, app: FastAPI) -> None:
    first = mbr_payload()
    await client.post(URL, json=first, headers=auth_headers(app))
    changed = mbr_payload()
    changed["dimensions"]["middle_x"] = first["dimensions"]["middle_x"] + 0.2
    changed["sensor"]["srp"]["x"] = 0.0

    await client.post(URL, json=changed, headers=auth_headers(app))
    events = (await client.get(EVENTS_URL)).json()

    assert len(events) == 1
    event = events[0]
    assert event["type"] == "geometry_changed"
    assert isinstance(event["id"], int)
    assert event["ts"].endswith(("Z", "+00:00"))
    changes = {c["field"]: c for c in event["payload"]["changes"]}
    assert set(changes) == {"dimensions.middle_x", "sensor.srp.x"}
    assert changes["sensor.srp.x"]["old"] == pytest.approx(first["sensor"]["srp"]["x"])
    assert changes["sensor.srp.x"]["new"] == pytest.approx(0.0)
    assert event["payload"]["beams_changed"] == 0


async def test_newest_first_and_limit(client: AsyncClient, app: FastAPI) -> None:
    await client.post(URL, json=mbr_payload(), headers=auth_headers(app))
    for gamma in (-40.0, -41.0, -42.0):
        changed = mbr_payload()
        changed["sensor"]["gamma"] = gamma
        await client.post(URL, json=changed, headers=auth_headers(app))

    events = (await client.get(EVENTS_URL)).json()
    limited = (await client.get(EVENTS_URL, params={"limit": 2})).json()

    assert len(events) == 3
    news = [
        next(c["new"] for c in e["payload"]["changes"] if c["field"] == "sensor.gamma")
        for e in events
    ]
    assert news == [-42.0, -41.0, -40.0]
    assert [e["id"] for e in limited] == [e["id"] for e in events[:2]]


@pytest.mark.parametrize("limit", [0, 201])
async def test_bad_limit_422(client: AsyncClient, app: FastAPI, limit: int) -> None:
    await client.post(URL, json=mbr_payload(), headers=auth_headers(app))

    response = await client.get(EVENTS_URL, params={"limit": limit})

    assert response.status_code == 422


async def test_unknown_bunker_404(client: AsyncClient) -> None:
    response = await client.get("/api/v1/bunkers/no-such-bunker/events")

    assert response.status_code == 404
