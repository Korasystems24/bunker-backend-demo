"""Сечение бункера и пересечение луча со стенками пустой ёмкости."""

from src.domain.geometry.mbr_geometry import (
    MbrDimensions,
    MbrRoundDimensions,
    MbrStarDimensions,
)
from src.domain.geometry.pose import Vec3

VesselDimensions = MbrDimensions | MbrRoundDimensions | MbrStarDimensions

STEP_M = 0.01
BISECTION_STEPS = 60


def section_levels(dims: MbrDimensions | MbrRoundDimensions) -> tuple[float, float, float]:
    """Отметки над дном верха нижней части, верха средней и верха сосуда.

    Высоты в размерах — это высоты частей, а не отметки сечений: части стоят
    друг на друге, поэтому отметки накапливаются.
    """
    z2 = dims.bottom_height
    z3 = z2 + dims.middle_height
    return z2, z3, z3 + dims.top_height


def half_widths(dims: MbrDimensions, z: float) -> tuple[float, float]:
    """Половины ширины сечения на высоте z (дно — z = 0).

    В нижней части ширина линейно растёт от нижнего сечения к среднему, в
    средней постоянна, в верхней линейно растёт к верхнему сечению. Ниже дна —
    как на дне, выше сосуда — как верх (стенки вертикальные). Если нижней
    части нет, дно — среднее сечение.
    """
    z2, z3, z4 = section_levels(dims)
    if z2 > 0 and z < z2:
        t = max(z, 0.0) / z2
        return (
            (dims.bottom_x + t * (dims.middle_x - dims.bottom_x)) / 2,
            (dims.bottom_y + t * (dims.middle_y - dims.bottom_y)) / 2,
        )
    if z <= z3:
        return dims.middle_x / 2, dims.middle_y / 2
    if z >= z4:
        return dims.top_x / 2, dims.top_y / 2
    t = (z - z3) / (z4 - z3)
    return (
        (dims.middle_x + t * (dims.top_x - dims.middle_x)) / 2,
        (dims.middle_y + t * (dims.top_y - dims.middle_y)) / 2,
    )


def section_radius(dims: MbrRoundDimensions, z: float) -> float:
    """Радиус круглого сечения на высоте z (дно — z = 0).

    В нижней части радиус линейно меняется от нижнего сечения к среднему, в
    средней постоянен, в верхней линейно меняется к верхнему сечению. Ниже дна —
    как на дне, выше сосуда — как верх (стенки вертикальные). Если нижней части
    нет, дно — среднее сечение.
    """
    z2, z3, z4 = section_levels(dims)
    if z2 > 0 and z < z2:
        t = max(z, 0.0) / z2
        return (dims.bottom_diameter + t * (dims.middle_diameter - dims.bottom_diameter)) / 2
    if z <= z3:
        return dims.middle_diameter / 2
    if z >= z4:
        return dims.top_diameter / 2
    t = (z - z3) / (z4 - z3)
    return (dims.middle_diameter + t * (dims.top_diameter - dims.middle_diameter)) / 2


def star_contains(dims: MbrStarDimensions, x: float, y: float) -> bool:
    """Точка (x, y) внутри контура «звезды» в плане."""
    radius = dims.diameter / 2
    if abs(x) > radius or abs(y) > radius:
        return False
    limit = radius * radius
    return all(
        (x - center_x) ** 2 + (y - center_y) ** 2 >= limit
        for center_x in (-radius, radius)
        for center_y in (-radius, radius)
    )


def vessel_height(dims: VesselDimensions) -> float:
    """Высота сосуда: сумма высот частей либо высота «звезды»."""
    if isinstance(dims, MbrStarDimensions):
        return dims.height
    return section_levels(dims)[2]


def _rect_fits(dims: MbrDimensions, x: float, y: float, z: float, tol: float) -> bool:
    half_x, half_y = half_widths(dims, z)
    return abs(x) <= half_x + tol and abs(y) <= half_y + tol


