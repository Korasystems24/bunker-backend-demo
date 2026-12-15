"""Value object: интервал сбоя датчика (подряд идущие замеры с одним кодом sensor_status >= 1)."""

import pydantic

from src.domain.value_objects.types import Timestamp


class FaultInterval(pydantic.BaseModel):
    """Точные границы — время первого и последнего сбойного замера интервала.

    Интервал обрывают смена кода или нормальные замеры дольше минуты. Пропуск телеметрии
    (замеров нет совсем) интервал не обрывает: о состоянии датчика в это время ничего не
    известно, а сбой до и после один и тот же.
    """

    model_config = pydantic.ConfigDict(frozen=True)

    start: Timestamp
    end: Timestamp
    sensor_status: int
    samples: int
