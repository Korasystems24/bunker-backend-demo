"""QueryService: read-контур CQRS-lite — сценарии выдачи данных фронту.

beams отдаются только в /latest, limit жёстко ограничен, графики строятся
только из серверных бакетов stats (continuous aggregate measurements_hourly).
"""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta

from src.domain.entities.bunker import Bunker
from src.domain.entities.bunker_event import BunkerEvent
from src.domain.entities.edge_node_state import EdgeNodeState
from src.domain.entities.geometry import Geometry, GeometryShape
from src.domain.entities.measurement import Measurement
from src.domain.exceptions import (
    BunkerNotFoundError,
    MeasurementsNotFoundError,
    NoDataNotFoundError,
)
from src.domain.geometry.from_mbr import geometry_from_mbr
from src.domain.geometry.pose import apply_pose_correction
from src.domain.geometry.surface import PolarSurface, Surface, build_surface
from src.domain.ports.bunker_event_repository import BunkerEventRepository
from src.domain.ports.bunker_repository import BunkerRepository
from src.domain.ports.catalog_provider import CatalogProvider
from src.domain.ports.health_repository import HealthRepository
from src.domain.ports.measurement_repository import MeasurementRepository
from src.domain.value_objects.beam_reading import BeamReading
from src.domain.value_objects.buildup_snapshot import BuildupSnapshot
from src.domain.value_objects.stats_snapshot import StatsSnapshot

# Защита фронта от лагов: жёсткий потолок страницы списка.
MAX_PAGE_LIMIT = 100

# Горизонт назад. Размер бакета для всех периодов — 1 час (cagg).
_PERIOD_HORIZON: dict[str, timedelta] = {
    "day": timedelta(hours=24),
    "week": timedelta(days=7),
    "month": timedelta(days=30),
}


class QueryService:
    def __init__(
        self,
        measurements: MeasurementRepository,
        bunkers: BunkerRepository,
        events: BunkerEventRepository,
        health: HealthRepository,
        catalog: CatalogProvider,
        pose_correction_deg: Mapping[str, float],
        *,
        edge_stale_after_sec: int,
        buildup_threshold_m: float,
        surface_grid_size: int,
        surface_sigma_m: float,
    ) -> None:
        self._measurements = measurements
        self._bunkers = bunkers
        self._events = events
        self._health = health
        self._catalog = catalog
        self._pose_correction_deg = pose_correction_deg
        self._edge_stale_after_sec = edge_stale_after_sec
        self._deviation_threshold_m = buildup_threshold_m
        self._surface_grid_size = surface_grid_size
        self._surface_sigma_m = surface_sigma_m

    async def list_bunkers(self) -> list[Bunker]:
        return await self._bunkers.list_bunkers(
            stale_after_seconds=self._edge_stale_after_sec,
        )

    async def get_geometry(self, bunker_id: str) -> Geometry:
        problem = await self._bunkers.get_geometry_problem(bunker_id)
        mbr = await self._bunkers.get_mbr_geometry(bunker_id)
        if mbr is not None and mbr.vessel_type in ("Rectangular", "Round"):
            template_shape = self._catalog.geometry_for(bunker_id).shape
            if not isinstance(template_shape, GeometryShape):
                raise ValueError("catalog shape must be tiered_rect")
            geometry = geometry_from_mbr(
                bunker_id,
                apply_pose_correction(mbr, self._pose_correction_deg.get(bunker_id, 0.0)),
                template_shape,
            )
            return geometry.model_copy(update={"problem": problem})
        if mbr is not None and problem is None:
            problem = f"форма сосуда {mbr.vessel_type} пока не отображается в 3D"
        geometry = await self._bunkers.get_geometry(bunker_id)
        if geometry is None:
            raise BunkerNotFoundError()
        return geometry.model_copy(update={"problem": problem})

    async def get_geometry_version(self, bunker_id: str) -> str | None:
        """Версия геометрии — самое позднее из времени её получения
        и времени последней смены признака проблемы, в ISO-8601 UTC.

        None, если геометрия ещё не приходила и используется каталожная.
        """
        received_at, problem_at = await self._bunkers.get_geometry_timestamps(bunker_id)
        timestamps = [stamp for stamp in (received_at, problem_at) if stamp is not None]
        if not timestamps:
            return None
        return max(timestamps).astimezone(UTC).isoformat()

    async def get_surface(
        self, bunker_id: str, beams: Sequence[BeamReading]
    ) -> Surface | PolarSurface | None:
        """Поверхность руды по лучам кадра; только для геометрии из MBR."""
        geometry = await self.get_geometry(bunker_id)
        if geometry.source != "mbr":
            return None
        return build_surface(
            geometry,
            beams,
            grid_size=self._surface_grid_size,
            sigma=self._surface_sigma_m,
        )

    async def get_latest_measurement(self, bunker_id: str) -> tuple[Measurement, list[BeamReading]]:
        await self._ensure_bunker(bunker_id)
        latest = await self._measurements.get_latest_with_beams(bunker_id)
        if latest is None:
            raise MeasurementsNotFoundError()
        return latest

    async def get_measurements_page(
        self,
        bunker_id: str,
        *,
        frm: datetime | None,
        to: datetime | None,
        limit: int,
        offset: int,
    ) -> tuple[int, list[Measurement]]:
        """Возвращает (total, items); beams в списке не отдаём никогда."""
        await self._ensure_bunker(bunker_id)
        clamped_limit = min(limit, MAX_PAGE_LIMIT)
        total = await self._measurements.count_range(bunker_id, frm=frm, to=to)
        if total == 0:
            return 0, []
        items = await self._measurements.get_range(
            bunker_id,
            frm=frm,
            to=to,
            limit=clamped_limit,
            offset=offset,
        )
        return total, items

    async def get_stats(self, bunker_id: str, period: str) -> StatsSnapshot:
        """Часовые бакеты за период; пустой период — 404, без подстановки старых точек."""
        horizon = _PERIOD_HORIZON[period]
        await self._ensure_bunker(bunker_id)

        frm = datetime.now(UTC) - horizon
        stats = await self._measurements.get_stats(bunker_id, frm=frm)
        if stats is None:
            raise NoDataNotFoundError()
        return stats

    async def list_edge_nodes(self) -> list[EdgeNodeState]:
        return await self._health.list_states(
            stale_after_seconds=self._edge_stale_after_sec,
        )

    async def get_buildup(self, bunker_id: str) -> BuildupSnapshot:
        """Последние зоны из buildup_zones (посчитаны на ингесте)."""
        await self._ensure_bunker(bunker_id)
        snapshot = await self._measurements.get_latest_buildup(bunker_id)
        if snapshot is None:
            raise NoDataNotFoundError()
        return snapshot

    async def list_events(self, bunker_id: str, *, limit: int) -> list[BunkerEvent]:
        """Журнал событий бункера, новые сверху."""
        await self._ensure_bunker(bunker_id)
        return await self._events.list_events(bunker_id, limit=limit)

    @property
    def buildup_threshold_m(self) -> float:
        return self._deviation_threshold_m

    async def _ensure_bunker(self, bunker_id: str) -> None:
        if not await self._bunkers.exists(bunker_id):
            raise BunkerNotFoundError()
