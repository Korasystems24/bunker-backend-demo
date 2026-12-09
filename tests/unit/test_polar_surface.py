"""Полярная поверхность круглого сосуда и объём по ней (шаг 6б, edge-agent
docs/plans/mbr-vessel-models.md).

Сетка 36 × 9 до радиуса средней части, объём — по кольцевым ячейкам со
средним четырёх углов. Высоты узлов — тот же Делоне + σ, что у прямоугольника.
Фикстура geometry-mbr-round.json синтетическая (не сверено с живым WCF).
"""

import json
import math
from pathlib import Path

import pytest
from src.domain.entities.geometry import Geometry, GeometryRoundShape, GeometryShape
from src.domain.geometry.from_mbr import geometry_from_mbr
from src.domain.geometry.mbr_geometry import MbrGeometry, MbrRoundDimensions
from src.domain.geometry.surface import (
    POLAR_ANGLES,
    POLAR_RINGS,
    PolarSurface,
    Surface,
    build_surface,
    polar_volume,
)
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

CYLINDER = MbrRoundDimensions(
    bottom_height=0.0,
    middle_height=3.0,
    top_height=0.0,
    bottom_diameter=2.4,
    middle_diameter=2.4,
    top_diameter=2.4,
)
# Нижний конус 1.0 → 3.0 м на высоте 1 м, цилиндр 2 м, сужающийся верх 3.0 → 1.0 м на 1 м.
CONES = MbrRoundDimensions(
    bottom_height=1.0,
    middle_height=2.0,
    top_height=1.0,
    bottom_diameter=1.0,
    middle_diameter=3.0,
    top_diameter=1.0,
)


def round_geometry(dims: MbrRoundDimensions) -> Geometry:
    payload = json.loads((FIXTURES / "geometry-mbr-round.json").read_text(encoding="utf-8"))
    payload.pop("bunker_id")
    mbr = MbrGeometry.model_validate(payload)
    srp = mbr.sensor.srp.model_copy(update={"x": 0.3, "y": -0.2, "z": 2.9})
    mbr = mbr.model_copy(
        update={"dimensions": dims, "sensor": mbr.sensor.model_copy(update={"srp": srp})}
    )
    return geometry_from_mbr("bunker-1", mbr, TEMPLATE_SHAPE)


def all_beams(height: float) -> list[BeamReading]:
    return [
        BeamReading(beam_name=f"{axis}{pos}", height=height, status="")
        for axis in "ABCDEFGH"
        for pos in range(1, 9)
    ]


def flat_surface(radius: float, height: float) -> PolarSurface:
    return PolarSurface(
        n_angle=POLAR_ANGLES,
        n_ring=POLAR_RINGS,
        angle_deg=tuple(360.0 * i / POLAR_ANGLES for i in range(POLAR_ANGLES)),
        radius_m=tuple(radius * j / (POLAR_RINGS - 1) for j in range(POLAR_RINGS)),
        z=tuple((height,) * POLAR_ANGLES for _ in range(POLAR_RINGS)),
        min=height,
        max=height,
    )


def shape_of(geometry: Geometry) -> GeometryRoundShape:
    shape = geometry.shape
    assert isinstance(shape, GeometryRoundShape)
    return shape


class TestPolarGrid:
    def test_grid_is_36_by_9_up_to_middle_radius(self) -> None:
        surface = build_surface(round_geometry(CYLINDER), all_beams(1.0), grid_size=18, sigma=0.12)
        assert isinstance(surface, PolarSurface)
        assert surface.grid == "polar"
        assert (surface.n_angle, surface.n_ring) == (36, 9)
        assert surface.angle_deg[0] == 0.0
        assert surface.angle_deg[1] == pytest.approx(10.0)
        assert surface.angle_deg[-1] == pytest.approx(350.0)
        assert surface.radius_m[0] == 0.0
        assert surface.radius_m[-1] == pytest.approx(1.2)
        assert len(surface.z) == 9 and all(len(row) == 36 for row in surface.z)
        flat = [z for row in surface.z for z in row]
        assert surface.min == pytest.approx(min(flat))
        assert surface.max == pytest.approx(max(flat))

    def test_flat_beams_give_flat_surface(self) -> None:
        surface = build_surface(round_geometry(CYLINDER), all_beams(1.0), grid_size=18, sigma=0.12)
        assert isinstance(surface, PolarSurface)
        for row in surface.z:
            for z in row:
                assert z == pytest.approx(1.0, abs=1e-3)

    def test_rect_surface_still_rect(self) -> None:
        payload = json.loads((FIXTURES / "geometry-mbr-umb01.json").read_text(encoding="utf-8"))
        payload.pop("bunker_id")
        geometry = geometry_from_mbr(
            "bunker-1", MbrGeometry.model_validate(payload), TEMPLATE_SHAPE
        )
        surface = build_surface(geometry, all_beams(1.0), grid_size=18, sigma=0.12)
        assert isinstance(surface, Surface)
        assert surface.grid == "rect"

    def test_no_points_no_surface(self) -> None:
        beams = [BeamReading(beam_name="A1", height=None, status="")]
        assert build_surface(round_geometry(CYLINDER), beams, grid_size=18, sigma=0.12) is None


