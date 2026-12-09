"""POST /api/v1/geometry/problem: геометрия недостоверна (шаг 1а плана mbr-vessel-models)."""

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

GEOMETRY_URL = "/api/v1/geometry"
PROBLEM_URL = "/api/v1/geometry/problem"
EVENTS_URL = "/api/v1/bunkers/bunker-1/events"
GET_GEOMETRY_URL = "/api/v1/bunkers/bunker-1/geometry"
LATEST_URL = "/api/v1/bunkers/bunker-1/measurements/latest"
REASON = "тип сосуда Round пока не поддерживается"


def mbr_payload() -> dict[str, Any]:
    return load_fixture("geometry-mbr-umb01.json")


def problem(reason: str = REASON) -> dict[str, Any]:
    return {"bunker_id": "bunker-1", "reason": reason}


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


async def bunker_status(client: AsyncClient) -> str:
    bunkers = (await client.get("/api/v1/bunkers")).json()
    return next(b for b in bunkers if b["id"] == "bunker-1")["geometry_status"]


async def post_telemetry(client: AsyncClient, app: FastAPI) -> None:
    await client.post(
        "/api/v1/telemetry", json=load_fixture("telemetry-valid.json"), headers=auth_headers(app)
    )


async def version(client: AsyncClient) -> str | None:
    return (await client.get(LATEST_URL)).json()["geometry_version"]


class TestAuth:
    async def test_missing_token_401(self, client: AsyncClient) -> None:
        assert (await client.post(PROBLEM_URL, json=problem())).status_code == 401

    async def test_wrong_token_403(self, client: AsyncClient) -> None:
        response = await client.post(
            PROBLEM_URL, json=problem(), headers={"Authorization": "Bearer wrong"}
        )
        assert response.status_code == 403


class TestValidation:
    @pytest.mark.parametrize(
        "body",
        [
            {"bunker_id": "bunker-1", "reason": ""},
            {"bunker_id": "bunker-1", "reason": "x" * 501},
            {"bunker_id": "bunker-1"},
            {"bunker_id": "bunker-1", "reason": "r", "extra": 1},
        ],
    )
    async def test_bad_body_422(
        self, client: AsyncClient, app: FastAPI, body: dict[str, Any]
    ) -> None:
        response = await client.post(PROBLEM_URL, json=body, headers=auth_headers(app))
        assert response.status_code == 422


class TestProblemWithoutGeometry:
    async def test_catalog_status_before_anything(self, client: AsyncClient, app: FastAPI) -> None:
        await post_telemetry(client, app)

        assert await bunker_status(client) == "catalog"
        assert (await client.get(GET_GEOMETRY_URL)).json().get("problem") is None

    async def test_problem_recorded(self, client: AsyncClient, app: FastAPI) -> None:
        await post_telemetry(client, app)
        before = await version(client)

        response = await client.post(PROBLEM_URL, json=problem(), headers=auth_headers(app))

        assert response.status_code == 200
        assert response.json() == {"changed": True}
        assert await bunker_status(client) == "problem"
        body = (await client.get(GET_GEOMETRY_URL)).json()
        assert body["source"] == "catalog"
        assert body["problem"] == REASON
        assert await version(client) not in (None, before)
        events = (await client.get(EVENTS_URL)).json()
        assert len(events) == 1
        assert events[0]["type"] == "geometry_unsupported"
        assert events[0]["payload"] == {"reason": REASON, "had_geometry": False}

    async def test_same_reason_again_no_event(self, client: AsyncClient, app: FastAPI) -> None:
        await client.post(PROBLEM_URL, json=problem(), headers=auth_headers(app))

        response = await client.post(PROBLEM_URL, json=problem(), headers=auth_headers(app))

        assert response.json() == {"changed": False}
        assert len((await client.get(EVENTS_URL)).json()) == 1

    async def test_other_reason_new_event(self, client: AsyncClient, app: FastAPI) -> None:
        await client.post(PROBLEM_URL, json=problem(), headers=auth_headers(app))
        await client.post(PROBLEM_URL, json=problem("другая причина"), headers=auth_headers(app))

        events = (await client.get(EVENTS_URL)).json()
        assert [e["payload"]["reason"] for e in events] == ["другая причина", REASON]


class TestProblemAfterGeometry:
    async def test_had_geometry_and_cleared_by_same_geometry(
        self, client: AsyncClient, app: FastAPI
    ) -> None:
        await post_telemetry(client, app)
        await client.post(GEOMETRY_URL, json=mbr_payload(), headers=auth_headers(app))
        assert await bunker_status(client) == "ok"

        await client.post(PROBLEM_URL, json=problem(), headers=auth_headers(app))
        assert await bunker_status(client) == "problem"
        problem_version = await version(client)
        body = (await client.get(GET_GEOMETRY_URL)).json()
        assert body["source"] == "mbr"
        assert body["problem"] == REASON

        await client.post(GEOMETRY_URL, json=mbr_payload(), headers=auth_headers(app))

        assert await bunker_status(client) == "ok"
        assert (await client.get(GET_GEOMETRY_URL)).json().get("problem") is None
        assert await version(client) != problem_version
        events = (await client.get(EVENTS_URL)).json()
        assert [e["type"] for e in events] == ["geometry_unsupported"]
        assert events[0]["payload"]["had_geometry"] is True

    async def test_etag_changes_with_problem(self, client: AsyncClient, app: FastAPI) -> None:
        await client.post(GEOMETRY_URL, json=mbr_payload(), headers=auth_headers(app))
        first = (await client.get(GET_GEOMETRY_URL)).headers["etag"]

        await client.post(PROBLEM_URL, json=problem(), headers=auth_headers(app))

        assert (await client.get(GET_GEOMETRY_URL)).headers["etag"] != first
