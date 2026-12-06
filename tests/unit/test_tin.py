"""Линейная интерполяция по треугольникам Делоне с продолжением за оболочку (tin.py)."""

import random

import pytest
from src.domain.geometry.tin import Tin


def plane(x: float, y: float) -> float:
    return 1.0 + 0.5 * x - 0.25 * y


class TestBuild:
    def test_fewer_than_three_points_is_none(self) -> None:
        assert Tin.build([(0.0, 0.0, 1.0), (1.0, 0.0, 2.0)]) is None

    def test_collinear_points_is_none(self) -> None:
        assert Tin.build([(0.0, 0.0, 1.0), (1.0, 1.0, 2.0), (2.0, 2.0, 3.0)]) is None

    def test_close_points_are_merged_with_mean_height(self) -> None:
        tin = Tin.build([(0.0, 0.0, 1.0), (0.0, 0.0, 3.0), (1.0, 0.0, 2.0), (0.0, 1.0, 2.0)])

        assert tin is not None
        assert len(tin.points) == 3
        assert tin.height(0.0, 0.0) == pytest.approx(2.0)

    def test_delaunay_covers_hull_of_random_points(self) -> None:
        rng = random.Random(5)
        points = [(rng.uniform(-1, 1), rng.uniform(-1, 1), 0.0) for _ in range(40)]

        tin = Tin.build(points)

        assert tin is not None
        # Триангуляция n точек с h вершинами оболочки: 2n − 2 − h треугольников.
        assert len(tin.triangles) == 2 * len(points) - 2 - len(tin.hull)


class TestHeight:
    def test_reproduces_plane_inside_hull(self) -> None:
        rng = random.Random(1)
        points = [(x, y, plane(x, y)) for x, y in
                  ((rng.uniform(-1, 1), rng.uniform(-1, 1)) for _ in range(15))]  # fmt: skip
        tin = Tin.build(points)
        assert tin is not None

        for _ in range(100):
            x, y = rng.uniform(-0.3, 0.3), rng.uniform(-0.3, 0.3)
            if tin._inside_height(x, y) is not None:
                assert tin.height(x, y) == pytest.approx(plane(x, y), abs=1e-9)

    def test_at_points_returns_their_heights(self) -> None:
        points = [(0.0, 0.0, 1.0), (1.0, 0.0, 2.0), (0.0, 1.0, 3.0), (1.0, 1.0, 0.5)]
        tin = Tin.build(points)
        assert tin is not None

        for x, y, z in points:
            assert tin.height(x, y) == pytest.approx(z)

    def test_linear_between_two_points(self) -> None:
        tin = Tin.build([(0.0, 0.0, 1.0), (2.0, 0.0, 3.0), (1.0, 2.0, 2.0)])
        assert tin is not None

        assert tin.height(1.0, 0.0) == pytest.approx(2.0)

    def test_outside_hull_takes_nearest_hull_point(self) -> None:
        tin = Tin.build([(0.0, 0.0, 1.0), (2.0, 0.0, 3.0), (1.0, 2.0, 2.0)])
        assert tin is not None

        # Ниже стороны (0,0)–(2,0): ближайшая точка оболочки (0.5, 0) → 1.5.
        assert tin.height(0.5, -1.0) == pytest.approx(1.5)
        # За вершиной (2,0): её высота.
        assert tin.height(3.0, -1.0) == pytest.approx(3.0)

    def test_within_min_max_of_points(self) -> None:
        rng = random.Random(9)
        points = [
            (rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(0.5, 2.5)) for _ in range(12)
        ]
        tin = Tin.build(points)
        assert tin is not None
        heights = [p[2] for p in points]

        for _ in range(300):
            z = tin.height(rng.uniform(-2, 2), rng.uniform(-2, 2))
            assert min(heights) - 1e-9 <= z <= max(heights) + 1e-9
