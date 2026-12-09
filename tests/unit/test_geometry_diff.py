"""geometry_diff: что изменилось между двумя геометриями (шаг 2а плана mbr-vessel-models)."""

from typing import Any

import pytest
from src.domain.geometry.geometry_diff import geometry_diff
from src.domain.geometry.mbr_geometry import MbrGeometry
from tests.conftest import load_fixture


def payload() -> dict[str, Any]:
    raw = load_fixture("geometry-mbr-umb01.json")
    raw.pop("bunker_id")  # поле запроса, не геометрии
    return raw


def geometry(raw: dict[str, Any]) -> MbrGeometry:
    return MbrGeometry.model_validate(raw)


def test_same_geometry_no_changes() -> None:
    assert geometry_diff(geometry(payload()), geometry(payload())) == {
        "changes": [],
        "beams_changed": 0,
    }


def test_dimension_change() -> None:
    changed = payload()
    old_x = changed["dimensions"]["middle_x"]
    changed["dimensions"]["middle_x"] = old_x + 0.2

    diff = geometry_diff(geometry(payload()), geometry(changed))

    assert diff["beams_changed"] == 0
    assert len(diff["changes"]) == 1
    change = diff["changes"][0]
    assert change["field"] == "dimensions.middle_x"
    assert change["old"] == pytest.approx(old_x)
    assert change["new"] == pytest.approx(old_x + 0.2)


def test_srp_and_angle_change() -> None:
    changed = payload()
    changed["sensor"]["srp"]["x"] = 0.0
    changed["sensor"]["gamma"] = -40.0

    diff = geometry_diff(geometry(payload()), geometry(changed))

    assert {c["field"] for c in diff["changes"]} == {"sensor.srp.x", "sensor.gamma"}
    assert diff["beams_changed"] == 0


def test_beams_counted_not_listed() -> None:
    changed = payload()
    changed["beams"][0]["alfa"] += 1.0
    changed["beams"][5]["min_height"] += 0.1

    diff = geometry_diff(geometry(payload()), geometry(changed))

    assert diff["changes"] == []
    assert diff["beams_changed"] == 2


def test_result_is_json_ready() -> None:
    import json

    changed = payload()
    changed["sensor"]["srp"]["z"] = 3.0
    json.dumps(geometry_diff(geometry(payload()), geometry(changed)))
