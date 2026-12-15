"""SqlMeasurementRepository: SQL тайм-серий измерений живёт только здесь."""

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.domain.beam_rules import beam_name, format_beam_statuses
from src.domain.entities.measurement import Measurement
from src.domain.entities.telemetry_record import TelemetryRecord
from src.domain.ports.measurement_repository import MeasurementRepository
from src.domain.value_objects.axis_zone import AxisZone
from src.domain.value_objects.beam import Beam
from src.domain.value_objects.beam_reading import BeamReading
from src.domain.value_objects.buildup_snapshot import BuildupSnapshot
from src.domain.value_objects.fault_interval import FaultInterval
from src.domain.value_objects.series_point import SeriesPoint
from src.domain.value_objects.stats_snapshot import StatsSnapshot
from src.infrastructure.database.repositories.nodes import touch_node

# Округление на чтении: avg_level — 6 знаков, уровни/объём — 4, масса — 3
# (REAL-хранение добавляет шум float4).
_SELECT_MEASUREMENT_COLS = """
    id,
    event_id,
    ts,
    round(avg_level::numeric, 6)::double precision AS avg_level,
    round(min_level::numeric, 4)::double precision AS min_level,
    round(max_level::numeric, 4)::double precision AS max_level,
    round(volume::numeric, 4)::double precision    AS volume,
    round(mass::numeric, 3)::double precision      AS mass,
    sensor_status
"""

# Continuous aggregate: серия — часовые бакеты; overall min/max/avg —
# по сырым avg_level периода. Ноль — сбой радара, в экстремумы/среднее не входит.
# sensor_status точки — код сбоя часа (наибольший >= 1 среди замеров часа),
# нужен для красных полос на графиках «Истории»; None — час без сбоев.
_CAGG_STATS_SQL = """
WITH src AS (
    SELECT bucket,
           avg_level,
           min_level,
           max_level,
           mass,
           volume
    FROM measurements_hourly
    WHERE bunker_id = :bunker_id AND bucket >= :frm
),
faults AS (
    SELECT time_bucket(INTERVAL '1 hour', ts) AS bucket,
           max(sensor_status) AS sensor_status
    FROM measurements
    WHERE bunker_id = :bunker_id AND ts >= :frm AND sensor_status >= 1
    GROUP BY 1
),
overall AS (
    SELECT round(
               (min(avg_level) FILTER (WHERE avg_level > 0))::numeric, 4
           )::double precision AS overall_min,
           round(
               (max(avg_level) FILTER (WHERE avg_level > 0))::numeric, 4
           )::double precision AS overall_max,
           round(
               (
                   sum(avg_level) FILTER (WHERE avg_level > 0)
                   / nullif(count(avg_level) FILTER (WHERE avg_level > 0), 0)
               )::numeric,
               4
           )::double precision AS overall_avg
    FROM measurements
    WHERE bunker_id = :bunker_id AND ts >= :frm
)
SELECT src.bucket AS ts,
       round(src.avg_level::numeric, 4)::double precision AS avg_level,
       round(src.min_level::numeric, 4)::double precision AS min_level,
       round(src.max_level::numeric, 4)::double precision AS max_level,
       round(src.mass::numeric, 3)::double precision      AS mass,
       round(src.volume::numeric, 4)::double precision    AS volume,
       faults.sensor_status AS sensor_status,
       overall.overall_min,
       overall.overall_max,
       overall.overall_avg
FROM src
CROSS JOIN overall
LEFT JOIN faults ON faults.bucket = src.bucket
ORDER BY src.bucket
"""

# Интервалы сбоев датчика за период с точным временем (полоса сбоев под графиками).
# «Острова» сбойных замеров: новый интервал начинается со сменой кода или когда между
# соседними сбойными замерами больше минуты И есть нормальные замеры. Нормальные замеры
# между ними видны по номерам строк периода (rn идут не подряд) — без коррелированного
# подзапроса: тот на сжатых чанках Timescale готовился к каждому чанку таблицы и стоил
# секунды (прод 15.12: неделя 4,0 с → 0,10 с, месяц 4,8 с → 0,19 с, результат тот же).
# Нормальный дребезг короче минуты и пропуск телеметрии (строк нет) интервал не обрывают.
_FAULT_INTERVALS_SQL = """
WITH numbered AS (
    SELECT ts, sensor_status, row_number() OVER (ORDER BY ts) AS rn
    FROM measurements
    WHERE bunker_id = :bunker_id AND ts >= :frm
),
faulty AS (
    SELECT ts,
           sensor_status,
           lag(ts) OVER w            AS prev_ts,
           lag(sensor_status) OVER w AS prev_status,
           rn - lag(rn) OVER w       AS rn_step
    FROM numbered
    WHERE sensor_status >= 1
    WINDOW w AS (ORDER BY ts)
),
marked AS (
    SELECT ts,
           sensor_status,
           CASE
               WHEN prev_ts IS NULL THEN 1
               WHEN sensor_status <> prev_status THEN 1
               WHEN ts - prev_ts > INTERVAL '60 seconds' AND rn_step > 1 THEN 1
               ELSE 0
           END AS is_start
    FROM faulty
),
grouped AS (
    SELECT ts, sensor_status, sum(is_start) OVER (ORDER BY ts) AS grp
    FROM marked
)
SELECT min(ts)            AS start,
       max(ts)            AS "end",
       min(sensor_status) AS sensor_status,
       count(*)           AS samples
FROM grouped
GROUP BY grp
ORDER BY start
"""


