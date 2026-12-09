"""Приём и хранение геометрии Round и Star (шаг 4а плана mbr-vessel-models).

Фикстуры geometry-mbr-round.json и geometry-mbr-star.json синтетические: поля —
по контрактам RoundDimensions/StarDimensions (edge-agent, notes/mbr-vessel-models-wcf.md),
не сверены с живым WCF. Сенсор и лучи — как у UMB01.
"""

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from src.domain.geometry.geometry_diff import geometry_diff
from src.domain.geometry.mbr_geometry import MbrGeometry
from tests.conftest import auth_headers, load_fixture

if TYPE_CHECKING:
    from src.bootstrap import Container

URL = "/api/v1/geometry"
GET_GEOMETRY_URL = "/api/v1/bunkers/bunker-1/geometry"
EVENTS_URL = "/api/v1/bunkers/bunker-1/events"


def payload(name: str) -> dict[str, Any]:
    return load_fixture(f"geometry-mbr-{name}.json")


def model(name: str) -> MbrGeometry:
    raw = payload(name)
    raw.pop("bunker_id")
    return MbrGeometry.model_validate(raw)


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


async def bunker_status(client: AsyncClient) -> str:
    bunkers = (await client.get("/api/v1/bunkers")).json()
    return next(b for b in bunkers if b["id"] == "bunker-1")["geometry_status"]


class TestModel:
    @pytest.mark.parametrize("name", ["umb01", "round", "star"])
    def test_roundtrip_through_json(self, name: str) -> None:
        geometry = model(name)
        assert MbrGeometry.model_validate(geometry.model_dump(mode="json")) == geometry

    def test_round_dimensions_with_rectangular_type_rejected(self) -> None:
        raw = payload("round")
        raw.pop("bunker_id")
        raw["vessel_type"] = "Rectangular"
        with pytest.raises(ValueError):
            MbrGeometry.model_validate(raw)

    def test_diff_rectangular_to_round_lists_both_shapes(self) -> None:
        diff = geometry_diff(model("umb01"), model("round"))
        fields = {c["field"]: c for c in diff["changes"]}
        assert fields["vessel_type"]["old"] == "Rectangular"
        assert fields["vessel_type"]["new"] == "Round"
        assert fields["dimensions.middle_x"]["new"] is None
        assert fields["dimensions.middle_diameter"]["old"] is None
        assert fields["dimensions.middle_diameter"]["new"] == pytest.approx(2.4)
        assert "dimensions.middle_height" not in fields  # та же высота
        assert diff["beams_changed"] == 0


@pytest.mark.usefixtures("fresh_bunkers")
class TestApi:
    @pytest.mark.parametrize("name", ["round", "star"])
    async def test_accepted_and_stored(self, client: AsyncClient, app: FastAPI, name: str) -> None:
        response = await client.post(URL, json=payload(name), headers=auth_headers(app))

        assert response.status_code == 200
        assert response.json() == {"changed": True}
        again = await client.post(URL, json=payload(name), headers=auth_headers(app))
        assert again.json() == {"changed": False}

    async def test_type_dimension_mismatch_422(self, client: AsyncClient, app: FastAPI) -> None:
        bad = payload("star")
        bad["vessel_type"] = "Round"

        response = await client.post(URL, json=bad, headers=auth_headers(app))

        assert response.status_code == 422

    async def test_star_geometry_is_conditional_until_rendered(
        self, client: AsyncClient, app: FastAPI
    ) -> None:
        await client.post(URL, json=payload("star"), headers=auth_headers(app))

        body = (await client.get(GET_GEOMETRY_URL)).json()

        assert body["source"] == "catalog"
        assert "Star" in body["problem"]
        assert await bunker_status(client) == "problem"

    async def test_round_geometry_from_mbr(self, client: AsyncClient, app: FastAPI) -> None:
        """Шаг 7а: круг рисуется в 3D — геометрия из MBR, без плашки «условная»."""
        await client.post(URL, json=payload("round"), headers=auth_headers(app))

        body = (await client.get(GET_GEOMETRY_URL)).json()

        assert body["source"] == "mbr"
        assert body["shape"]["type"] == "tiered_round"
        assert body["shape"]["middle_diameter_m"] == pytest.approx(2.4)
        assert "problem" not in body
        assert len(body["beams"]) == 64
        assert await bunker_status(client) == "ok"

    async def test_rectangular_to_round_event_and_back_ok(
        self, client: AsyncClient, app: FastAPI
    ) -> None:
        await client.post(URL, json=payload("umb01"), headers=auth_headers(app))
        assert await bunker_status(client) == "ok"

        await client.post(URL, json=payload("round"), headers=auth_headers(app))
        events = (await client.get(EVENTS_URL)).json()
        assert events[0]["type"] == "geometry_changed"
        changes = {c["field"] for c in events[0]["payload"]["changes"]}
        assert {"vessel_type", "dimensions.middle_x", "dimensions.middle_diameter"} <= changes

        await client.post(URL, json=payload("umb01"), headers=auth_headers(app))
        assert await bunker_status(client) == "ok"
        assert (await client.get(GET_GEOMETRY_URL)).json()["source"] == "mbr"

    async def test_broken_stored_geometry_does_not_break_ingest(
        self, client: AsyncClient, app: FastAPI
    ) -> None:
        await client.post(URL, json=payload("umb01"), headers=auth_headers(app))
        container: Container = app.state.container
        async with container.engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE geometries SET mbr = jsonb_set(mbr, '{vessel_type}', '\"Cone\"') "
                    "WHERE bunker_id = 'bunker-1'"
                )
            )

        response = await client.post(URL, json=payload("round"), headers=auth_headers(app))

        assert response.status_code == 200
        assert response.json() == {"changed": True}
        events = (await client.get(EVENTS_URL)).json()
        assert events[0]["type"] == "geometry_changed"
        assert events[0]["payload"] == {"changes": [], "beams_changed": 0}
