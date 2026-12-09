"""Сборка доменной геометрии бункера из настроек MBR и шаблона конфигуратора."""

import math
from typing import Final

from src.domain.entities.geometry import (
    Geometry,
    GeometryBeam,
    GeometryRoundShape,
    GeometrySensor,
    GeometryShape,
    GeometryStarShape,
)
from src.domain.geometry.mbr_geometry import (
    MbrDimensions,
    MbrGeometry,
    MbrRoundDimensions,
    MbrStarDimensions,
)
from src.domain.geometry.pose import Vec3, beam_direction, sensor_axis
from src.domain.geometry.vessel import beam_wall_point, section_levels

AXES: Final = "ABCDEFGH"
POINT_DECIMALS: Final = 4
DIRECTION_DECIMALS: Final = 9


def _cone_volume(height: float, radius_bottom: float, radius_top: float) -> float:
    """Объём усечённого конуса по радиусам оснований и высоте."""
    return (
        math.pi
        * height
        * (radius_bottom**2 + radius_bottom * radius_top + radius_top**2)
        / 3
    )


def _round_full_volume(dims: MbrRoundDimensions) -> float:
    """Полная ёмкость круглого сосуда по его частям."""
    bottom_radius = dims.bottom_diameter / 2
    middle_radius = dims.middle_diameter / 2
    top_radius = dims.top_diameter / 2
    return (
        _cone_volume(dims.bottom_height, bottom_radius, middle_radius)
        + math.pi * middle_radius**2 * dims.middle_height
        + _cone_volume(dims.top_height, middle_radius, top_radius)
    )


def _star_full_volume(dims: MbrStarDimensions) -> float:
    """Полная ёмкость сосуда формы «звезда» по его размерам."""
    radius = dims.diameter / 2
    return (dims.diameter**2 - math.pi * radius**2) * dims.height


def geometry_from_mbr(
    bunker_id: str,
    mbr: MbrGeometry,
    template_shape: GeometryShape,
) -> Geometry:
    """Геометрия с размерами и позой из MBR; остальное — из шаблона."""
    dims = mbr.dimensions
    shape: GeometryShape | GeometryRoundShape | GeometryStarShape
    if isinstance(dims, MbrDimensions):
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
    elif isinstance(dims, MbrRoundDimensions):
        shape = GeometryRoundShape(
            type="tiered_round",
            bottom_diameter_m=dims.bottom_diameter,
            bottom_height_m=dims.bottom_height,
            middle_diameter_m=dims.middle_diameter,
            middle_height_m=dims.middle_height,
            top_diameter_m=dims.top_diameter,
            top_height_m=dims.top_height,
            vessel_height_m=section_levels(dims)[2],
            full_volume_m3=_round_full_volume(dims),
        )
    else:
        shape = GeometryStarShape(
            type="star",
            diameter_m=dims.diameter,
            vessel_height_m=dims.height,
            full_volume_m3=_star_full_volume(dims),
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
