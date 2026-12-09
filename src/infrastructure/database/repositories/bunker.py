"""SqlBunkerRepository: справочник бункеров + геометрия.

Справочные таблицы — мир ORM; join со свежестью edge_nodes делается raw SQL,
поскольку edge_nodes не имеет ORM-модели (телеметрия — raw-SQL мир).
online в выдаче — по last_seen_at; status/alerts ведёт SilenceMonitor.
"""

import json
from datetime import datetime
from typing import Any

import pydantic
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.domain.entities.bunker import Bunker
from src.domain.entities.geometry import Geometry
from src.domain.geometry.geometry_diff import geometry_diff
from src.domain.geometry.mbr_geometry import MbrGeometry
from src.domain.ports.bunker_repository import BunkerRepository
from src.domain.ports.catalog_provider import CatalogProvider
from src.infrastructure.database.models.reference import BunkerModel, GeometryModel

_EXISTS = text("SELECT EXISTS (SELECT 1 FROM bunkers WHERE id = :id)")

_INSERT_GEOMETRY_EVENT = text("""
    INSERT INTO bunker_events (bunker_id, type, payload)
    VALUES (:bunker_id, 'geometry_changed', CAST(:payload AS jsonb))
""")

_INSERT_GEOMETRY_UNSUPPORTED_EVENT = text("""
    INSERT INTO bunker_events (bunker_id, type, payload)
    VALUES (:bunker_id, 'geometry_unsupported', CAST(:payload AS jsonb))
""")

_LIST_BUNKERS = text("""
    SELECT b.id,
           b.name,
           (n.last_seen_at IS NOT NULL
            AND n.last_seen_at >= now() - make_interval(secs => :stale)) AS online,
           CASE
               WHEN g.mbr_problem IS NOT NULL
                    OR (g.mbr IS NOT NULL
                        AND COALESCE(g.mbr ->> 'vessel_type', '')
                            NOT IN ('Rectangular', 'Round'))
                   THEN 'problem'
               WHEN g.mbr IS NULL THEN 'catalog'
               ELSE 'ok'
           END AS geometry_status
    FROM bunkers b
    LEFT JOIN edge_nodes n ON n.bunker_id = b.id
    LEFT JOIN geometries g ON g.bunker_id = b.id
    ORDER BY b.id
""")


