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

    async def get_mbr_received_at(self, bunker_id: str) -> datetime | None:
        """Время получения геометрии от edgepc; None, если её ещё не было."""
        ...
