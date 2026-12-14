"""HTTP DTO приёма данных от edge; доменные модели здесь не переиспользуются."""

import uuid
from typing import Annotated, Literal, Self

import pydantic

from src.domain.constants import BEAM_COUNT
from src.domain.value_objects.beam_status import BeamStatus

BunkerId = Annotated[str, pydantic.Field(min_length=1, max_length=128)]
FiniteMeasurement = Annotated[float, pydantic.Field(ge=0, allow_inf_nan=False)]
FiniteNumber = Annotated[float, pydantic.Field(allow_inf_nan=False)]
NonNegativeNumber = Annotated[float, pydantic.Field(ge=0, allow_inf_nan=False)]
PositiveNumber = Annotated[float, pydantic.Field(gt=0, allow_inf_nan=False)]


class MbrDimensionsIn(pydantic.BaseModel):
    """Сечения сосуда (низ, середина, верх) и высоты его частей (метры).

    `*_height` — высоты нижней, средней и верхней частей, а не отметки сечений.
    """

    model_config = pydantic.ConfigDict(extra="forbid")

    bottom_height: NonNegativeNumber
    middle_height: NonNegativeNumber
    top_height: NonNegativeNumber
    bottom_x: PositiveNumber
    bottom_y: PositiveNumber
    middle_x: PositiveNumber
    middle_y: PositiveNumber
    top_x: PositiveNumber
    top_y: PositiveNumber

    @pydantic.model_validator(mode="after")
    def vessel_has_height(self) -> Self:
        # Высоты частей, а не отметки: высота сосуда — их сумма.
        if self.bottom_height + self.middle_height + self.top_height <= 0:
            raise ValueError("vessel height (bottom + middle + top) must be > 0")
        return self


class MbrRoundDimensionsIn(pydantic.BaseModel):
    """Круглые сечения (низ, середина, верх) и высоты частей (метры)."""

    model_config = pydantic.ConfigDict(extra="forbid")

    bottom_height: NonNegativeNumber
    middle_height: NonNegativeNumber
    top_height: NonNegativeNumber
    bottom_diameter: PositiveNumber
    middle_diameter: PositiveNumber
    top_diameter: PositiveNumber

    @pydantic.model_validator(mode="after")
    def vessel_has_height(self) -> Self:
        # Высоты частей, а не отметки: высота сосуда — их сумма.
        if self.bottom_height + self.middle_height + self.top_height <= 0:
            raise ValueError("vessel height (bottom + middle + top) must be > 0")
        return self


class MbrStarDimensionsIn(pydantic.BaseModel):
    """Размеры сосуда формы «звезда»: диаметр и высота (метры)."""

    model_config = pydantic.ConfigDict(extra="forbid")

    diameter: PositiveNumber
    height: PositiveNumber


