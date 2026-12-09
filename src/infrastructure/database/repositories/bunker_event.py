"""SqlBunkerEventRepository: чтение журнала событий бункера, новые сверху."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.domain.entities.bunker_event import BunkerEvent
from src.domain.ports.bunker_event_repository import BunkerEventRepository

_LIST_EVENTS = text("""
    SELECT id, ts, type, payload
    FROM bunker_events
    WHERE bunker_id = :bunker_id
    ORDER BY ts DESC, id DESC
    LIMIT :limit
""")


class SqlBunkerEventRepository(BunkerEventRepository):
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def list_events(self, bunker_id: str, *, limit: int) -> list[BunkerEvent]:
        async with self._sessions() as session:
            rows = await session.execute(
                _LIST_EVENTS,
                {"bunker_id": bunker_id, "limit": limit},
            )
            return [
                BunkerEvent(
                    id=row.id,
                    ts=row.ts,
                    type=row.type,
                    payload=row.payload,
                )
                for row in rows
            ]