class TestFloorAndRoof:
    def test_nodes_not_below_bottom_cone(self) -> None:
        # Руда на 0.2 м: у стенки (r = 1.5) дно конуса на 1.0 м, в центре (r ≤ 0.5) — 0.
        geometry = round_geometry(CONES)
        surface = build_surface(geometry, all_beams(0.2), grid_size=18, sigma=0.12)
        assert isinstance(surface, PolarSurface)
        assert surface.z[0][0] == pytest.approx(0.2, abs=1e-3)
        for z in surface.z[-1]:
            assert z == pytest.approx(1.0, abs=1e-3)
        # Кольцо j = 4, r = 0.75: дно (0.75 − 0.5) / 1.0 · 1.0 = 0.25 м.
        assert surface.radius_m[4] == pytest.approx(0.75)
        for z in surface.z[4]:
            assert z == pytest.approx(0.25, abs=1e-3)

    def test_nodes_not_above_narrowing_roof(self) -> None:
        # Руда выше всего (3.9 м): у стенки (r = 1.5) крыша на верху цилиндра — 3.0 м.
        geometry = round_geometry(CONES)
        surface = build_surface(geometry, all_beams(3.9), grid_size=18, sigma=0.12)
        assert isinstance(surface, PolarSurface)
        for z in surface.z[-1]:
            assert z == pytest.approx(3.0, abs=1e-3)
        # Кольцо j = 1, r = 0.1875 ≤ R4 = 0.5: крыша — высота сосуда 4.0, руда 3.9.
        for z in surface.z[1]:
            assert z == pytest.approx(3.9, abs=1e-3)


class TestPolarVolume:
    def test_cell_areas_sum_to_disc(self) -> None:
        # Площадь ячеек ΔT1·ΔT2²·(j + 0.5): сумма по кольцам и секторам = πR².
        radius = 1.2
        dt1 = 2 * math.pi / POLAR_ANGLES
        dt2 = radius / (POLAR_RINGS - 1)
        total = sum(dt1 * dt2 * dt2 * (j + 0.5) for j in range(POLAR_RINGS - 1)) * POLAR_ANGLES
        assert total == pytest.approx(math.pi * radius * radius, rel=1e-12)

    @pytest.mark.parametrize("height", [0.5, 1.0, 2.75])
    def test_flat_surface_in_cylinder(self, height: float) -> None:
        shape = shape_of(round_geometry(CYLINDER))
        volume = polar_volume(flat_surface(1.2, height), shape)
        assert volume == pytest.approx(math.pi * 1.2 * 1.2 * height, rel=1e-6)

    def test_surface_on_bottom_gives_zero(self) -> None:
        shape = shape_of(round_geometry(CYLINDER))
        assert polar_volume(flat_surface(1.2, 0.0), shape) == 0.0

    def test_surface_capped_by_vessel_height(self) -> None:
        shape = shape_of(round_geometry(CYLINDER))
        volume = polar_volume(flat_surface(1.2, 5.0), shape)
        assert volume == pytest.approx(math.pi * 1.2 * 1.2 * 3.0, rel=1e-6)

    def test_bottom_cone_close_to_exact(self) -> None:
        # Ровная руда на 2.0 м над конусом: точно — усечённый конус (r 0.5 → 1.5, h 1)
        # + цилиндр r 1.5 на 1 м. Сетка 9 колец со средним по углам — в пределах 3 %.
        shape = shape_of(round_geometry(CONES))
        exact = math.pi * 1.0 / 3 * (0.25 + 0.75 + 2.25) + math.pi * 2.25 * 1.0
        volume = polar_volume(flat_surface(1.5, 2.0), shape)
        assert volume == pytest.approx(exact, rel=0.03)

    def test_built_surface_volume(self) -> None:
        geometry = round_geometry(CYLINDER)
        surface = build_surface(geometry, all_beams(1.5), grid_size=18, sigma=0.12)
        assert isinstance(surface, PolarSurface)
        volume = polar_volume(surface, shape_of(geometry))
        assert volume == pytest.approx(math.pi * 1.2 * 1.2 * 1.5, rel=1e-3)
