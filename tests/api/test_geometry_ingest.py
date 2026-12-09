"""POST /api/v1/geometry (геометрия из MBR от edgepc) и её выдача в /geometry.

Решение человека 06.12.2026 (edge-agent, docs/plans/mbr-surface-rendering.md,
шаг 4): геометрия — отдельный запрос, ошибка в ней не трогает телеметрию.
"""

import copy
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from src.config.settings import GeometrySettings, Settings
from src.main import create_app
from tests.conftest import auth_headers, load_fixture

if TYPE_CHECKING:
    from src.bootstrap import Container

URL = "/api/v1/geometry"
GEOMETRY_URL = "/api/v1/bunkers/bunker-1/geometry"


def mbr_payload() -> dict[str, Any]:
    return load_fixture("geometry-mbr-umb01.json")


async def scalar(app: FastAPI, sql: str) -> object:
    container: Container = app.state.container
    async with container.engine.begin() as conn:
        return await conn.scalar(text(sql))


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


class TestAuth:
    async def test_missing_token_401(self, client: AsyncClient) -> None:
        response = await client.post(URL, json=mbr_payload())

        assert response.status_code == 401

    async def test_wrong_token_403(self, client: AsyncClient) -> None:
        response = await client.post(
            URL, json=mbr_payload(), headers={"Authorization": "Bearer wrong-token"}
        )

        assert response.status_code == 403


class TestIngest:
    async def test_first_post_stores_and_creates_bunker(
        self, client: AsyncClient, app: FastAPI
    ) -> None:
        response = await client.post(URL, json=mbr_payload(), headers=auth_headers(app))

        assert response.status_code == 200
        assert response.json() == {"changed": True}
        assert await scalar(app, "SELECT count(*) FROM bunkers WHERE id = 'bunker-1'") == 1
        assert await scalar(
            app, "SELECT mbr IS NOT NULL AND mbr_received_at IS NOT NULL "
            "FROM geometries WHERE bunker_id = 'bunker-1'"
        ) is True

    async def test_same_geometry_again_is_unchanged(
        self, client: AsyncClient, app: FastAPI
    ) -> None:
        await client.post(URL, json=mbr_payload(), headers=auth_headers(app))
        first_at = await scalar(
            app, "SELECT mbr_received_at FROM geometries WHERE bunker_id = 'bunker-1'"
        )

        response = await client.post(URL, json=mbr_payload(), headers=auth_headers(app))

        assert response.json() == {"changed": False}
        assert await scalar(
            app, "SELECT mbr_received_at FROM geometries WHERE bunker_id = 'bunker-1'"
        ) == first_at

    async def test_changed_geometry_is_stored(self, client: AsyncClient, app: FastAPI) -> None:
        await client.post(URL, json=mbr_payload(), headers=auth_headers(app))
        changed = mbr_payload()
        changed["sensor"]["gamma"] = -40.0

        response = await client.post(URL, json=changed, headers=auth_headers(app))

        assert response.json() == {"changed": True}
        stored = await scalar(
            app, "SELECT mbr->'sensor'->>'gamma' FROM geometries WHERE bunker_id = 'bunker-1'"
        )
        assert float(str(stored)) == -40.0

    async def test_telemetry_still_accepted_after_geometry(
        self, client: AsyncClient, app: FastAPI
    ) -> None:
        await client.post(URL, json=mbr_payload(), headers=auth_headers(app))

        response = await client.post(
            "/api/v1/telemetry",
            json=load_fixture("telemetry-valid.json"),
            headers=auth_headers(app),
        )

        assert response.status_code == 200


def _drop_beam(payload: dict[str, Any]) -> None:
    payload["beams"].pop()


def _duplicate_index(payload: dict[str, Any]) -> None:
    payload["beams"][1]["index"] = 1


def _index_out_of_range(payload: dict[str, Any]) -> None:
    payload["beams"][63]["index"] = 65


def _cylindrical(payload: dict[str, Any]) -> None:
    payload["vessel_type"] = "Cylindrical"


def _no_srp(payload: dict[str, Any]) -> None:
    del payload["sensor"]["srp"]


def _null_srp(payload: dict[str, Any]) -> None:
    payload["sensor"]["srp"] = None


def _extra_field(payload: dict[str, Any]) -> None:
    payload["dimensions"]["volume"] = 1.0


def _string_number(payload: dict[str, Any]) -> None:
    payload["beams"][0]["alfa"] = "NaN"


def _zero_width(payload: dict[str, Any]) -> None:
    payload["dimensions"]["top_x"] = 0


class TestValidation:
    @pytest.mark.parametrize(
        "spoil",
        [
            _drop_beam,
            _duplicate_index,
            _index_out_of_range,
            _cylindrical,
            _no_srp,
            _null_srp,
            _extra_field,
            _string_number,
            _zero_width,
        ],
    )
    async def test_bad_geometry_422_and_nothing_stored(
        self, client: AsyncClient, app: FastAPI, spoil: Any
    ) -> None:
        payload = copy.deepcopy(mbr_payload())
        spoil(payload)

        response = await client.post(URL, json=payload, headers=auth_headers(app))

        assert response.status_code == 422
        assert await scalar(app, "SELECT count(*) FROM geometries WHERE mbr IS NOT NULL") == 0


