"""Геометрия из MBR: поза датчика, направления лучей, точки на стенках.

Эталоны — модель позы MBR из edge-agent (scripts/pose/mbr_pose_model.py),
проверенная по сырым расстояниям 30.11.2026, на числах прод-GetVessel
(UMB01) и SRP из настроек MBR. Точки на стенках — для сосуда из частей
0…1.4 м (2.4 × 2.4) и 1.4…3.4 м (расширение до 3.2 × 3.2); пересчитаны
06.12.2026 независимым перебором шагом 0.1 мм. БД не нужна.
"""

import json
import math
from pathlib import Path

import pytest
from src.domain.entities.geometry import GeometryShape
from src.domain.geometry.from_mbr import geometry_from_mbr
from src.domain.geometry.mbr_geometry import MbrGeometry
from src.domain.geometry.pose import (
    apply_pose_correction,
    beam_direction,
    sensor_axis,
    sensor_rotation,
)
from src.domain.geometry.vessel import beam_wall_point, is_inside

FIXTURE = Path(__file__).parent.parent / "fixtures" / "geometry-mbr-umb01.json"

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

# Эталон: имя луча → (направление в осях бункера, точка на стенке/дне пустого бункера).
REFERENCE_BEAMS = {
    "A1": ((-0.190401656, 0.170792683, -0.966735263), (0.57, -0.632, 0.0)),
    "D4": ((-0.283119015, 0.608638931, -0.741216753), (0.085, 1.2, 0.281)),
    "E1": ((-0.435321712, 0.415712739, -0.798547384), (-0.545, 0.469, 0.0)),
    "F6": ((-0.723529113, 0.23951263, -0.647409702), (-1.2, -0.403, 1.052)),
    "H8": ((-0.274087278, -0.385782132, -0.880936042), (1.023, -1.446, 2.631)),
}
DIR_TOL = 1e-6
POINT_TOL = 0.005


def load_mbr() -> MbrGeometry:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload.pop("bunker_id")
    return MbrGeometry.model_validate(payload)


def beam_by_name(mbr: MbrGeometry, name: str) -> int:
    index = "ABCDEFGH".index(name[0]) * 8 + int(name[1:])
    return next(i for i, beam in enumerate(mbr.beams) if beam.index == index)


def close(a: tuple[float, ...], b: tuple[float, ...], tol: float) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b, strict=True))


class TestPose:
    def test_sensor_axis_matches_mbr_model(self) -> None:
        mbr = load_mbr()

        axis = sensor_axis(mbr.sensor)

        assert close(axis, (-0.318826, 0.298843, -0.899468), 1e-5)
        azimuth = math.degrees(math.atan2(axis[1], axis[0]))
        off_vertical = math.degrees(math.acos(-axis[2]))
        assert azimuth == pytest.approx(136.85, abs=0.01)
        assert off_vertical == pytest.approx(25.91, abs=0.01)

    @pytest.mark.parametrize("name", sorted(REFERENCE_BEAMS))
    def test_beam_direction_matches_mbr_model(self, name: str) -> None:
        mbr = load_mbr()
        beam = mbr.beams[beam_by_name(mbr, name)]

        direction = beam_direction(mbr.sensor, beam)

        assert close(direction, REFERENCE_BEAMS[name][0], DIR_TOL)
        assert math.hypot(*direction) == pytest.approx(1.0, abs=1e-12)

    def test_rotation_is_orthonormal(self) -> None:
        rotation = sensor_rotation(-0.9, 25.9, -45.0)

        for i in range(3):
            for j in range(3):
                dot = sum(rotation[k][i] * rotation[k][j] for k in range(3))
                assert dot == pytest.approx(1.0 if i == j else 0.0, abs=1e-12)

    def test_vertical_sensor_looks_straight_down(self) -> None:
        mbr = load_mbr().model_copy(
            update={
                "sensor": load_mbr().sensor.model_copy(
                    update={"alfa": 0.0, "beta": 0.0, "gamma": 0.0}
                )
            }
        )

        assert close(sensor_axis(mbr.sensor), (0.0, 0.0, -1.0), 1e-12)


class TestVessel:
    @pytest.mark.parametrize("name", sorted(REFERENCE_BEAMS))
    def test_wall_point_matches_mbr_model(self, name: str) -> None:
        mbr = load_mbr()
        srp = (mbr.sensor.srp.x, mbr.sensor.srp.y, mbr.sensor.srp.z)

        point = beam_wall_point(mbr.dimensions, srp, REFERENCE_BEAMS[name][0])

        assert close(point, REFERENCE_BEAMS[name][1], POINT_TOL)

    def test_beam_straight_down_from_centre_hits_bottom_centre(self) -> None:
        mbr = load_mbr()

        point = beam_wall_point(mbr.dimensions, (0.0, 0.0, 3.0), (0.0, 0.0, -1.0))

        assert close(point, (0.0, 0.0, 0.0), POINT_TOL)

    def test_is_inside(self) -> None:
        dims = load_mbr().dimensions

        assert is_inside(dims, (0.0, 0.0, 1.0))
        assert is_inside(dims, (1.19, 1.19, 0.1))  # нижней части нет: на дне сечение 2.4 × 2.4
        assert is_inside(dims, (1.19, 1.19, 1.4))  # средняя часть 0…1.4 м постоянна
        assert not is_inside(dims, (1.25, 0.0, 1.0))
        assert is_inside(dims, (1.39, 0.0, 2.4))  # 1.4…3.4 м: 1.2 → 1.6, на 2.4 м — 1.4
        assert not is_inside(dims, (1.41, 0.0, 2.4))
        assert is_inside(dims, (1.59, 1.59, 3.5))  # выше сосуда стенки вертикальные
        assert not is_inside(dims, (0.0, 0.0, -0.1))