def _beam_row(bunker_id: str, ts: datetime, beam_index: int, beam: Beam) -> dict[str, Any]:
    return {
        "bunker_id": bunker_id,
        "ts": ts,
        "beam_name": beam_name(beam_index),
        "height": beam.height,
        "raw_status": beam.raw_status,
        "beam_flags": format_beam_statuses(beam.status),
    }


def _measurement_from_row(row: Any) -> Measurement:
    m = row._mapping
    return Measurement(
        id=m["id"],
        event_id=m["event_id"],
        ts=m["ts"],
        avg_level=m["avg_level"],
        min_level=m["min_level"],
        max_level=m["max_level"],
        volume=m["volume"],
        mass=m["mass"],
        sensor_status=m["sensor_status"],
    )


def _stats_from_rows(rows: Sequence[Any], fault_rows: Sequence[Any]) -> StatsSnapshot:
    series: list[SeriesPoint] = []
    overall_min: float | None = None
    overall_max: float | None = None
    overall_avg: float | None = None
    for row in rows:
        m = row._mapping
        overall_min = m["overall_min"]
        overall_max = m["overall_max"]
        overall_avg = m["overall_avg"]
        series.append(
            SeriesPoint(
                ts=m["ts"],
                avg_level=m["avg_level"],
                min_level=m["min_level"],
                max_level=m["max_level"],
                mass=m["mass"],
                volume=m["volume"],
                sensor_status=m["sensor_status"],
            )
        )
    faults = [
        FaultInterval(
            start=f._mapping["start"],
            end=f._mapping["end"],
            sensor_status=f._mapping["sensor_status"],
            samples=f._mapping["samples"],
        )
        for f in fault_rows
    ]
    return StatsSnapshot(
        min_level=overall_min,
        max_level=overall_max,
        avg_level=overall_avg,
        series=series,
        faults=faults,
    )


