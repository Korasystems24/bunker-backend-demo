"""Поза датчика MBR: матрица поворота, ось визирования и направления лучей.

Модель повторяет MBR: sensor_R = Rz(gamma) · Ry(beta) · Rx(a), где
a = atan(tan(alfa) · cos(beta)). Повороты активные, правая рука, углы в градусах.
"""

import math

from src.domain.geometry.mbr_geometry import MbrBeam, MbrGeometry, MbrPoint, MbrSensor

type Vec3 = tuple[float, float, float]
type Matrix3 = tuple[Vec3, Vec3, Vec3]

_DOWN_AXIS: Vec3 = (0.0, 0.0, -1.0)


def _sin_cos(deg: float) -> tuple[float, float]:
    radians = math.radians(deg)
    return math.sin(radians), math.cos(radians)


def _rotation_x(deg: float) -> Matrix3:
    s, c = _sin_cos(deg)
    return (
        (1.0, 0.0, 0.0),
        (0.0, c, -s),
        (0.0, s, c),
    )


def _rotation_y(deg: float) -> Matrix3:
    s, c = _sin_cos(deg)
    return (
        (c, 0.0, s),
        (0.0, 1.0, 0.0),
        (-s, 0.0, c),
    )


def _rotation_z(deg: float) -> Matrix3:
    s, c = _sin_cos(deg)
    return (
        (c, -s, 0.0),
        (s, c, 0.0),
        (0.0, 0.0, 1.0),
    )


def _row_dot(row: Vec3, matrix: Matrix3) -> Vec3:
    return (
        row[0] * matrix[0][0] + row[1] * matrix[1][0] + row[2] * matrix[2][0],
        row[0] * matrix[0][1] + row[1] * matrix[1][1] + row[2] * matrix[2][1],
        row[0] * matrix[0][2] + row[1] * matrix[1][2] + row[2] * matrix[2][2],
    )


def _matmul(left: Matrix3, right: Matrix3) -> Matrix3:
    """Произведение матриц: (left·right)."""
    return (
        _row_dot(left[0], right),
        _row_dot(left[1], right),
        _row_dot(left[2], right),
    )


def _apply(matrix: Matrix3, vector: Vec3) -> Vec3:
    """Умножение матрицы на вектор-столбец."""
    return (
        matrix[0][0] * vector[0] + matrix[0][1] * vector[1] + matrix[0][2] * vector[2],
        matrix[1][0] * vector[0] + matrix[1][1] * vector[1] + matrix[1][2] * vector[2],
        matrix[2][0] * vector[0] + matrix[2][1] * vector[1] + matrix[2][2] * vector[2],
    )


def sensor_rotation(alfa: float, beta: float, gamma: float) -> tuple[Vec3, Vec3, Vec3]:
    """Матрица поворота сенсора (строки) = Rz(gamma) · Ry(beta) · Rx(a)."""
    a = math.degrees(math.atan(math.tan(math.radians(alfa)) * math.cos(math.radians(beta))))
    return _matmul(_matmul(_rotation_z(gamma), _rotation_y(beta)), _rotation_x(a))


def sensor_axis(sensor: MbrSensor) -> Vec3:
    """Ось визирования датчика в осях бункера: R · (0, 0, −1)."""
    rotation = sensor_rotation(sensor.alfa, sensor.beta, sensor.gamma)
    return _apply(rotation, _DOWN_AXIS)


def beam_direction(sensor: MbrSensor, beam: MbrBeam) -> Vec3:
    """Направление луча в осях бункера: R · (sin α·cos β, sin α·sin β, −cos α)."""
    alfa = math.radians(beam.alfa)
    beta = math.radians(beam.beta)
    sin_alfa = math.sin(alfa)
    local: Vec3 = (
        sin_alfa * math.cos(beta),
        sin_alfa * math.sin(beta),
        -math.cos(alfa),
    )
    rotation = sensor_rotation(sensor.alfa, sensor.beta, sensor.gamma)
    return _apply(rotation, local)


def apply_pose_correction(mbr: MbrGeometry, deg: float) -> MbrGeometry:
    """Поворот позы датчика вокруг вертикали на deg градусов против часовой."""
    if deg == 0:
        return mbr

    s, c = _sin_cos(deg)
    srp = mbr.sensor.srp
    corrected_srp = MbrPoint(
        x=srp.x * c - srp.y * s,
        y=srp.x * s + srp.y * c,
        z=srp.z,
    )
    corrected_sensor = mbr.sensor.model_copy(
        update={"srp": corrected_srp, "gamma": mbr.sensor.gamma + deg}
    )
    return mbr.model_copy(update={"sensor": corrected_sensor})