def _round_fits(dims: MbrRoundDimensions, x: float, y: float, z: float, tol: float) -> bool:
    radius = section_radius(dims, z) + tol
    return x * x + y * y <= radius * radius


def _section_fits(dims: VesselDimensions, x: float, y: float, z: float, tol: float) -> bool:
    """Точка (x, y) помещается в сечение сосуда на высоте z."""
    if isinstance(dims, MbrDimensions):
        return _rect_fits(dims, x, y, z, tol)
    if isinstance(dims, MbrRoundDimensions):
        return _round_fits(dims, x, y, z, tol)
    return star_contains(dims, x, y)


def _rect_floor_height(dims: MbrDimensions, x: float, y: float) -> float:
    """Наименьшая высота z >= 0 для прямоугольного сосуда.

    Ширины не убывают с высотой, поэтому множество подходящих z — луч вверх:
    если точка внутри сечения на дне — 0; если не помещается даже на верху
    сосуда — его высота; иначе граница ищется бисекцией.
    """

    def fits(z: float) -> bool:
        half_x, half_y = half_widths(dims, z)
        return abs(x) <= half_x and abs(y) <= half_y

    top = section_levels(dims)[2]
    if fits(0.0):
        return 0.0
    if not fits(top):
        return top

    low, high = 0.0, top
    for _ in range(BISECTION_STEPS):
        middle = (low + high) / 2
        if fits(middle):
            high = middle
        else:
            low = middle
    return high


def _round_floor_height(dims: MbrRoundDimensions, x: float, y: float) -> float:
    """Наименьшая высота z >= 0 для круглого сосуда.

    Верхняя часть может сужаться, поэтому ищем высоту только в нижней и средней
    частях: не поместилась нигде до верха средней — высота сосуда.
    """

    def fits(z: float) -> bool:
        return _round_fits(dims, x, y, z, 0.0)

    top = section_levels(dims)[1]
    if fits(0.0):
        return 0.0
    if not fits(top):
        return vessel_height(dims)

    low, high = 0.0, top
    for _ in range(BISECTION_STEPS):
        middle = (low + high) / 2
        if fits(middle):
            high = middle
        else:
            low = middle
    return high


def floor_height(dims: VesselDimensions, x: float, y: float) -> float:
    """Наименьшая высота z >= 0, где точка (x, y) помещается в сечение."""
    if isinstance(dims, MbrDimensions):
        return _rect_floor_height(dims, x, y)
    if isinstance(dims, MbrRoundDimensions):
        return _round_floor_height(dims, x, y)
    return 0.0 if star_contains(dims, x, y) else dims.height


def is_inside(dims: VesselDimensions, point: Vec3, tol: float = 0.0) -> bool:
    """Точка внутри стенок и не ниже дна (z = 0); сверху не ограничена."""
    x, y, z = point
    if z < -tol:
        return False
    return _section_fits(dims, x, y, z, tol)


def beam_wall_point(
    dims: VesselDimensions,
    origin: Vec3,
    direction: Vec3,
    max_length: float = 20.0,
) -> Vec3:
    """Первая точка луча из origin, где он выходит из бункера (стенка или дно).

    Идём шагом STEP_M до первой точки вне ёмкости, затем уточняем границу
    бисекцией. Если за max_length луч не вышел — точка на max_length.
    """

    def point_at(distance: float) -> Vec3:
        return (
            origin[0] + direction[0] * distance,
            origin[1] + direction[1] * distance,
            origin[2] + direction[2] * distance,
        )

    distance = 0.0
    while distance < max_length:
        candidate = min(distance + STEP_M, max_length)
        if not is_inside(dims, point_at(candidate)):
            low, high = distance, candidate
            for _ in range(BISECTION_STEPS):
                middle = (low + high) / 2
                if is_inside(dims, point_at(middle)):
                    low = middle
                else:
                    high = middle
            return point_at(high)
        distance = candidate

    return point_at(max_length)