class TestPoseCorrection:
    def test_zero_is_identity(self) -> None:
        mbr = load_mbr()

        assert apply_pose_correction(mbr, 0.0) == mbr

    def test_rotates_position_and_gamma_but_not_beams(self) -> None:
        mbr = load_mbr()

        corrected = apply_pose_correction(mbr, 90.0)

        assert corrected.sensor.srp.x == pytest.approx(1.19712, abs=1e-9)
        assert corrected.sensor.srp.y == pytest.approx(1.2, abs=1e-9)
        assert corrected.sensor.srp.z == mbr.sensor.srp.z
        assert corrected.sensor.gamma == pytest.approx(mbr.sensor.gamma + 90.0)
        assert corrected.sensor.alfa == mbr.sensor.alfa
        assert corrected.sensor.beta == mbr.sensor.beta
        assert corrected.beams == mbr.beams
        assert corrected.dimensions == mbr.dimensions

    def test_beam_directions_turn_with_the_sensor(self) -> None:
        mbr = load_mbr()
        beam = mbr.beams[beam_by_name(mbr, "D4")]
        before = beam_direction(mbr.sensor, beam)

        after = beam_direction(apply_pose_correction(mbr, 90.0).sensor, beam)

        # Поворот на +90° вокруг вертикали: (x, y, z) → (−y, x, z).
        assert close(after, (-before[1], before[0], before[2]), 1e-9)


class TestGeometryFromMbr:
    def test_shape_from_mbr_dimensions_rest_from_template(self) -> None:
        geometry = geometry_from_mbr("bunker-1", load_mbr(), TEMPLATE_SHAPE)

        shape = geometry.shape
        assert (shape.bottom_x_m, shape.bottom_y_m, shape.bottom_height_m) == (1.8, 2.4, 0.0)
        assert (shape.middle_x_m, shape.middle_y_m, shape.middle_height_m) == (2.4, 2.4, 1.4)
        assert (shape.top_x_m, shape.top_y_m, shape.top_height_m) == (3.2, 3.2, 2.0)
        assert shape.vessel_height_m == 3.4
        assert shape.full_volume_m3 == 23.85
        assert shape.rotation_deg == 0.0
        assert geometry.source == "mbr"
        assert geometry.bunker_id == "bunker-1"

    def test_sensor_position_angles_and_tilt(self) -> None:
        sensor = geometry_from_mbr("bunker-1", load_mbr(), TEMPLATE_SHAPE).sensor

        assert (sensor.x, sensor.y, sensor.z) == (1.2, -1.19712, 3.2)
        assert sensor.alfa == pytest.approx(-0.9, abs=1e-9)
        assert sensor.beta == pytest.approx(25.9, abs=1e-9)
        assert sensor.gamma == -45.0
        # Наклон оси визирования, разложенный по осям бункера.
        assert sensor.tilt_x_deg == pytest.approx(-19.517, abs=0.01)
        assert sensor.tilt_y_deg == pytest.approx(18.379, abs=0.01)

    def test_beams_named_in_order_with_real_endpoints(self) -> None:
        mbr = load_mbr()
        geometry = geometry_from_mbr("bunker-1", mbr, TEMPLATE_SHAPE)

        names = [beam.beam_name for beam in geometry.beams]
        assert names == [f"{axis}{pos}" for axis in "ABCDEFGH" for pos in range(1, 9)]
        assert [(b.axis, b.position) for b in geometry.beams[:2]] == [("A", 1), ("A", 2)]
        by_name = {beam.beam_name: beam for beam in geometry.beams}
        for name, (direction, point) in REFERENCE_BEAMS.items():
            beam = by_name[name]
            assert close((beam.x, beam.y, beam.z), point, POINT_TOL)
            assert beam.dir_x is not None and beam.dir_y is not None and beam.dir_z is not None
            assert close((beam.dir_x, beam.dir_y, beam.dir_z), direction, DIR_TOL)
        assert by_name["A1"].min_height == pytest.approx(0.0002916787128670606)

    def test_all_endpoints_inside_bunker(self) -> None:
        mbr = load_mbr()
        geometry = geometry_from_mbr("bunker-1", mbr, TEMPLATE_SHAPE)

        for beam in geometry.beams:
            assert is_inside(mbr.dimensions, (beam.x, beam.y, beam.z), tol=0.01), beam.beam_name
            assert all(math.isfinite(v) for v in (beam.x, beam.y, beam.z))

    def test_beams_sorted_by_index_whatever_the_input_order(self) -> None:
        mbr = load_mbr()
        shuffled = mbr.model_copy(update={"beams": tuple(reversed(mbr.beams))})

        geometry = geometry_from_mbr("bunker-1", shuffled, TEMPLATE_SHAPE)

        assert geometry.beams[0].beam_name == "A1"
        assert geometry.beams[-1].beam_name == "H8"
