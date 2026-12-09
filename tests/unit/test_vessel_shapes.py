"""Круглый сосуд и «звезда»: сечения, «дно», точка луча на стенке, сборка формы.

Ожидаемые значения посчитаны вручную по размерам ниже. Сборка формы — на
синтетических фикстурах geometry-mbr-round.json / -star.json (не сверено с
живым WCF). БД не нужна.
"""

import json
import math
from pathlib import Path

import pytest
from src.domain.entities.geometry import GeometryRoundShape, GeometryShape, GeometryStarShape
from src.domain.geometry.from_mbr import geometry_from_mbr
from src.domain.geometry.mbr_geometry import MbrGeometry, MbrRoundDimensions, MbrStarDimensions
from src.domain.geometry.vessel import (
    beam_wall_point,
    floor_height,
    is_inside,
    section_radius,
    star_contains,
    vessel_height,
)

FIXTURES = Path(__file__).parent.parent / "fixtures"

# Нижний конус 1.0 → 3.0 м высотой 1 м, цилиндр 3.0 м высотой 2 м,
# верх сужается 3.0 → 2.0 м на 1 м: отметки 1, 3, 4.
ROUND = MbrRoundDimensions(
    bottom_height=1.0,
    middle_height=2.0,
    top_height=1.0,
    bottom_diameter=1.0,
    middle_diameter=3.0,
    top_diameter=2.0,
)
STAR = MbrStarDimensions(diameter=2.0, height=3.0)  # r = 1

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
)


def _close(a: tuple[float, float, float], b: tuple[float, float, float]) -> None:
    assert a == pytest.approx(b, abs=1e-6)


class TestRoundSection:
    @pytest.mark.parametrize(
        ("z", "radius"),
        [
            (-1.0, 0.5),  # ниже дна — как на дне
            (0.0, 0.5),
            (0.5, 1.0),
            (1.0, 1.5),
            (2.0, 1.5),
            (3.0, 1.5),
            (3.5, 1.25),  # верх сужается
            (4.0, 1.0),
            (5.0, 1.0),  # выше сосуда — как верх
        ],
    )
    def test_radius_by_parts(self, z: float, radius: float) -> None:
        assert section_radius(ROUND, z) == pytest.approx(radius)

    def test_without_bottom_part_floor_is_middle(self) -> None:
        dims = ROUND.model_copy(update={"bottom_height": 0.0})
        assert section_radius(dims, 0.0) == pytest.approx(1.5)

    def test_vessel_height_is_sum_of_parts(self) -> None:
        assert vessel_height(ROUND) == pytest.approx(4.0)


class TestRoundFloor:
    def test_center_is_on_floor(self) -> None:
        assert floor_height(ROUND, 0.0, 0.0) == 0.0

    def test_floor_edge(self) -> None:
        assert floor_height(ROUND, 0.3, 0.4) == 0.0  # ровно r = 0.5

    def test_on_bottom_cone(self) -> None:
        # радиус 1.0 — на половине нижней части
        assert floor_height(ROUND, 0.6, 0.8) == pytest.approx(0.5, abs=1e-6)

    def test_narrowing_top_does_not_hide_cone(self) -> None:
        # r = 1.2 шире верха (1.0), но помещается в нижний конус на z = 0.7
        assert floor_height(ROUND, 1.2, 0.0) == pytest.approx(0.7, abs=1e-6)

    def test_outside_widest_section_is_vessel_height(self) -> None:
        assert floor_height(ROUND, 1.6, 0.0) == pytest.approx(4.0)


class TestRoundBeam:
    def test_down_the_axis_hits_floor(self) -> None:
        _close(beam_wall_point(ROUND, (0.0, 0.0, 4.0), (0.0, 0.0, -1.0)), (0.0, 0.0, 0.0))

    def test_horizontal_hits_cylinder_wall(self) -> None:
        _close(beam_wall_point(ROUND, (0.0, 0.0, 2.0), (1.0, 0.0, 0.0)), (1.5, 0.0, 2.0))

    def test_into_bottom_cone(self) -> None:
        # из центра под 45° вниз: r = 2 − z пересекает стенку r = 0.5 + z/1·1.0
        # при z = 0.75, r = 1.25
        d = (math.sqrt(0.5), 0.0, -math.sqrt(0.5))
        point = beam_wall_point(ROUND, (0.0, 0.0, 2.0), d)
        _close(point, (1.25, 0.0, 0.75))
        assert is_inside(ROUND, point, tol=1e-6)


