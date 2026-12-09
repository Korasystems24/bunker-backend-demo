"""Поверхность руды по концам годных лучей.

- Высоты узлов — линейная интерполяция по треугольникам Делоне между концами лучей
  (`tin.py`): между лучами ровные скаты, за краем области лучей поверхность
  продолжается горизонтально к стенкам.
- Затем лёгкое сглаживание по узлам гауссовым ядром ширины σ: изломы на рёбрах
  треугольников сглаживаются.
- Меньше трёх лучей или все на одной прямой — треугольников нет: высота узла —
  среднее высот точек с гауссовыми весами (ядерная регрессия Надарая — Ватсона, 1964).
- Снизу поверхность ограничена «дном» под узлом (высота, где стенки бункера доходят
  до узла), сверху — высотой бункера. Только стандартная библиотека.
"""

import math
from collections.abc import Sequence

import pydantic

from src.domain.beam_rules import HARD_UNRELIABLE_STATUSES
from src.domain.entities.geometry import Geometry, GeometryBeam, GeometryShape
from src.domain.geometry.mbr_geometry import MbrDimensions
from src.domain.geometry.pose import Vec3
from src.domain.geometry.tin import Tin
from src.domain.geometry.vessel import floor_height
from src.domain.value_objects.beam_reading import BeamReading

DECIMALS = 4
SAME_POINT_M = 1e-9

# BeamReading.status — строка флагов, поэтому сравниваем со строковыми значениями.
_HARD_UNRELIABLE_VALUES = frozenset(
    {status.value for status in HARD_UNRELIABLE_STATUSES}
)


class Surface(pydantic.BaseModel):
    """Сетка высот поверхности: z[j][i] — высота в узле (x[i], y[j])."""

    model_config = pydantic.ConfigDict(frozen=True)

    nx: int
    ny: int
    x: tuple[float, ...]
    y: tuple[float, ...]
    z: tuple[tuple[float, ...], ...]
    min: float
    max: float


def kernel_height(points: Sequence[Vec3], x: float, y: float, sigma: float) -> float:
    """Высота в узле (x, y): среднее высот точек с весами exp(−d² / 2σ²).

    Квадраты расстояний отсчитываются от ближайшей точки: общий множитель
    сокращается, а веса не обнуляются, даже если все точки далеко.
    """
    squared = [(px - x) ** 2 + (py - y) ** 2 for px, py, _ in points]
    nearest = min(squared)
    weight_sum = 0.0
    value_sum = 0.0
    for d2, (_, _, point_z) in zip(squared, points, strict=True):
        weight = math.exp(-(d2 - nearest) / (2.0 * sigma * sigma))
        weight_sum += weight
        value_sum += weight * point_z
    return value_sum / weight_sum


def _smooth(
    rows: Sequence[Sequence[float]], xs: Sequence[float], ys: Sequence[float], sigma: float
) -> list[list[float]]:
    """Гауссово сглаживание сетки: узел — взвешенное среднее узлов в радиусе 3σ."""
    reach = 3.0 * sigma
    smoothed: list[list[float]] = []
    for y in ys:
        row: list[float] = []
        for x in xs:
            weight_sum = 0.0
            value_sum = 0.0
            for j, ny in enumerate(ys):
                if abs(ny - y) > reach:
                    continue
                for i, nx in enumerate(xs):
                    if abs(nx - x) > reach:
                        continue
                    weight = math.exp(-((nx - x) ** 2 + (ny - y) ** 2) / (2.0 * sigma * sigma))
                    weight_sum += weight
                    value_sum += weight * rows[j][i]
            row.append(value_sum / weight_sum)
        smoothed.append(row)
    return smoothed


def grid_heights(
    points: Sequence[Vec3], xs: Sequence[float], ys: Sequence[float], sigma: float
) -> list[list[float]]:
    """Высоты узлов сетки z[j][i] в (xs[i], ys[j]) до ограничения «дном» и высотой бункера."""
    tin = Tin.build(points)
    if tin is None:
        return [[kernel_height(points, x, y, sigma) for x in xs] for y in ys]
    raw = [[tin.height(x, y) for x in xs] for y in ys]
    return _smooth(raw, xs, ys, sigma) if sigma > 0 else raw


