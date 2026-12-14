"""Статус датчика в пакете телеметрии (план sensor-status-alarm, шаг 1).

`sensor_status` — `status` из WCF `GetData`: 0 норма, 1 нет обмена с MBR,
2 нет связи RS485, 3 оба; 98/99 — коды edgepc. Поля может не быть (старый edgepc).
"""

import copy
from typing import Any

import pydantic
import pytest
from src.api.schemas.ingest import TelemetryPacketIn
from tests.conftest import load_fixture


def packet(**overrides: Any) -> dict[str, Any]:
    raw = copy.deepcopy(load_fixture("telemetry-valid.json")["packets"][0])
    raw.update(overrides)
    return raw


@pytest.mark.parametrize("status", [0, 2, 98, 99])
def test_packet_accepts_sensor_status(status: int) -> None:
    parsed = TelemetryPacketIn.model_validate(packet(sensor_status=status))

    assert parsed.sensor_status == status


def test_packet_without_sensor_status_is_none() -> None:
    parsed = TelemetryPacketIn.model_validate(packet())

    assert parsed.sensor_status is None


def test_packet_accepts_explicit_null() -> None:
    parsed = TelemetryPacketIn.model_validate(packet(sensor_status=None))

    assert parsed.sensor_status is None


def test_negative_sensor_status_rejected() -> None:
    with pytest.raises(pydantic.ValidationError):
        TelemetryPacketIn.model_validate(packet(sensor_status=-1))
