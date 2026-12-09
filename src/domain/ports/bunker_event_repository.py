"""Порт журнала событий бункера (read-сторона Query API)."""

from typing import Protocol

from src.domain.entities.bunker_event import BunkerEvent


class BunkerEventRepository(Protocol):
    async def list_events(self, bunker_id: str, *, limit: int) -> list[BunkerEvent]:
        """События бункера, новые сверху."""
        ...
