"""Поверхность руды по концам годных лучей, своя реализация.

edge-agent, docs/plans/mbr-surface-rendering.md, шаг 6. Высоты — линейно по
треугольникам Делоне между концами лучей, за краем — продолжение края, затем
гауссово сглаживание σ; меньше трёх точек — гауссовы веса (Надарая — Ватсон).
Снизу ограничение «дном» под узлом, сверху — высотой бункера.
"""

import json
import math
import random
from pathlib import Path

import pytest
from src.domain.entities.geometry import Geometry, GeometryShape
from src.domain.geometry.from_mbr import geometry_from_mbr
from src.domain.geometry.mbr_geometry import MbrGeometry
from src.domain.geometry.surface import (
    beam_end_point,
    build_surface,
    grid_heights,
    kernel_height,
)
from src.domain.geometry.vessel import floor_height
from src.domain.value_objects.beam_reading import BeamReading

FIXTURES = Path(__file__).parent.parent / "fixtures"

TEMPLATE_SHAPE = GeometryShape(
    type="tiered_rect",
    bottom_x_m=1.0,
    bottom_y_m=1.0,
    bottom_height_m=0.0,
    middle_x_m=1.0,
    middle_y_m=1.0,
    middle_height_m=0.5,
    top_x_m=1.0,
    top_y_m=1.0,
    top_height_m=1.0,
    vessel_height_m=3.4,
    full_volume_m3=23.85,
    rotation_deg=0.0,
)


def load_mbr() -> MbrGeometry:
    payload = json.loads((FIXTURES / "geometry-mbr-umb01.json").read_text(encoding="utf-8"))
    payload.pop("bunker_id")
    return MbrGeometry.model_validate(payload)


def umb01() -> Geometry:
    return geometry_from_mbr("bunker-1", load_mbr(), TEMPLATE_SHAPE)


def prod_beams() -> list[BeamReading]:
    """Кадр прода 30.11.2026 (GetVessel): 8 годных лучей D3, D4, F3–F7, H3."""
    raw = json.loads((FIXTURES / "latest-beams-umb01.json").read_text(encoding="utf-8"))
    return [BeamReading.model_validate(item) for item in raw]


def all_beams(height: float, status: str = "") -> list[BeamReading]:
    return [
        BeamReading(beam_name=f"{axis}{pos}", height=height, status=status)
        for axis in "ABCDEFGH"
        for pos in range(1, 9)
    ]


class TestFloorHeight:
    @pytest.mark.parametrize(
        ("x", "y", "expected"),
        [
            # Сосуд: 0…1.4 м — 2.4 × 2.4, 1.4…3.4 м — расширение до 3.2 × 3.2.
            (0.0, 0.0, 0.0),  # центр — дно
            (1.2, 1.2, 0.0),  # угол среднего сечения — на дне (нижней части нет)
            (1.4, 0.0, 2.4),  # середина расширения
            (0.0, 1.3, 1.9),  # четверть расширения по y
            (1.6, 1.6, 3.4),  # угол верхнего сечения — верх сосуда
        ],
    )
    def test_floor_under_point(self, x: float, y: float, expected: float) -> None:
        assert floor_height(load_mbr().dimensions, x, y) == pytest.approx(expected, abs=1e-3)


