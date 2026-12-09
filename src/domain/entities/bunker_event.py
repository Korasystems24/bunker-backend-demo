"""Сущность: событие бункера из журнала (изменения настроек и состояния)."""

from datetime import datetime
from typing import Any

import pydantic


class BunkerEvent(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(frozen=True)

    id: int
    ts: datetime
    type: str
    payload: dict[str, Any]
