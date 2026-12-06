"""Сечение бункера и пересечение луча со стенками пустой ёмкости."""

from itertools import pairwise

from src.domain.geometry.mbr_geometry import MbrDimensions
from src.domain.geometry.pose import Vec3

STEP_M = 0.01
BISECTION_STEPS = 60


def half_widths(dims: MbrDimensions, z: float) -> tuple[float, float]:
    """Половины ширины сечения на высоте z: линейно между низом/серединой/верхом.

    Ниже bottom_height — как у низа, выше top_height — как у верха (стенки
    вертикальные).
    """
    if z <= dims.bottom_height:
        return dims.bottom_x / 2, dims.bottom_y / 2
    if z >= dims.top_height:
        return dims.top_x / 2, dims.top_y / 2

    sections = (
        (dims.bottom_height, dims.bottom_x, dims.bottom_y),
        (dims.middle_height, dims.middle_x, dims.middle_y),
        (dims.top_height, dims.top_x, dims.top_y),
    )
    for (z0, x0, y0), (z1, x1, y1) in pairwise(sections):
        if z0 <= z <= z1:
            t = (z - z0) / (z1 - z0)
            return (x0 + t * (x1 - x0)) / 2, (y0 + t * (y1 - y0)) / 2

    raise ValueError(f"z={z} is not covered by vessel sections")


def floor_height(dims: MbrDimensions, x: float, y: float) -> float:
    """Наименьшая высота z >= bottom_height, где точка (x, y) помещается в сечение.

    Ширины не убывают с высотой, поэтому множество подходящих z — луч вверх:
    если точка внутри нижнего сечения — bottom_height; если не помещается даже
    на top_height — top_height; иначе граница ищется бисекцией.
    """

    def fits(z: float) -> bool:
        half_x, half_y = half_widths(dims, z)
        return abs(x) <= half_x and abs(y) <= half_y

    if fits(dims.bottom_height):
        return dims.bottom_height
    if not fits(dims.top_height):
        return dims.top_height

    low, high = dims.bottom_height, dims.top_height
    for _ in range(BISECTION_STEPS):
        middle = (low + high) / 2
        if fits(middle):
            high = middle
        else:
            low = middle
    return high


def is_inside(dims: MbrDimensions, point: Vec3, tol: float = 0.0) -> bool:
    """Точка внутри стенок и не ниже дна; сверху не ограничена."""
    x, y, z = point
    if z < dims.bottom_height - tol:
        return False
    half_x, half_y = half_widths(dims, z)
    return abs(x) <= half_x + tol and abs(y) <= half_y + tol


def beam_wall_point(
    dims: MbrDimensions,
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