class MbrPointIn(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")

    x: FiniteNumber
    y: FiniteNumber
    z: FiniteNumber


class MbrSensorIn(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")

    alfa: FiniteNumber
    beta: FiniteNumber
    gamma: FiniteNumber
    srp: MbrPointIn


class MbrBeamIn(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")

    index: int = pydantic.Field(ge=1, le=BEAM_COUNT)
    alfa: FiniteNumber
    beta: FiniteNumber
    min_height: FiniteNumber


class GeometryRequest(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")

    bunker_id: BunkerId
    vessel_type: Literal["Rectangular", "Round", "Star"]
    dimensions: MbrDimensionsIn | MbrRoundDimensionsIn | MbrStarDimensionsIn
    sensor: MbrSensorIn
    beams: Annotated[
        list[MbrBeamIn],
        pydantic.Field(min_length=BEAM_COUNT, max_length=BEAM_COUNT),
    ]

    @pydantic.model_validator(mode="after")
    def dimensions_match_type(self) -> Self:
        if self.vessel_type == "Rectangular":
            matches = isinstance(self.dimensions, MbrDimensionsIn)
        elif self.vessel_type == "Round":
            matches = isinstance(self.dimensions, MbrRoundDimensionsIn)
        else:
            matches = isinstance(self.dimensions, MbrStarDimensionsIn)
        if not matches:
            raise ValueError(f"dimensions do not match vessel type {self.vessel_type}")
        return self

    @pydantic.model_validator(mode="after")
    def beam_indices_are_unique(self) -> Self:
        indices = {beam.index for beam in self.beams}
        if len(indices) != BEAM_COUNT:
            raise ValueError("beam indices must be unique")
        return self


class GeometryProblemRequest(pydantic.BaseModel):
    """Сообщение edge, что геометрию бункера принять не удалось."""

    model_config = pydantic.ConfigDict(extra="forbid")

    bunker_id: BunkerId
    reason: Annotated[str, pydantic.Field(min_length=1, max_length=500)]


class GeometryAccepted(pydantic.BaseModel):
    changed: bool


class BeamIn(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")

    height: Annotated[float, pydantic.Field(allow_inf_nan=False)] | None
    raw_status: int | None
    status: tuple[BeamStatus, ...]


class TelemetryPacketIn(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")

    event_id: uuid.UUID = pydantic.Field(default_factory=uuid.uuid4)
    ts: pydantic.AwareDatetime
    avg_level: FiniteMeasurement | None = None
    mass: FiniteMeasurement | None = None
    volume: FiniteMeasurement | None = None
    sensor_status: Annotated[int, pydantic.Field(ge=0)] | None = None
    beams: Annotated[list[BeamIn], pydantic.Field(min_length=BEAM_COUNT, max_length=BEAM_COUNT)]


class RadarDownIn(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")
    reason: str


class RadarRecoveredIn(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")
    downtime_seconds: float = pydantic.Field(ge=0, allow_inf_nan=False)


class PacketQuarantinedIn(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")
    telemetry_packet_id: int = pydantic.Field(ge=1)
    telemetry_packet_event_id: uuid.UUID
    attempts: int = pydantic.Field(ge=1)


class WorkerRestartedIn(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")
    worker: str


class WorkerFatalIn(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")
    worker: str
    reason: str
    restartable: bool


EventTypeIn = Literal[
    "radar_down",
    "radar_recovered",
    "packet_quarantined",
    "worker_restarted",
    "fatal_error",
]
EventPayloadIn = (
    RadarDownIn | RadarRecoveredIn | PacketQuarantinedIn | WorkerRestartedIn | WorkerFatalIn
)
_EVENT_PAYLOADS: dict[EventTypeIn, type[EventPayloadIn]] = {
    "radar_down": RadarDownIn,
    "radar_recovered": RadarRecoveredIn,
    "packet_quarantined": PacketQuarantinedIn,
    "worker_restarted": WorkerRestartedIn,
    "fatal_error": WorkerFatalIn,
}


class EventIn(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")

    event_id: uuid.UUID
    ts: pydantic.AwareDatetime
    type: EventTypeIn
    payload: EventPayloadIn

    @pydantic.model_validator(mode="after")
    def payload_matches_type(self) -> Self:
        expected = _EVENT_PAYLOADS[self.type]
        if type(self.payload) is not expected:
            raise ValueError(f"{self.type} expects {expected.__name__}")
        return self


class FatalErrorIn(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")
    reason: str
    restartable: bool


class WorkerHealthIn(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")
    alive: bool
    last_error: str | None = None
    last_error_at: pydantic.AwareDatetime | None = None
    fatal: FatalErrorIn | None = None


class TelemetryRequest(pydantic.BaseModel):
    """Пакеты как шлёт EdgePC: avg_level и Beam.height — метры."""

    bunker_id: BunkerId
    packets: list[TelemetryPacketIn] = pydantic.Field(min_length=1)


class EventsRequest(pydantic.BaseModel):
    bunker_id: BunkerId
    events: list[EventIn] = pydantic.Field(min_length=1)


class HealthRequest(pydantic.BaseModel):
    """Тело POST /health: снимок узла + bunker_id рядом с ним.

    EdgePC не шлёт node_id; backend хранит bunker_id как непрозрачную
    идентичность узла, не разбирая его формат.
    """

    bunker_id: BunkerId
    ts: pydantic.AwareDatetime
    workers: dict[str, WorkerHealthIn]
    pending_count: int = pydantic.Field(ge=0)
    quarantined_count: int = pydantic.Field(ge=0)
    free_bytes: int = pydantic.Field(ge=0)
    storage_paused: bool
    cpu_percent: float = pydantic.Field(ge=0, le=100, allow_inf_nan=False)
    memory_percent: float = pydantic.Field(ge=0, le=100, allow_inf_nan=False)
    disk_percent: float = pydantic.Field(ge=0, le=100, allow_inf_nan=False)


class IngestAccepted(pydantic.BaseModel):
    received: int
    inserted: int
    duplicates: int


class HealthAccepted(pydantic.BaseModel):
    status: str = "ok"