class TestKernel:
    def test_at_reference_point_far_from_others_returns_its_height(self) -> None:
        points = [(0.0, 0.0, 1.0), (1.0, 0.0, 2.0), (0.0, 1.0, 3.0)]

        assert kernel_height(points, 1.0, 0.0, sigma=0.12) == pytest.approx(2.0)

    def test_midway_between_two_points_is_their_mean(self) -> None:
        points = [(0.0, 0.0, 1.0), (2.0, 0.0, 3.0)]

        assert kernel_height(points, 1.0, 0.0, sigma=0.12) == pytest.approx(2.0)

    def test_narrow_kernel_takes_nearest_point_far_away(self) -> None:
        # Узел далеко от обеих точек, но заметно ближе к первой: узкое ядро
        # отдаёт ему высоту ближайшей точки, широкое — смешивает.
        points = [(0.0, 0.0, 1.0), (3.0, 0.0, 3.0)]

        narrow = kernel_height(points, 1.2, 2.0, sigma=0.12)
        wide = kernel_height(points, 1.2, 2.0, sigma=1.0)

        assert narrow == pytest.approx(1.0, abs=1e-6)
        assert 1.0 < wide < 2.0

    def test_within_min_max_of_points(self) -> None:
        rng = random.Random(7)
        points = [
            (rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(0.5, 2.5)) for _ in range(10)
        ]
        heights = [p[2] for p in points]

        for _ in range(200):
            z = kernel_height(points, rng.uniform(-2, 2), rng.uniform(-2, 2), sigma=0.12)
            assert math.isfinite(z)
            assert min(heights) - 1e-12 <= z <= max(heights) + 1e-12


class TestGridHeights:
    XS = (-1.0, -0.5, 0.0, 0.5, 1.0)

    def test_linear_ramp_between_points_without_smoothing_steps(self) -> None:
        # Два ряда точек: низкий у y = −1, высокий у y = 1. Между ними — скат, не ступень.
        points = [(x, -1.0, 1.0) for x in (-1.0, 0.0, 1.0)] + [
            (x, 1.0, 2.0) for x in (-1.0, 0.0, 1.0)
        ]

        rows = grid_heights(points, self.XS, self.XS, sigma=0.12)

        middle = [row[2] for row in rows]
        assert middle[2] == pytest.approx(1.5, abs=1e-6)
        assert middle == sorted(middle)
        assert middle[1] == pytest.approx(1.25, abs=0.05)

    def test_two_points_fall_back_to_kernel(self) -> None:
        points = [(0.0, 0.0, 1.0), (1.0, 0.0, 3.0)]

        rows = grid_heights(points, self.XS, self.XS, sigma=0.12)

        assert rows[2][2] == pytest.approx(kernel_height(points, 0.0, 0.0, 0.12))

    def test_flat_points_stay_flat(self) -> None:
        points = [(-1.0, -1.0, 2.0), (1.0, -1.0, 2.0), (0.0, 1.0, 2.0)]

        rows = grid_heights(points, self.XS, self.XS, sigma=0.12)

        assert all(z == pytest.approx(2.0) for row in rows for z in row)


class TestBeamEndPoint:
    def test_end_point_at_measured_height_on_beam_line(self) -> None:
        geometry = umb01()
        d4 = next(beam for beam in geometry.beams if beam.beam_name == "D4")

        point = beam_end_point(geometry, d4, 1.599)

        assert point is not None
        assert point[2] == pytest.approx(1.599)
        # Точка лежит на прямой SRP + d·t.
        sensor = geometry.sensor
        t = (point[2] - sensor.z) / (d4.dir_z or 1.0)
        assert point[0] == pytest.approx(sensor.x + (d4.dir_x or 0.0) * t, abs=1e-9)
        assert point[1] == pytest.approx(sensor.y + (d4.dir_y or 0.0) * t, abs=1e-9)

    def test_catalog_beam_without_direction_is_none(self) -> None:
        geometry = umb01()
        beam = geometry.beams[0].model_copy(update={"dir_x": None, "dir_y": None, "dir_z": None})

        assert beam_end_point(geometry, beam, 1.0) is None


