"""Линейная интерполяция по треугольникам Делоне (TIN) с продолжением за оболочку.

- Треугольники — алгоритм Боуэра — Уотсона (Bowyer, 1981; Watson, 1981).
- Внутри выпуклой оболочки точек высота линейна в своём треугольнике (барицентрические
  координаты): между точками — ровные скаты.
- Снаружи оболочки высота берётся в ближайшей точке её границы (линейно по стороне):
  край поверхности продолжается горизонтально к стенкам.

Меньше трёх точек или все на одной прямой — треугольников нет, `Tin.build` вернёт None.
Только стандартная библиотека.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from src.domain.geometry.pose import Vec3

Point2 = tuple[float, float]
Triangle = tuple[int, int, int]

AREA_EPS = 1e-12
INSIDE_EPS = 1e-9
SAME_POINT_M = 1e-6


def _cross(o: Point2, a: Point2, b: Point2) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _in_circumcircle(a: Point2, b: Point2, c: Point2, p: Point2) -> bool:
    """Точка p строго внутри окружности через a, b, c (любая ориентация a, b, c)."""
    ax, ay = a[0] - p[0], a[1] - p[1]
    bx, by = b[0] - p[0], b[1] - p[1]
    cx, cy = c[0] - p[0], c[1] - p[1]
    det = (
        (ax * ax + ay * ay) * (bx * cy - cx * by)
        - (bx * bx + by * by) * (ax * cy - cx * ay)
        + (cx * cx + cy * cy) * (ax * by - bx * ay)
    )
    return det > 0 if _cross(a, b, c) > 0 else det < 0


def _delaunay(points: Sequence[Point2]) -> list[Triangle]:
    """Треугольники Делоне по индексам points (Боуэр — Уотсон, супертреугольник)."""
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    span = max(max(xs) - min(xs), max(ys) - min(ys), 1.0)
    mid_x = (max(xs) + min(xs)) / 2
    mid_y = (max(ys) + min(ys)) / 2
    count = len(points)
    vertices = [
        *points,
        (mid_x - 100 * span, mid_y - 100 * span),
        (mid_x + 100 * span, mid_y - 100 * span),
        (mid_x, mid_y + 100 * span),
    ]
    triangles: list[Triangle] = [(count, count + 1, count + 2)]
    for index, point in enumerate(points):
        bad = [
            t
            for t in triangles
            if _in_circumcircle(vertices[t[0]], vertices[t[1]], vertices[t[2]], point)
        ]
        edges: dict[tuple[int, int], int] = {}
        for a, b, c in bad:
            for edge in ((a, b), (b, c), (c, a)):
                key = (min(edge), max(edge))
                edges[key] = edges.get(key, 0) + 1
        bad_set = set(bad)
        triangles = [t for t in triangles if t not in bad_set]
        triangles.extend((a, b, index) for (a, b), used in edges.items() if used == 1)
    return [
        t
        for t in triangles
        if max(t) < count and abs(_cross(points[t[0]], points[t[1]], points[t[2]])) > AREA_EPS
    ]


def _convex_hull(points: Sequence[Point2]) -> list[int]:
    """Индексы вершин выпуклой оболочки против часовой стрелки (монотонная цепь)."""
    order = sorted(range(len(points)), key=lambda i: points[i])
    lower: list[int] = []
    for i in order:
        while len(lower) >= 2 and _cross(points[lower[-2]], points[lower[-1]], points[i]) <= 0:
            lower.pop()
        lower.append(i)
    upper: list[int] = []
    for i in reversed(order):
        while len(upper) >= 2 and _cross(points[upper[-2]], points[upper[-1]], points[i]) <= 0:
            upper.pop()
        upper.append(i)
    return lower[:-1] + upper[:-1]


def _merge_close(points: Sequence[Vec3]) -> list[Vec3]:
    """Точки ближе SAME_POINT_M по горизонтали сливаются в одну со средней высотой."""
    groups: list[list[Vec3]] = []
    for point in points:
        for group in groups:
            gx, gy, _ = group[0]
            if abs(point[0] - gx) < SAME_POINT_M and abs(point[1] - gy) < SAME_POINT_M:
                group.append(point)
                break
        else:
            groups.append([point])
    return [(group[0][0], group[0][1], sum(p[2] for p in group) / len(group)) for group in groups]


@dataclass(frozen=True)
class Tin:
    points: tuple[Point2, ...]
    heights: tuple[float, ...]
    triangles: tuple[Triangle, ...]
    hull: tuple[int, ...]

    @classmethod
    def build(cls, points: Sequence[Vec3]) -> "Tin | None":
        merged = _merge_close(points)
        flat = [(x, y) for x, y, _ in merged]
        if len(flat) < 3:
            return None
        triangles = _delaunay(flat)
        if not triangles:
            return None
        return cls(
            points=tuple(flat),
            heights=tuple(z for _, _, z in merged),
            triangles=tuple(triangles),
            hull=tuple(_convex_hull(flat)),
        )

    def height(self, x: float, y: float) -> float:
        inside = self._inside_height(x, y)
        return inside if inside is not None else self._hull_height(x, y)

    def _inside_height(self, x: float, y: float) -> float | None:
        p = (x, y)
        for a, b, c in self.triangles:
            pa, pb, pc = self.points[a], self.points[b], self.points[c]
            area = _cross(pa, pb, pc)
            wa = _cross(pb, pc, p) / area
            wb = _cross(pc, pa, p) / area
            wc = 1.0 - wa - wb
            if wa >= -INSIDE_EPS and wb >= -INSIDE_EPS and wc >= -INSIDE_EPS:
                z = self.heights
                return wa * z[a] + wb * z[b] + wc * z[c]
        return None

    def _hull_height(self, x: float, y: float) -> float:
        best_distance = float("inf")
        best_height = self.heights[self.hull[0]]
        size = len(self.hull)
        for k in range(size):
            i, j = self.hull[k], self.hull[(k + 1) % size]
            (ax, ay), (bx, by) = self.points[i], self.points[j]
            dx, dy = bx - ax, by - ay
            length2 = dx * dx + dy * dy
            t = 0.0 if length2 == 0 else ((x - ax) * dx + (y - ay) * dy) / length2
            t = min(max(t, 0.0), 1.0)
            px, py = ax + t * dx, ay + t * dy
            distance = (px - x) ** 2 + (py - y) ** 2
            if distance < best_distance:
                best_distance = distance
                best_height = self.heights[i] + t * (self.heights[j] - self.heights[i])
        return best_height
