"""Value object: результат агрегации stats за период (серия + общие экстремумы)."""

import pydantic

from src.domain.value_objects.fault_interval import FaultInterval
from src.domain.value_objects.series_point import SeriesPoint


class StatsSnapshot(pydantic.BaseModel):
    """Общие min/max/avg считаются по avg_level сырых измерений периода,
    а не по бакетам серии. Нулевые avg_level (сбой радара) в расчёт не входят.
    faults — интервалы сбоев датчика за период с точным временем, по возрастанию начала.
    """

    model_config = pydantic.ConfigDict(frozen=True)

    min_level: float | None = None
    max_level: float | None = None
    avg_level: float | None = None
    series: list[SeriesPoint] = pydantic.Field(default_factory=list)
    faults: list[FaultInterval] = pydantic.Field(default_factory=list)
