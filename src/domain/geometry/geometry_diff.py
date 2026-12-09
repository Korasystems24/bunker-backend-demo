"""Сравнение двух версий геометрии бункера.

Чистая функция без обращений к хранилищу: собирает перечень изменившихся
полей (для журнала событий) и считает число изменившихся лучей.
"""

from typing import Any

from src.domain.geometry.mbr_geometry import MbrGeometry

_SENSOR_FIELDS = ("alfa", "beta", "gamma")
_SRP_FIELDS = ("x", "y", "z")


def _field_change(field: str, old: object, new: object) -> dict[str, Any] | None:
    if old == new:
        return None
    return {"field": field, "old": old, "new": new}


def _beams_changed(old: MbrGeometry, new: MbrGeometry) -> int:
    old_beams = {beam.index: beam for beam in old.beams}
    new_beams = {beam.index: beam for beam in new.beams}
    indices = set(old_beams) | set(new_beams)
    return sum(1 for index in indices if old_beams.get(index) != new_beams.get(index))


def geometry_diff(old: MbrGeometry, new: MbrGeometry) -> dict[str, Any]:
    """Разница между версиями геометрии: список полей и число изменённых лучей."""
    changes: list[dict[str, Any]] = []
    if old.vessel_type != new.vessel_type:
        changes.append({"field": "vessel_type", "old": old.vessel_type, "new": new.vessel_type})
    old_dimensions = old.dimensions.model_dump()
    new_dimensions = new.dimensions.model_dump()
    field_names = list(dict.fromkeys((*old_dimensions, *new_dimensions)))
    for name in field_names:
        change = _field_change(
            f"dimensions.{name}",
            old_dimensions.get(name),
            new_dimensions.get(name),
        )
        if change is not None:
            changes.append(change)
    for name in _SENSOR_FIELDS:
        change = _field_change(
            f"sensor.{name}",
            getattr(old.sensor, name),
            getattr(new.sensor, name),
        )
        if change is not None:
            changes.append(change)
    for name in _SRP_FIELDS:
        change = _field_change(
            f"sensor.srp.{name}",
            getattr(old.sensor.srp, name),
            getattr(new.sensor.srp, name),
        )
        if change is not None:
            changes.append(change)
    return {"changes": changes, "beams_changed": _beams_changed(old, new)}