class TestBuildSurface:
    def test_grid_covers_top_section(self) -> None:
        surface = build_surface(umb01(), prod_beams(), grid_size=18, sigma=0.12)

        assert surface is not None
        assert (surface.nx, surface.ny) == (18, 18)
        assert len(surface.x) == 18 and len(surface.y) == 18
        # Сетка — в пределах среднего сечения 2.4 × 2.4.
        assert surface.x[0] == pytest.approx(-1.2) and surface.x[-1] == pytest.approx(1.2)
        assert surface.y[0] == pytest.approx(-1.2) and surface.y[-1] == pytest.approx(1.2)
        assert len(surface.z) == 18 and all(len(row) == 18 for row in surface.z)

    def test_flat_points_give_flat_surface(self) -> None:
        # Сетка в пределах среднего сечения: стенки там вертикальные от дна,
        # «дно» нигде не выше 0 — поверхность ровная.
        surface = build_surface(umb01(), all_beams(2.5), grid_size=18, sigma=0.12)

        assert surface is not None
        assert all(z == pytest.approx(2.5) for row in surface.z for z in row)
        assert surface.min == pytest.approx(2.5) and surface.max == pytest.approx(2.5)

    def test_no_reliable_beams_is_none(self) -> None:
        assert build_surface(umb01(), all_beams(1.5, "NotUsed"), grid_size=18, sigma=0.12) is None
        assert build_surface(umb01(), all_beams(1.5, "Disabled"), grid_size=18, sigma=0.12) is None

    def test_beams_without_height_are_skipped(self) -> None:
        beams = [b.model_copy(update={"height": None}) for b in all_beams(1.5)]

        assert build_surface(umb01(), beams, grid_size=18, sigma=0.12) is None

    def test_catalog_geometry_is_none(self) -> None:
        geometry = umb01().model_copy(
            update={
                "source": "catalog",
                "beams": tuple(
                    b.model_copy(update={"dir_x": None, "dir_y": None, "dir_z": None})
                    for b in umb01().beams
                ),
            }
        )

        assert build_surface(geometry, prod_beams(), grid_size=18, sigma=0.12) is None

    def test_prod_frame_uses_only_reliable_beams(self) -> None:
        geometry = umb01()
        reliable = {"D3": 1.288, "D4": 1.599, "F3": 1.675, "F4": 1.765, "F5": 1.76,
                    "F6": 1.821, "F7": 1.799, "H3": 2.528}  # fmt: skip

        surface = build_surface(geometry, prod_beams(), grid_size=18, sigma=0.12)

        assert surface is not None
        dims = load_mbr().dimensions
        for j, y in enumerate(surface.y):
            for i, x in enumerate(surface.x):
                z = surface.z[j][i]
                assert math.isfinite(z)
                floor = floor_height(dims, x, y)
                # Среднее не выходит за min…max опорных; поднять может только «дно».
                assert z >= min(reliable.values()) - 0.01
                assert z <= max(max(reliable.values()), floor) + 0.01
                assert z >= floor - 1e-6
                assert z <= 3.4
        assert surface.min == pytest.approx(min(min(row) for row in surface.z))
        assert surface.max == pytest.approx(max(max(row) for row in surface.z))

    def test_unreliable_heights_do_not_change_surface(self) -> None:
        beams = prod_beams()
        spoiled = [
            b if b.status.split(", ") == [""] or "NotUsed" not in b.status
            else b.model_copy(update={"height": 0.01})
            for b in beams
        ]

        a = build_surface(umb01(), beams, grid_size=18, sigma=0.12)
        b = build_surface(umb01(), spoiled, grid_size=18, sigma=0.12)

        assert a == b

    def test_respects_floor_and_vessel_height(self) -> None:
        rng = random.Random(3)
        beams = [
            b.model_copy(update={"height": rng.uniform(0.0, 3.4)}) for b in all_beams(0.0)
        ]
        dims = load_mbr().dimensions

        surface = build_surface(umb01(), beams, grid_size=18, sigma=0.12)

        assert surface is not None
        for j, y in enumerate(surface.y):
            for i, x in enumerate(surface.x):
                z = surface.z[j][i]
                assert math.isfinite(z)
                assert floor_height(dims, x, y) - 1e-6 <= z <= 3.4 + 1e-6

    def test_sigma_changes_surface(self) -> None:
        narrow = build_surface(umb01(), prod_beams(), grid_size=18, sigma=0.12)
        wide = build_surface(umb01(), prod_beams(), grid_size=18, sigma=0.5)

        assert narrow is not None and wide is not None
        assert narrow.z != wide.z
