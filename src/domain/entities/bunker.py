"""Сущность: бункер (справочник + вычисленный признак online)."""

from typing import Literal

import pydantic


class Bunker(pydantic.BaseModel):
    """online — производственная характеристика узла edge, а не свойство бункера;

    считается репозиторием по свежести last_seen_at (dead-man).
    geometry_status — достоверность геометрии: 'ok' (есть принятая геометрия),
    'catalog' (принятой геометрии нет, используется справочная),
    'problem' (геометрия помечена недостоверной).
    """

    model_config = pydantic.ConfigDict(frozen=True)

    id: str
    name: str
    online: bool
    geometry_status: Literal["ok", "catalog", "problem"] = "catalog"