def beam_end_point(geometry: Geometry, beam: GeometryBeam, height: float) -> Vec3 | None:
    """Точка луча на заданной высоте или None, если луч без направления/не вниз."""
    if beam.dir_x is None or beam.dir_y is None or beam.dir_z is None:
        return None
    if beam.dir_z >= -SAME_POINT_M:
        return None
    sensor = geometry.sensor
    t = (height - sensor.z) / beam.dir_z
    return (
        sensor.x + beam.dir_x * t,
        sensor.y + beam.dir_y * t,
        height,
    )


def _dims(geometry: Geometry) -> MbrDimensions | None:
    shape = geometry.shape
    if not isinstance(shape, GeometryShape):
        return None
    return MbrDimensions(
        bottom_height=shape.bottom_height_m,
        middle_height=shape.middle_height_m,
        top_height=shape.top_height_m,
        bottom_x=shape.bottom_x_m,
        bottom_y=shape.bottom_y_m,
        middle_x=shape.middle_x_m,
        middle_y=shape.middle_y_m,
        top_x=shape.top_x_m,
        top_y=shape.top_y_m,
    )


def _axis(width: float, size: int) -> tuple[float, ...]:
    step = width / (size - 1)
    return tuple(round(-width / 2 + index * step, DECIMALS) for index in range(size))


def _reference_points(
    geometry: Geometry, beams: Sequence[BeamReading]
) -> list[Vec3]:
    catalog = {beam.beam_name: beam for beam in geometry.beams}
    points: list[Vec3] = []
    for reading in beams:
        if reading.height is None or not math.isfinite(reading.height):
            continue
        if not _HARD_UNRELIABLE_VALUES.isdisjoint(reading.status.split(", ")):
            continue
        beam = catalog.get(reading.beam_name)
        if beam is None:
            continue
        point = beam_end_point(geometry, beam, reading.height)
        if point is not None:
            points.append(point)
    return points


def _clamp_height(value: float, floor: float, ceiling: float) -> float:
    """Ограничить снизу «дном», сверху — высотой бункера, округлив до 4 знаков.

    Если обычное округление опустило бы узел ниже дна, берём ближайшую
    четырёхзначную высоту сверху — так узел не окажется под стенкой.
    """
    z = min(max(value, floor), ceiling)
    z = round(z, DECIMALS)
    if z < floor:
        z = math.ceil(floor * 10**DECIMALS) / 10**DECIMALS
    return z


def build_surface(
    geometry: Geometry,
    beams: Sequence[BeamReading],
    *,
    grid_size: int,
    sigma: float,
) -> Surface | None:
    """Собрать поверхность по годным лучам; без опорных точек — None.

    Строится только для прямоугольной формы ("tiered_rect"); для остальных — None.
    Сетка лежит в пределах среднего сечения: по нему же считается объём руды,
    расширение верхней части за его пределами в поверхность не входит.
    """
    shape = geometry.shape
    if not isinstance(shape, GeometryShape):
        return None

    points = _reference_points(geometry, beams)
    if not points:
        return None

    dims = _dims(geometry)
    if dims is None:
        return None
    nx = ny = grid_size
    xs = _axis(shape.middle_x_m, nx)
    ys = _axis(shape.middle_y_m, ny)
    ceiling = shape.vessel_height_m

    heights = grid_heights(points, xs, ys, sigma)
    rows = tuple(
        tuple(
            _clamp_height(heights[j][i], floor_height(dims, x, y), ceiling)
            for i, x in enumerate(xs)
        )
        for j, y in enumerate(ys)
    )

    flat = [z for row in rows for z in row]
    return Surface(
        nx=nx,
        ny=ny,
        x=xs,
        y=ys,
        z=rows,
        min=min(flat),
        max=max(flat),
    )