class SqlBunkerRepository(BunkerRepository):
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        catalog: CatalogProvider,
    ) -> None:
        self._sessions = sessions
        self._catalog = catalog

    async def exists(self, bunker_id: str) -> bool:
        async with self._sessions() as session:
            value = await session.scalar(_EXISTS, {"id": bunker_id})
            return bool(value)

    async def ensure_in_session(self, session: AsyncSession, bunker_id: str) -> None:
        geometry = self._catalog.geometry_for(bunker_id)
        await session.execute(
            pg_insert(BunkerModel)
            .values(id=bunker_id, name=bunker_id)
            .on_conflict_do_nothing(index_elements=[BunkerModel.id])
        )
        await session.execute(
            pg_insert(GeometryModel)
            .values(
                bunker_id=bunker_id,
                shape=geometry.shape.model_dump(mode="json"),
                sensor=geometry.sensor.model_dump(mode="json"),
                beams=[beam.model_dump(mode="json") for beam in geometry.beams],
            )
            .on_conflict_do_nothing(index_elements=[GeometryModel.bunker_id])
        )

    async def list_bunkers(self, *, stale_after_seconds: int) -> list[Bunker]:
        async with self._sessions() as session:
            rows = await session.execute(_LIST_BUNKERS, {"stale": stale_after_seconds})
            return [
                Bunker(
                    id=r.id,
                    name=r.name,
                    online=bool(r.online),
                    geometry_status=r.geometry_status,
                )
                for r in rows
            ]

    async def get_geometry(self, bunker_id: str) -> Geometry | None:
        async with self._sessions() as session:
            model = await session.get(GeometryModel, bunker_id)
            if model is None:
                return None
            return Geometry.model_validate(
                {
                    "bunker_id": model.bunker_id,
                    "shape": model.shape,
                    "sensor": model.sensor,
                    "beams": model.beams,
                }
            )

    async def get_mbr_geometry(self, bunker_id: str) -> MbrGeometry | None:
        async with self._sessions() as session:
            model = await session.get(GeometryModel, bunker_id)
            if model is None or model.mbr is None:
                return None
            return MbrGeometry.model_validate(model.mbr)

    async def get_geometry_timestamps(
        self, bunker_id: str
    ) -> tuple[datetime | None, datetime | None]:
        async with self._sessions() as session:
            model = await session.get(GeometryModel, bunker_id)
            if model is None:
                return None, None
            return model.mbr_received_at, model.mbr_problem_at

    async def get_geometry_problem(self, bunker_id: str) -> str | None:
        async with self._sessions() as session:
            model = await session.get(GeometryModel, bunker_id)
            if model is None:
                return None
            return model.mbr_problem

    async def save_mbr_geometry_in_session(
        self,
        session: AsyncSession,
        bunker_id: str,
        mbr: MbrGeometry,
    ) -> bool:
        # После ensure строка geometries для бункера точно существует.
        await self.ensure_in_session(session, bunker_id)
        current, problem = (
            await session.execute(
                select(GeometryModel.mbr, GeometryModel.mbr_problem)
                .where(GeometryModel.bunker_id == bunker_id)
                .with_for_update()
            )
        ).one()
        payload = mbr.model_dump(mode="json")
        if current == payload:
            # Геометрия та же, но признак проблемы ещё висит — снимаем его:
            # достоверность изменилась, значит версия геометрии тоже.
            if problem is not None:
                await session.execute(
                    update(GeometryModel)
                    .where(GeometryModel.bunker_id == bunker_id)
                    .values(
                        mbr_problem=None,
                        mbr_problem_at=func.now(),
                        updated_at=func.now(),
                    )
                )
            return False
        if current is not None:
            diff: dict[str, Any]
            try:
                previous = MbrGeometry.model_validate(current)
            except pydantic.ValidationError:
                diff = {"changes": [], "beams_changed": 0}
            else:
                diff = geometry_diff(previous, mbr)
            await session.execute(
                _INSERT_GEOMETRY_EVENT,
                {"bunker_id": bunker_id, "payload": json.dumps(diff)},
            )
        statement = update(GeometryModel).where(GeometryModel.bunker_id == bunker_id)
        if problem is None:
            statement = statement.values(
                mbr=payload,
                mbr_received_at=func.now(),
                updated_at=func.now(),
            )
        else:
            statement = statement.values(
                mbr=payload,
                mbr_received_at=func.now(),
                mbr_problem=None,
                mbr_problem_at=func.now(),
                updated_at=func.now(),
            )
        await session.execute(statement)
        return True

    async def save_geometry_problem_in_session(
        self,
        session: AsyncSession,
        bunker_id: str,
        reason: str,
    ) -> bool:
        # После ensure строка geometries для бункера точно существует.
        await self.ensure_in_session(session, bunker_id)
        current, problem = (
            await session.execute(
                select(GeometryModel.mbr, GeometryModel.mbr_problem)
                .where(GeometryModel.bunker_id == bunker_id)
                .with_for_update()
            )
        ).one()
        if problem == reason:
            return False
        payload = {"reason": reason, "had_geometry": current is not None}
        await session.execute(
            _INSERT_GEOMETRY_UNSUPPORTED_EVENT,
            {"bunker_id": bunker_id, "payload": json.dumps(payload)},
        )
        await session.execute(
            update(GeometryModel)
            .where(GeometryModel.bunker_id == bunker_id)
            .values(
                mbr_problem=reason,
                mbr_problem_at=func.now(),
                updated_at=func.now(),
            )
        )
        return True