class TestStarContour:
    @pytest.mark.parametrize(
        ("x", "y"),
        [(0.0, 0.0), (1.0, 0.0), (0.0, -1.0), (-0.5, 0.0), (0.2, 0.1)],
    )
    def test_inside(self, x: float, y: float) -> None:
        assert star_contains(STAR, x, y)

    @pytest.mark.parametrize(
        ("x", "y"),
        [(0.9, 0.9), (1.01, 0.0), (0.5, 0.5), (-0.6, 0.6)],
    )
    def test_outside(self, x: float, y: float) -> None:
        assert not star_contains(STAR, x, y)

    def test_diagonal_boundary(self) -> None:
        edge = math.sqrt(2.0) - 1.0
        inside = (edge - 0.001) / math.sqrt(2.0)
        outside = (edge + 0.001) / math.sqrt(2.0)
        assert star_contains(STAR, inside, inside)
        assert not star_contains(STAR, outside, outside)

    def test_floor(self) -> None:
        assert floor_height(STAR, 0.1, 0.2) == 0.0
        assert floor_height(STAR, 0.9, 0.9) == pytest.approx(3.0)

    def test_vessel_height(self) -> None:
        assert vessel_height(STAR) == pytest.approx(3.0)


class TestStarBeam:
    def test_down_hits_floor(self) -> None:
        _close(beam_wall_point(STAR, (0.1, 0.0, 3.0), (0.0, 0.0, -1.0)), (0.1, 0.0, 0.0))

    def test_along_axis_reaches_tip(self) -> None:
        _close(beam_wall_point(STAR, (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)), (1.0, 0.0, 1.0))

    def test_diagonal_hits_cylinder(self) -> None:
        d = (math.sqrt(0.5), math.sqrt(0.5), 0.0)
        x, y, z = beam_wall_point(STAR, (0.0, 0.0, 1.0), d)
        assert z == pytest.approx(1.0)
        assert math.hypot(x - 1.0, y - 1.0) == pytest.approx(1.0, abs=1e-6)


class TestShapes:
    def _geometry(self, name: str) -> MbrGeometry:
        raw = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
        raw.pop("bunker_id", None)
        return MbrGeometry.model_validate(raw)

    def test_round(self) -> None:
        mbr = self._geometry("geometry-mbr-round.json")
        geometry = geometry_from_mbr("umb01", mbr, TEMPLATE_SHAPE)
        shape = geometry.shape
        assert isinstance(shape, GeometryRoundShape)
        assert shape.type == "tiered_round"
        assert shape.middle_diameter_m == pytest.approx(2.4)
        assert shape.vessel_height_m == pytest.approx(3.4)
        # цилиндр r = 1.2 на 1.4 м + усечённый конус 1.2 → 1.6 на 2 м
        expected = math.pi * 1.44 * 1.4 + math.pi * 2.0 * (1.44 + 1.92 + 2.56) / 3
        assert shape.full_volume_m3 == pytest.approx(expected)

    def test_round_beams_end_on_walls_or_floor(self) -> None:
        # В фикстуре датчик стоит в углу прямоугольного бункера — за стенкой
        # круга; ставим его внутрь, у стенки, как ставят на круглом сосуде.
        mbr = self._geometry("geometry-mbr-round.json")
        srp = mbr.sensor.srp.model_copy(update={"x": 0.8, "y": -0.8})
        mbr = mbr.model_copy(update={"sensor": mbr.sensor.model_copy(update={"srp": srp})})
        geometry = geometry_from_mbr("umb01", mbr, TEMPLATE_SHAPE)
        assert len(geometry.beams) == 64
        for beam in geometry.beams:
            point = (beam.x, beam.y, beam.z)
            assert is_inside(mbr.dimensions, point, tol=1e-3)
            assert not is_inside(
                mbr.dimensions,
                (
                    point[0] + 0.01 * (beam.dir_x or 0),
                    point[1] + 0.01 * (beam.dir_y or 0),
                    point[2] + 0.01 * (beam.dir_z or 0),
                ),
            )

    def test_star(self) -> None:
        mbr = self._geometry("geometry-mbr-star.json")
        geometry = geometry_from_mbr("umb01", mbr, TEMPLATE_SHAPE)
        shape = geometry.shape
        assert isinstance(shape, GeometryStarShape)
        assert shape.type == "star"
        assert shape.diameter_m == pytest.approx(3.2)
        assert shape.vessel_height_m == pytest.approx(3.4)
        assert shape.full_volume_m3 == pytest.approx((3.2**2 - math.pi * 1.6**2) * 3.4)

    def test_round_volume_formula(self) -> None:
        mbr = self._geometry("geometry-mbr-round.json").model_copy(update={"dimensions": ROUND})
        shape = geometry_from_mbr("umb01", mbr, TEMPLATE_SHAPE).shape
        assert isinstance(shape, GeometryRoundShape)
        assert shape.full_volume_m3 == pytest.approx(math.pi * (3.25 / 3 + 4.5 + 4.75 / 3))
