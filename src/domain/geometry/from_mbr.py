"""Сборка доменной геометрии бункера из настроек MBR и шаблона конфигуратора."""

import math
from typing import Final

from src.domain.entities.geometry import Geometry, GeometryBeam, GeometrySensor, GeometryShape
from src.domain.geometry.mbr_geometry import MbrDimensions, MbrGeometry
from src.domain.geometry.pose import Vec3, beam_direction, sensor_axis
from src.domain.geometry.vessel import beam_wall_point, section_levels

AXES: Final = "ABCDEFGH"
POINT_DECIMALS: Final = 4
DIRECTION_DECIMALS: Final = 9


def geometry_from_mbr(
    bunker_id: str,
    mbr: MbrGeometry,
    template_shape: GeometryShape,
) -> Geometry:
    """Геометрия с размерами и позой из MBR; остальное — из шаблона."""
    dims = mbr.dimensions
    if not isinstance(dims, MbrDimensions):
        raise ValueError("rectangular dimensions are required for this vessel")
    shape = template_shape.model_copy(
        update={
            "bottom_x_m": dims.bottom_x,
            "bottom_y_m": dims.bottom_y,
            "bottom_height_m": dims.bottom_height,
            "middle_x_m": dims.middle_x,
            "middle_y_m": dims.middle_y,
            "middle_height_m": dims.middle_height,
            "top_x_m": dims.top_x,
            "top_y_m": dims.top_y,
            "top_height_m": dims.top_height,
            "vessel_height_m": section_levels(dims)[2],
        }
    )

    srp = mbr.sensor.srp
    axis = sensor_axis(mbr.sensor)
    sensor = GeometrySensor(
        x=srp.x,
        y=srp.y,
        z=srp.z,
        tilt_x_deg=math.degrees(math.atan2(axis[0], -axis[2])),
        tilt_y_deg=math.degrees(math.atan2(axis[1], -axis[2])),
        alfa=mbr.sensor.alfa,
        beta=mbr.sensor.beta,
        gamma=mbr.sensor.gamma,
    )

    origin: Vec3 = (srp.x, srp.y, srp.z)
    beams: list[GeometryBeam] = []
    for beam in sorted(mbr.beams, key=lambda item: item.index):
        direction = beam_direction(mbr.sensor, beam)
        point = beam_wall_point(dims, origin, direction)
        letter = AXES[(beam.index - 1) // len(AXES)]
        position = (beam.index - 1) % len(AXES) + 1
        beams.append(
            GeometryBeam(
                beam_name=f"{letter}{position}",
                axis=letter,
                position=position,
                x=round(point[0], POINT_DECIMALS),
                y=round(point[1], POINT_DECIMALS),
                z=round(point[2], POINT_DECIMALS),
                dir_x=round(direction[0], DIRECTION_DECIMALS),
                dir_y=round(direction[1], DIRECTION_DECIMALS),
                dir_z=round(direction[2], DIRECTION_DECIMALS),
                min_height=beam.min_height,
            )
        )

    return Geometry(
        bunker_id=bunker_id,
        shape=shape,
        sensor=sensor,
        beams=tuple(beams),
        source="mbr",
    )
