"""Модели геометрии из настроек MBR: размеры сосуда, поза датчика и лучи.

Числа конечные (без NaN/inf): это сырые значения из конфигурации MBR, а не
результат расчёта, поэтому модель валидирует их на входе.
"""

from typing import Annotated, Literal, Self

import pydantic

from src.domain.constants import BEAM_COUNT

FiniteFloat = Annotated[float, pydantic.Field(allow_inf_nan=False)]
NonNegativeFloat = Annotated[float, pydantic.Field(ge=0, allow_inf_nan=False)]
PositiveFloat = Annotated[float, pydantic.Field(gt=0, allow_inf_nan=False)]


class MbrDimensions(pydantic.BaseModel):
    """Размеры сосуда в трёх сечениях: низ, середина, верх (метры)."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    bottom_height: NonNegativeFloat
    middle_height: NonNegativeFloat
    top_height: NonNegativeFloat
    bottom_x: PositiveFloat
    bottom_y: PositiveFloat
    middle_x: PositiveFloat
    middle_y: PositiveFloat
    top_x: PositiveFloat
    top_y: PositiveFloat

    @pydantic.model_validator(mode="after")
    def heights_increase(self) -> Self:
        if not self.bottom_height < self.middle_height < self.top_height:
            raise ValueError("heights must strictly increase: bottom < middle < top")
        return self


class MbrPoint(pydantic.BaseModel):
    """Точка в осях бункера (метры)."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    x: FiniteFloat
    y: FiniteFloat
    z: FiniteFloat


class MbrSensor(pydantic.BaseModel):
    """Датчик MBR: углы поворота и точка установки (SRP)."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    alfa: FiniteFloat
    beta: FiniteFloat
    gamma: FiniteFloat
    srp: MbrPoint


class MbrBeam(pydantic.BaseModel):
    """Один луч MBR: углы в системе датчика и минимальная высота."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    index: int = pydantic.Field(ge=1, le=BEAM_COUNT)
    alfa: FiniteFloat
    beta: FiniteFloat
    min_height: FiniteFloat


class MbrGeometry(pydantic.BaseModel):
    """Геометрия бункера целиком, как её задаёт MBR."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    vessel_type: Literal["Rectangular"]
    dimensions: MbrDimensions
    sensor: MbrSensor
    beams: tuple[MbrBeam, ...]

    @pydantic.model_validator(mode="after")
    def beams_are_complete(self) -> Self:
        if len(self.beams) != BEAM_COUNT:
            raise ValueError(f"exactly {BEAM_COUNT} beams are required, got {len(self.beams)}")
        indices = {beam.index for beam in self.beams}
        if len(indices) != BEAM_COUNT:
            raise ValueError("beam indices must be unique")
        return self