class TestGeometryOutput:
    async def test_mbr_geometry_served(self, client: AsyncClient, app: FastAPI) -> None:
        await client.post(URL, json=mbr_payload(), headers=auth_headers(app))

        response = await client.get(GEOMETRY_URL)

        assert response.status_code == 200
        body = response.json()
        assert body["source"] == "mbr"
        assert body["shape"]["top_height_m"] == 2.0
        assert body["shape"]["bottom_x_m"] == 1.8
        assert body["shape"]["vessel_height_m"] == 3.4  # из каталога
        sensor = body["sensor"]
        assert (sensor["x"], sensor["y"], sensor["z"]) == (1.2, -1.19712, 3.2)
        assert sensor["gamma"] == -45.0
        assert sensor["tilt_x_deg"] == pytest.approx(-19.517, abs=0.01)
        beams = {beam["beam_name"]: beam for beam in body["beams"]}
        assert len(beams) == 64
        d4 = beams["D4"]
        assert (d4["x"], d4["y"], d4["z"]) == pytest.approx((0.085, 1.2, 0.281), abs=0.005)
        assert d4["dir_z"] == pytest.approx(-0.741216753, abs=1e-6)
        assert "min_height" in d4

    async def test_etag_changes_with_geometry(self, client: AsyncClient, app: FastAPI) -> None:
        await client.post(URL, json=mbr_payload(), headers=auth_headers(app))
        first = (await client.get(GEOMETRY_URL)).headers["etag"]
        changed = mbr_payload()
        changed["sensor"]["gamma"] = -40.0
        await client.post(URL, json=changed, headers=auth_headers(app))

        second = (await client.get(GEOMETRY_URL)).headers["etag"]

        assert first != second

    async def test_without_mbr_catalog_geometry_as_before(
        self, client: AsyncClient, app: FastAPI
    ) -> None:
        await client.post(
            "/api/v1/telemetry",
            json=load_fixture("telemetry-valid.json"),
            headers=auth_headers(app),
        )

        body = (await client.get(GEOMETRY_URL)).json()

        assert body["source"] == "catalog"
        # В ответе каталога нет полей MBR (не null, а отсутствуют).
        assert set(body["sensor"]) == {"x", "y", "z", "tilt_x_deg", "tilt_y_deg"}
        assert set(body["beams"][0]) == {"beam_name", "axis", "position", "x", "y", "z"}


@pytest_asyncio.fixture
async def corrected_client() -> AsyncIterator[tuple[FastAPI, AsyncClient]]:
    settings = Settings(geometry=GeometrySettings(pose_correction_deg={"bunker-1": 90.0}))
    application = create_app(settings)
    async with (
        LifespanManager(application),
        AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as ac,
    ):
        container: Container = application.state.container
        async with container.engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE measurements, beam_readings, buildup_zones, edge_events, "
                    "ingest_ledger, edge_nodes, alerts, bunker_events, geometries, bunkers CASCADE"
                )
            )
        yield application, ac


class TestPoseCorrectionSetting:
    async def test_correction_applied_on_output_not_stored(
        self, corrected_client: tuple[FastAPI, AsyncClient]
    ) -> None:
        app, client = corrected_client
        await client.post(URL, json=mbr_payload(), headers=auth_headers(app))

        sensor = (await client.get(GEOMETRY_URL)).json()["sensor"]

        assert sensor["x"] == pytest.approx(1.19712, abs=1e-6)
        assert sensor["y"] == pytest.approx(1.2, abs=1e-6)
        assert sensor["gamma"] == pytest.approx(45.0)
        stored = await scalar(
            app, "SELECT mbr->'sensor'->>'gamma' FROM geometries WHERE bunker_id = 'bunker-1'"
        )
        assert float(str(stored)) == -45.0



LATEST_URL = "/api/v1/bunkers/bunker-1/measurements/latest"


async def latest_geometry_version(client: AsyncClient) -> object:
    response = await client.get(LATEST_URL)
    assert response.status_code == 200
    return response.json()["geometry_version"]


class TestGeometryVersionInLatest:
    """Фронтенд перезапрашивает /geometry, когда меняется geometry_version."""

    async def _post_telemetry(self, client: AsyncClient, app: FastAPI) -> None:
        response = await client.post(
            "/api/v1/telemetry",
            json=load_fixture("telemetry-valid.json"),
            headers=auth_headers(app),
        )
        assert response.status_code == 200

    async def test_catalog_geometry_has_no_version(
        self, client: AsyncClient, app: FastAPI
    ) -> None:
        await self._post_telemetry(client, app)

        assert await latest_geometry_version(client) is None

    async def test_version_after_geometry(self, client: AsyncClient, app: FastAPI) -> None:
        await self._post_telemetry(client, app)
        await client.post(URL, json=mbr_payload(), headers=auth_headers(app))

        version = await latest_geometry_version(client)

        assert isinstance(version, str)
        assert version.endswith("+00:00")

    async def test_same_geometry_keeps_version(self, client: AsyncClient, app: FastAPI) -> None:
        await self._post_telemetry(client, app)
        await client.post(URL, json=mbr_payload(), headers=auth_headers(app))
        first = await latest_geometry_version(client)

        await client.post(URL, json=mbr_payload(), headers=auth_headers(app))

        assert await latest_geometry_version(client) == first

    async def test_changed_geometry_changes_version(
        self, client: AsyncClient, app: FastAPI
    ) -> None:
        await self._post_telemetry(client, app)
        await client.post(URL, json=mbr_payload(), headers=auth_headers(app))
        first = await latest_geometry_version(client)

        changed = mbr_payload()
        changed["sensor"]["gamma"] = -40.0
        await client.post(URL, json=changed, headers=auth_headers(app))
        second = await latest_geometry_version(client)

        assert first is not None
        assert second is not None
        assert second != first
