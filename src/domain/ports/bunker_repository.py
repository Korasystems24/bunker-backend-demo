"""Порт справочника бункеров и их геометрии (read-сторона Query API)."""

from datetime import datetime
from typing import Protocol

from src.domain.entities.bunker import Bunker
from src.domain.entities.geometry import Geometry
from src.domain.geometry.mbr_geometry import MbrGeometry


class BunkerRepository(Protocol):
    async def list_bunkers(self, *, stale_after_seconds: int) -> list[Bunker]:
        """Список бункеров с признаком online (свежесть касания узла edge)."""
        ...

    async def exists(self, bunker_id: str) -> bool:
        """Есть ли бункер в справочнике."""
        ...

    async def get_geometry(self, bunker_id: str) -> Geometry | None:
        """Геометрия из справочника."""
        ...

    async def get_mbr_geometry(self, bunker_id: str) -> MbrGeometry | None:
        """Сырые настройки MBR бункера, если edgepc их уже прислал."""
        ...

    async def get_geometry_timestamps(
        self, bunker_id: str
    ) -> tuple[datetime | None, datetime | None]:
        """Время получения геометрии и время последней смены признака проблемы."""
        ...

    async def get_geometry_problem(self, bunker_id: str) -> str | None:
        """Текущая причина недостоверной геометрии; None — проблемы нет."""
        ...
