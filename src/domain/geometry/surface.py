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
from typing import Literal

import pydantic

from src.domain.beam_rules import HARD_UNRELIABLE_STATUSES
from src.domain.entities.geometry import Geometry, GeometryBeam, GeometryRoundShape, GeometryShape
from src.domain.geometry.mbr_geometry import MbrDimensions, MbrRoundDimensions
from src.domain.geometry.pose import Vec3
from src.domain.geometry.tin import Tin
from src.domain.geometry.vessel import floor_height
from src.domain.value_objects.beam_reading import BeamReading

DECIMALS = 4
SAME_POINT_M = 1e-9

# Полярная сетка круглого сосуда: число углов и колец.
POLAR_ANGLES = 36
POLAR_RINGS = 9

# Доля радиуса, на которую узел у стенки сдвигается внутрь при поиске «дна»:
# двойная точность может поставить точку ровно на стенке чуть снаружи.
WALL_INSET = 1.0 - 1e-9

# BeamReading.status — строка флагов, поэтому сравниваем со строковыми значениями.
_HARD_UNRELIABLE_VALUES = frozenset(
    {status.value for status in HARD_UNRELIABLE_STATUSES}
)


class Surface(pydantic.BaseModel):
    """Сетка высот поверхности: z[j][i] — высота в узле (x[i], y[j])."""

    model_config = pydantic.ConfigDict(frozen=True)

    grid: Literal["rect"] = "rect"
    nx: int
    ny: int
    x: tuple[float, ...]
    y: tuple[float, ...]
    z: tuple[tuple[float, ...], ...]
    min: float
    max: float


class PolarSurface(pydantic.BaseModel):
    """Полярная сетка высот поверхности: z[j][i] — высота в узле кольца j, угла i."""

    model_config = pydantic.ConfigDict(frozen=True)

    grid: Literal["polar"] = "polar"
    n_angle: int
    n_ring: int
    angle_deg: tuple[float, ...]
    radius_m: tuple[float, ...]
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


def _round_dims(shape: GeometryRoundShape) -> MbrRoundDimensions:
    """Размеры круглого сосуда по форме."""
    return MbrRoundDimensions(
        bottom_height=shape.bottom_height_m,
        middle_height=shape.middle_height_m,
        top_height=shape.top_height_m,
        bottom_diameter=shape.bottom_diameter_m,
        middle_diameter=shape.middle_diameter_m,
        top_diameter=shape.top_diameter_m,
    )


def _floor_at(
    dims: MbrRoundDimensions, shape: GeometryRoundShape, x: float, y: float, r: float
) -> float:
    """«Дно» под полярным узлом; узел у стенки ищется чуть внутри неё."""
    if r >= shape.middle_diameter_m / 2:
        return floor_height(dims, x * WALL_INSET, y * WALL_INSET)
    return floor_height(dims, x, y)


def _round_roof(shape: GeometryRoundShape, r: float) -> float:
    """Высота крыши сосуда на радиусе r.

    Если верхняя часть не сужается или радиус не больше верхнего, крыша —
    вертикальные стенки до высоты сосуда. Иначе — верхний усечённый конус:
    от отметки верха средней части до её верха.
    """
    r23 = shape.middle_diameter_m / 2
    r4 = shape.top_diameter_m / 2
    if shape.top_diameter_m >= shape.middle_diameter_m or r <= r4:
        return shape.vessel_height_m
    z3 = shape.bottom_height_m + shape.middle_height_m
    return z3 + shape.top_height_m * (r23 - r) / (r23 - r4)


def _index(values: Sequence[float], value: float) -> tuple[int, float]:
    """Индекс ячейки равномерной сетки и доля внутри неё для значения."""
    if len(values) < 2 or value <= values[0]:
        return 0, 0.0
    if value >= values[-1]:
        return len(values) - 2, 1.0
    low, high = 0, len(values) - 1
    while high - low > 1:
        middle = (low + high) // 2
        if values[middle] <= value:
            low = middle
        else:
            high = middle
    step = values[high] - values[low]
    return low, 0.0 if step == 0 else (value - values[low]) / step


def _bilinear(
    xs: Sequence[float],
    ys: Sequence[float],
    rows: Sequence[Sequence[float]],
    x: float,
    y: float,
) -> float:
    """Билинейная интерполяция высот сетки rows[j][i] в точке (x, y)."""
    i0, tx = _index(xs, x)
    j0, ty = _index(ys, y)
    i1 = min(i0 + 1, len(xs) - 1)
    j1 = min(j0 + 1, len(ys) - 1)
    near = rows[j0][i0] + tx * (rows[j0][i1] - rows[j0][i0])
    far = rows[j1][i0] + tx * (rows[j1][i1] - rows[j1][i0])
    return near + ty * (far - near)


