"""DTO выдачи фронту.

Отступления от сырого ingest:
- списочная /measurements не отдаёт beams (защита от лагов фронта);
- limit жёстко ограничен сервером (clamp в QueryService).
"""

from datetime import datetime
from typing import Annotated, Any, Literal, Self

import pydantic


class BunkerOut(pydantic.BaseModel):
    id: str
    name: str
    online: bool
    # Идентификатор геометрии ('geom-bunker-1'); выводится из id,
    # потому что в БД геометрия ключуется самим бункером.
    geometry_id: str
    # 'ok' — есть принятая геометрия; 'catalog' — используется справочная;
    # 'problem' — геометрия помечена недостоверной.
    geometry_status: Literal["ok", "catalog", "problem"]


class GeometryBeamOut(pydantic.BaseModel):
    beam_name: str
    axis: str
    position: int
    x: float
    y: float
    z: float
    dir_x: float | None = None
    dir_y: float | None = None
    dir_z: float | None = None
    min_height: float | None = None


class GeometryOut(pydantic.BaseModel):
    bunker_id: str
    source: Literal["mbr", "catalog"]
    shape: dict[str, Any]
    sensor: dict[str, Any]
    beams: list[GeometryBeamOut]
    # Причина, по которой геометрия признана недостоверной; None — проблемы нет.
    problem: str | None = None


class BeamReadingOut(pydantic.BaseModel):
    beam_name: str
    height: float | None = None
    status: str = ""


class MeasurementOut(pydantic.BaseModel):
    """Списочное представление: beams не отдаётся вовсе (риск лагов фронта)."""

    id: int
    ts: datetime
    avg_level: float | None = None
    min_level: float | None = None
    max_level: float | None = None
    volume: float | None = None
    mass: float | None = None
    sensor_status: int | None = None


class SurfaceOut(pydantic.BaseModel):
    """Сетка поверхности руды: z[j][i] — высота в узле (x[i], y[j])."""

    grid: Literal["rect"] = "rect"
    nx: int
    ny: int
    x: list[float]
    y: list[float]
    z: list[list[float]]
    min: float
    max: float


class PolarSurfaceOut(pydantic.BaseModel):
    """Полярная сетка поверхности руды: z[j][i] — высота в узле кольца j, угла i."""

    grid: Literal["polar"] = "polar"
    n_angle: int
    n_ring: int
    angle_deg: list[float]
    radius_m: list[float]
    z: list[list[float]]
    min: float
    max: float


class LatestMeasurementOut(MeasurementOut):
    """Детальное представление /latest: измерение вместе с 64 лучами."""

    beams: list[BeamReadingOut]
    surface: (
        Annotated[SurfaceOut | PolarSurfaceOut, pydantic.Field(discriminator="grid")] | None
    ) = None
    # Время последнего изменения геометрии в ISO-8601 UTC;
    # None — геометрия из каталога и проблем с ней не было.
    geometry_version: str | None = None


class MeasurementsPageOut(pydantic.BaseModel):
    total: int
    limit: int
    offset: int
    items: list[MeasurementOut]


class SeriesPointOut(pydantic.BaseModel):
    ts: datetime
    avg_level: float | None = None
    min_level: float | None = None
    max_level: float | None = None
    mass: float | None = None
    volume: float | None = None
    sensor_status: int | None = None


class FaultIntervalOut(pydantic.BaseModel):
    """Интервал сбоя датчика: время первого и последнего сбойного замера, код, число замеров."""

    start: datetime
    end: datetime
    sensor_status: int
    samples: int


class StatsOut(pydantic.BaseModel):
    period: str
    min_level: float | None = None
    max_level: float | None = None
    avg_level: float | None = None
    series: list[SeriesPointOut]
    faults: list[FaultIntervalOut] = pydantic.Field(default_factory=list)


class AxisZoneOut(pydantic.BaseModel):
    axis: str
    severity: str
    score: float
    deviation_m: float
    affected_positions: list[int] = pydantic.Field(default_factory=list)


class BuildupOut(pydantic.BaseModel):
    bunker_id: str
    ts: datetime
    threshold_m: float
    algorithm_version: str
    zones: list[AxisZoneOut]


class EdgePcOut(pydantic.BaseModel):
    node_id: str
    online: bool
    last_pulse: datetime | None = None
    cpu: float | None = None
    ram: float | None = None
    disk: float | None = None


class EdgeHealthOut(pydantic.BaseModel):
    edge_pcs: list[EdgePcOut]


class GeometryFieldChangeOut(pydantic.BaseModel):
    field: str
    # None — поля нет в этой версии (сменилась форма сосуда).
    old: float | str | None
    new: float | str | None


class GeometryChangedOut(pydantic.BaseModel):
    changes: list[GeometryFieldChangeOut]
    beams_changed: int


class GeometryUnsupportedOut(pydantic.BaseModel):
    reason: str
    had_geometry: bool


_EVENT_PAYLOADS: dict[str, type[GeometryChangedOut] | type[GeometryUnsupportedOut]] = {
    "geometry_changed": GeometryChangedOut,
    "geometry_unsupported": GeometryUnsupportedOut,
}


class BunkerEventOut(pydantic.BaseModel):
    id: int
    ts: datetime
    type: Literal["geometry_changed", "geometry_unsupported"]
    payload: GeometryChangedOut | GeometryUnsupportedOut

    @pydantic.model_validator(mode="after")
    def payload_matches_type(self) -> Self:
        expected = _EVENT_PAYLOADS[self.type]
        if type(self.payload) is not expected:
            raise ValueError(f"{self.type} expects {expected.__name__}")
        return self
