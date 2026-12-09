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
    """Сечения сосуда (низ, середина, верх) и высоты его частей (метры).

    `*_height` — высоты нижней, средней и верхней частей, а не отметки сечений.
    """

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
    def vessel_has_height(self) -> Self:
        # Высоты частей, а не отметки: высота сосуда — их сумма.
        if self.bottom_height + self.middle_height + self.top_height <= 0:
            raise ValueError("vessel height (bottom + middle + top) must be > 0")
        return self


class MbrRoundDimensions(pydantic.BaseModel):
    """Круглые сечения (низ, середина, верх) и высоты частей (метры).

    `*_height` — высоты нижней, средней и верхней частей, а не отметки сечений.
    """

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    bottom_height: NonNegativeFloat
    middle_height: NonNegativeFloat
    top_height: NonNegativeFloat
    bottom_diameter: PositiveFloat
    middle_diameter: PositiveFloat
    top_diameter: PositiveFloat

    @pydantic.model_validator(mode="after")
    def vessel_has_height(self) -> Self:
        # Высоты частей, а не отметки: высота сосуда — их сумма.
        if self.bottom_height + self.middle_height + self.top_height <= 0:
            raise ValueError("vessel height (bottom + middle + top) must be > 0")
        return self


class MbrStarDimensions(pydantic.BaseModel):
    """Размеры сосуда формы «звезда»: диаметр и высота (метры)."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    diameter: PositiveFloat
    height: PositiveFloat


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

    vessel_type: Literal["Rectangular", "Round", "Star"]
    dimensions: MbrDimensions | MbrRoundDimensions | MbrStarDimensions
    sensor: MbrSensor
    beams: tuple[MbrBeam, ...]

    @pydantic.model_validator(mode="after")
    def dimensions_match_type(self) -> Self:
        if self.vessel_type == "Rectangular":
            matches = isinstance(self.dimensions, MbrDimensions)
        elif self.vessel_type == "Round":
            matches = isinstance(self.dimensions, MbrRoundDimensions)
        else:
            matches = isinstance(self.dimensions, MbrStarDimensions)
        if not matches:
            raise ValueError(f"dimensions do not match vessel type {self.vessel_type}")
        return self

    @pydantic.model_validator(mode="after")
    def beams_are_complete(self) -> Self:
        if len(self.beams) != BEAM_COUNT:
            raise ValueError(f"exactly {BEAM_COUNT} beams are required, got {len(self.beams)}")
        indices = {beam.index for beam in self.beams}
        if len(indices) != BEAM_COUNT:
            raise ValueError("beam indices must be unique")
        return self