def _build_polar_surface(
    shape: GeometryRoundShape,
    points: Sequence[Vec3],
    *,
    grid_size: int,
    sigma: float,
) -> PolarSurface:
    """Полярная поверхность круглого сосуда по вспомогательной прямоугольной сетке."""
    dims = _round_dims(shape)
    r23 = shape.middle_diameter_m / 2
    xs = _axis(2.0 * r23, grid_size)
    ys = _axis(2.0 * r23, grid_size)
    heights = grid_heights(points, xs, ys, sigma)

    angles = tuple(
        round(360.0 * index / POLAR_ANGLES, DECIMALS) for index in range(POLAR_ANGLES)
    )
    radii = tuple(r23 * index / (POLAR_RINGS - 1) for index in range(POLAR_RINGS))

    grid: list[tuple[float, ...]] = []
    for r in radii:
        row: list[float] = []
        for angle_deg in angles:
            angle = math.radians(angle_deg)
            x = r * math.cos(angle)
            y = r * math.sin(angle)
            row.append(
                _clamp_height(
                    _bilinear(xs, ys, heights, x, y),
                    _floor_at(dims, shape, x, y, r),
                    _round_roof(shape, r),
                )
            )
        grid.append(tuple(row))
    rows = tuple(grid)

    flat = [z for row in rows for z in row]
    return PolarSurface(
        n_angle=POLAR_ANGLES,
        n_ring=POLAR_RINGS,
        angle_deg=angles,
        radius_m=radii,
        z=rows,
        min=min(flat),
        max=max(flat),
    )


def polar_volume(surface: PolarSurface, shape: GeometryRoundShape) -> float:
    """Объём руды по полярной сетке поверхности.

    Ячейка — кольцевой сектор между соседними кольцами j и j + 1 и соседними
    углами i и i + 1 (с замыканием по кругу). Дно, крыша и поверхность в
    ячейке — среднее четырёх её углов; поверхность не выше крыши; вклад
    ячейки — её площадь на превышение поверхности над дном.
    """
    if surface.n_ring < 2 or surface.n_angle < 1:
        return 0.0
    dims = _round_dims(shape)
    r23 = shape.middle_diameter_m / 2
    delta_t1 = 2.0 * math.pi / surface.n_angle
    delta_t2 = r23 / (surface.n_ring - 1)
    total = 0.0
    for j in range(surface.n_ring - 1):
        for i in range(surface.n_angle):
            i2 = (i + 1) % surface.n_angle
            floor_sum = 0.0
            roof_sum = 0.0
            surface_sum = 0.0
            for ring, sector in ((j, i), (j, i2), (j + 1, i), (j + 1, i2)):
                r = surface.radius_m[ring]
                angle = math.radians(surface.angle_deg[sector])
                x = r * math.cos(angle)
                y = r * math.sin(angle)
                floor_sum += _floor_at(dims, shape, x, y, r)
                roof_sum += _round_roof(shape, r)
                surface_sum += surface.z[ring][sector]
            floor = floor_sum / 4.0
            roof = roof_sum / 4.0
            top = min(surface_sum / 4.0, roof)
            if top > floor:
                total += delta_t1 * delta_t2 * delta_t2 * (j + 0.5) * (top - floor)
    return total


def build_surface(
    geometry: Geometry,
    beams: Sequence[BeamReading],
    *,
    grid_size: int,
    sigma: float,
) -> Surface | PolarSurface | None:
    """Собрать поверхность по годным лучам; без опорных точек — None.

    Прямоугольная форма ("tiered_rect") даёт прямоугольную сетку, круглая
    ("tiered_round") — полярную; для остальных форм поверхности нет. Сетка
    лежит в пределах среднего сечения: по нему же считается объём руды,
    расширение верхней части за его пределами в поверхность не входит.
    """
    shape = geometry.shape
    if not isinstance(shape, GeometryShape | GeometryRoundShape):
        return None

    points = _reference_points(geometry, beams)
    if not points:
        return None

    if isinstance(shape, GeometryRoundShape):
        return _build_polar_surface(shape, points, grid_size=grid_size, sigma=sigma)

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