class SqlMeasurementRepository(MeasurementRepository):
    _INSERT_MEASUREMENTS = text("""
        INSERT INTO measurements
            (bunker_id, event_id, ts, avg_level, min_level, max_level, volume, mass,
             sensor_status)
        SELECT :bunker_id,
               item.event_id,
               item.ts,
               item.avg_level,
               item.min_level,
               item.max_level,
               item.volume,
               item.mass,
               item.sensor_status
        FROM jsonb_to_recordset(CAST(:records AS jsonb)) AS item(
            event_id uuid,
            ts timestamptz,
            avg_level real,
            min_level real,
            max_level real,
            volume real,
            mass real,
            sensor_status smallint
        )
        ON CONFLICT DO NOTHING
        RETURNING event_id
    """)

    _BULK_BEAMS = text("""
        INSERT INTO beam_readings (bunker_id, ts, beam_name, height, raw_status, beam_flags)
        VALUES (:bunker_id, :ts, :beam_name, :height, :raw_status, :beam_flags)
        ON CONFLICT DO NOTHING
    """)

    _INSERT_ZONES = text("""
        INSERT INTO buildup_zones
            (bunker_id, ts, axis, severity, score, deviation_m,
             affected_positions, algorithm_version)
        VALUES
            (:bunker_id, :ts, :axis, :severity, :score, :deviation_m,
             :affected_positions, :algorithm_version)
        ON CONFLICT DO NOTHING
    """)

    _LATEST_BUILDUP = text("""
        SELECT ts,
               algorithm_version,
               axis,
               severity,
               round(score::numeric, 3)::double precision AS score,
               round(deviation_m::numeric, 4)::double precision AS deviation_m,
               affected_positions
        FROM buildup_zones
        WHERE bunker_id = :bunker_id
          AND ts = (SELECT max(ts) FROM buildup_zones WHERE bunker_id = :bunker_id)
        ORDER BY axis
    """)

    _LATEST_MEASUREMENT = text(
        f"""
        SELECT {_SELECT_MEASUREMENT_COLS}
        FROM measurements
        WHERE bunker_id = :bunker_id
        ORDER BY ts DESC, event_id DESC
        LIMIT 1
        """
    )

    _LATEST_BEAMS = text("""
        SELECT beam_name,
               round(height::numeric, 4)::double precision AS height,
               beam_flags AS status
        FROM beam_readings
        WHERE bunker_id = :bunker_id AND ts = :ts
        ORDER BY beam_name
    """)

    _COUNT_RANGE_BASE = """
        SELECT count(*)
        FROM measurements
        WHERE bunker_id = :bunker_id
    """

    _RANGE_BASE = f"""
        SELECT {_SELECT_MEASUREMENT_COLS}
        FROM measurements
        WHERE bunker_id = :bunker_id
    """

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def save_batch_in_session(
        self,
        session: AsyncSession,
        bunker_id: str,
        records: Sequence[TelemetryRecord],
    ) -> None:
        beam_params: list[dict[str, Any]] = []
        zone_params: list[dict[str, Any]] = []

        serialized = [
            {
                "event_id": str(record.measurement.event_id),
                "ts": record.measurement.ts.isoformat(),
                "avg_level": record.measurement.avg_level,
                "min_level": record.measurement.min_level,
                "max_level": record.measurement.max_level,
                "volume": record.measurement.volume,
                "mass": record.measurement.mass,
                "sensor_status": record.measurement.sensor_status,
            }
            for record in records
        ]
        inserted_ids: set[str] = set()
        if serialized:
            rows = await session.execute(
                self._INSERT_MEASUREMENTS,
                {
                    "bunker_id": bunker_id,
                    "records": json.dumps(serialized),
                },
            )
            inserted_ids = {str(row.event_id) for row in rows}

        for record in records:
            measurement = record.measurement
            if str(measurement.event_id) in inserted_ids:
                beam_params.extend(
                    _beam_row(bunker_id, measurement.ts, beam_index, beam)
                    for beam_index, beam in enumerate(record.beams)
                )
                zone_params.extend(
                    {
                        "bunker_id": bunker_id,
                        "ts": measurement.ts,
                        "axis": zone.axis,
                        "severity": zone.severity,
                        "score": zone.score,
                        "deviation_m": zone.deviation_m,
                        "affected_positions": list(zone.affected_positions),
                        "algorithm_version": record.algorithm_version,
                    }
                    for zone in record.buildup_zones
                )
        if beam_params:
            await session.execute(self._BULK_BEAMS, beam_params)
        if zone_params:
            await session.execute(self._INSERT_ZONES, zone_params)
        await touch_node(session, bunker_id)

    async def get_latest_with_beams(
        self, bunker_id: str
    ) -> tuple[Measurement, list[BeamReading]] | None:
        async with self._sessions() as session:
            params: dict[str, Any] = {"bunker_id": bunker_id}
            row = (await session.execute(self._LATEST_MEASUREMENT, params)).first()
            if row is None:
                return None
            measurement = _measurement_from_row(row)
            beam_rows = await session.execute(
                self._LATEST_BEAMS,
                {"bunker_id": bunker_id, "ts": measurement.ts},
            )
            beams = [
                BeamReading(beam_name=r.beam_name, height=r.height, status=r.status or "")
                for r in beam_rows
            ]
            return measurement, beams

    async def get_range(
        self,
        bunker_id: str,
        *,
        frm: datetime | None,
        to: datetime | None,
        limit: int,
        offset: int,
    ) -> list[Measurement]:
        sql, params = self._range_query(self._RANGE_BASE, bunker_id, frm, to)
        params.update(limit=limit, offset=offset)
        sql = f"{sql} ORDER BY ts DESC, event_id DESC LIMIT :limit OFFSET :offset"
        async with self._sessions() as session:
            rows = await session.execute(text(sql), params)
            return [_measurement_from_row(r) for r in rows]

    async def count_range(
        self, bunker_id: str, *, frm: datetime | None, to: datetime | None
    ) -> int:
        sql, params = self._range_query(self._COUNT_RANGE_BASE, bunker_id, frm, to)
        async with self._sessions() as session:
            result = await session.execute(text(sql), params)
            value = result.scalar_one()
            return int(value)

    def _range_query(
        self, base_sql: str, bunker_id: str, frm: datetime | None, to: datetime | None
    ) -> tuple[str, dict[str, Any]]:
        """from/to опциональны; сравнение включительное."""
        conditions: list[str] = []
        params: dict[str, Any] = {"bunker_id": bunker_id}
        if frm is not None:
            conditions.append("ts >= :frm")
            params["frm"] = frm
        if to is not None:
            conditions.append("ts <= :to")
            params["to"] = to
        suffix = f" AND {' AND '.join(conditions)}" if conditions else ""
        return base_sql + suffix, params

    async def get_stats(self, bunker_id: str, *, frm: datetime) -> StatsSnapshot | None:
        params: dict[str, Any] = {"bunker_id": bunker_id, "frm": frm}
        async with self._sessions() as session:
            rows = (await session.execute(text(_CAGG_STATS_SQL), params)).all()
            if not rows:
                return None
            fault_rows = (await session.execute(text(_FAULT_INTERVALS_SQL), params)).all()
            return _stats_from_rows(rows, fault_rows)

    async def get_latest_buildup(self, bunker_id: str) -> BuildupSnapshot | None:
        async with self._sessions() as session:
            rows = (await session.execute(self._LATEST_BUILDUP, {"bunker_id": bunker_id})).all()
            if not rows:
                return None
            first_row = rows[0]
            zones = tuple(
                AxisZone(
                    axis=r.axis,
                    severity=r.severity,
                    score=r.score,
                    deviation_m=r.deviation_m,
                    affected_positions=tuple(r.affected_positions or ()),
                )
                for r in rows
            )
            return BuildupSnapshot(
                ts=first_row.ts,
                algorithm_version=first_row.algorithm_version,
                zones=zones,
            )
