"""Historical series retrieval and chart annotations.

Design rules
------------
- Original readings are never modified.
- Raw ADC and calibrated percentage values become separate series. They are
  never merged into one line.
- Missing and invalid readings become gaps, never zeros.
- Aggregated points carry a sample count plus min/max/average, so an average
  is never mistaken for one sensor reading.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from backend.app.config import RESERVOIR_NODE_ID, SUPPORTED_FARM_IDS
from backend.app.db import Database
from backend.app.models import Alert, CommandRecord, NodeStatusEvent, Reading, utcnow

LOG = logging.getLogger("samanvay.analytics")

MIN_RANGE_S = 1.0
MAX_RANGE_S = 7 * 24 * 3600.0
DEFAULT_LIMIT = 1200
MAX_LIMIT = 5000
MAX_SOURCE_ROWS = 50_000
DEFAULT_GAP_FACTOR = 3.0
MIN_GAP_S = 30.0

#: Stored qualities that must never be charted or averaged.
INVALID_QUALITIES = frozenset({"missing", "out_of_range", "sensor_error"})

SUPPORTED_NODE_IDS: tuple[str, ...] = (*SUPPORTED_FARM_IDS, RESERVOIR_NODE_ID)


class AnalyticsError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class SeriesGroup:
    unit: str
    raw_unit: str | None
    calibrated: bool
    calibration_id: str | None
    calibration_version: int | None
    points: list[dict[str, Any]]
    gaps: list[dict[str, float]]
    invalid_count: int

    def as_dict(self) -> dict[str, Any]:
        values = [point["value"] for point in self.points if point["value"] is not None]
        return {
            "unit": self.unit,
            "raw_unit": self.raw_unit,
            "calibrated": self.calibrated,
            "calibration_id": self.calibration_id,
            "calibration_version": self.calibration_version,
            "point_count": len(self.points),
            "sample_count": sum(point["samples"] for point in self.points),
            "invalid_count": self.invalid_count,
            "min": round(min(values), 2) if values else None,
            "max": round(max(values), 2) if values else None,
            "points": self.points,
            "gaps": self.gaps,
        }


def _naive(epoch_seconds: float) -> datetime:
    return datetime.fromtimestamp(epoch_seconds, UTC).replace(tzinfo=None)


def _epoch(value: datetime) -> int:
    return int(value.replace(tzinfo=UTC).timestamp())


def auto_bucket_seconds(range_s: float, limit: int) -> int:
    """Smallest whole-second bucket that keeps the point count under the limit."""
    if limit <= 0:
        return 0
    return max(1, int(range_s / limit) + (1 if range_s % limit else 0))


def _typical_interval(timestamps: list[int]) -> int | None:
    """Smallest positive gap. A long outage must not hide later gaps."""
    if len(timestamps) < 2:
        return None
    deltas = [
        right - left
        for left, right in zip(timestamps, timestamps[1:], strict=False)
        if right > left
    ]
    if not deltas:
        return None
    return int(min(deltas))


def _gap_threshold(bucket_seconds: int, timestamps: list[int]) -> float:
    expected = bucket_seconds or _typical_interval(timestamps)
    if expected is None:
        return MIN_GAP_S
    return max(MIN_GAP_S, expected * DEFAULT_GAP_FACTOR)


def _find_gaps(points: list[dict[str, Any]], bucket_seconds: int) -> list[dict[str, float]]:
    if len(points) < 2:
        return []
    timestamps = [int(point["ts"]) for point in points]
    threshold = _gap_threshold(bucket_seconds, timestamps)
    gaps: list[dict[str, float]] = []
    for previous, current in zip(points, points[1:], strict=False):
        previous_end = int(previous.get("end_ts") or previous["ts"])
        current_start = int(current["ts"])
        if current_start - previous_end > threshold:
            gaps.append({"start": previous_end, "end": current_start})
    return gaps


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def _bucket_points(
    samples: list[tuple[int, float, float | None, str]],
    bucket_seconds: int,
) -> list[dict[str, Any]]:
    if bucket_seconds <= 0:
        return [
            {
                "kind": "sample",
                "ts": ts,
                "end_ts": None,
                "value": _round(value),
                "raw": _round(raw),
                "quality": quality,
                "samples": 1,
                "min": _round(value),
                "max": _round(value),
                "avg": _round(value),
            }
            for ts, value, raw, quality in samples
        ]

    buckets: dict[int, list[tuple[int, float, float | None, str]]] = {}
    for sample in samples:
        start = (sample[0] // bucket_seconds) * bucket_seconds
        buckets.setdefault(start, []).append(sample)

    points: list[dict[str, Any]] = []
    for start in sorted(buckets):
        items = buckets[start]
        values = [item[1] for item in items]
        raws = [item[2] for item in items if item[2] is not None]
        qualities = {item[3] for item in items}
        points.append(
            {
                "kind": "bucket",
                "ts": start,
                "end_ts": start + bucket_seconds,
                "value": _round(sum(values) / len(values)),
                "raw": _round(sum(raws) / len(raws)) if raws else None,
                "quality": qualities.pop() if len(qualities) == 1 else "mixed",
                "samples": len(items),
                "min": _round(min(values)),
                "max": _round(max(values)),
                "avg": _round(sum(values) / len(values)),
            }
        )
    return points


def build_series(
    database: Database,
    *,
    node_id: str,
    metric: str,
    start: float,
    end: float,
    bucket_seconds: int = 0,
    limit: int = DEFAULT_LIMIT,
    provenance: str = "unknown",
) -> dict[str, Any]:
    """Build one time series with separate provenance groups and real gaps."""
    if node_id not in SUPPORTED_NODE_IDS:
        raise AnalyticsError("unknown_node", f"Unknown node ID: {node_id}")
    if start >= end:
        raise AnalyticsError("invalid_range", "start must be earlier than end.")
    if end - start > MAX_RANGE_S:
        raise AnalyticsError("invalid_range", "The requested range is larger than 7 days.")
    if bucket_seconds < 0:
        raise AnalyticsError("invalid_bucket", "bucket_seconds must be zero or positive.")
    if not 1 <= limit <= MAX_LIMIT:
        raise AnalyticsError(
            "invalid_limit", f"limit must be between 1 and {MAX_LIMIT}."
        )

    start_dt = _naive(start)
    end_dt = _naive(end)
    with database.session() as session:
        rows = list(
            session.scalars(
                select(Reading)
                .where(
                    Reading.node_id == node_id,
                    Reading.metric == metric,
                    Reading.ts >= start_dt,
                    Reading.ts <= end_dt,
                )
                .order_by(Reading.ts, Reading.id)
                .limit(MAX_SOURCE_ROWS + 1)
            )
        )

    if len(rows) > MAX_SOURCE_ROWS:
        raise AnalyticsError(
            "range_too_large",
            "Too many stored readings for one request. Use a shorter range or a bucket.",
        )

    effective_bucket = bucket_seconds
    if effective_bucket == 0 and len(rows) > limit:
        effective_bucket = auto_bucket_seconds(end - start, limit)

    groups: dict[tuple, list[tuple[int, float, float | None, str]]] = {}
    invalid: dict[tuple, int] = {}
    units: dict[tuple, str] = {}
    raw_units: dict[tuple, str | None] = {}

    for row in rows:
        key = (
            row.unit,
            bool(row.calibrated),
            row.calibration_id,
            row.calibration_version,
        )
        raw_units.setdefault(key, row.raw_unit)
        units.setdefault(key, row.unit)
        if row.quality in INVALID_QUALITIES or row.value is None:
            invalid[key] = invalid.get(key, 0) + 1
            continue
        groups.setdefault(key, []).append((_epoch(row.ts), float(row.value), row.raw, row.quality))

    series: list[SeriesGroup] = []
    for key in sorted(groups, key=lambda item: (not item[1], item[0], item[2] or "")):
        unit, calibrated, calibration_id, calibration_version = key
        samples = groups[key]
        points = _bucket_points(samples, effective_bucket)
        series.append(
            SeriesGroup(
                unit=unit,
                raw_unit=raw_units.get(key),
                calibrated=calibrated,
                calibration_id=calibration_id,
                calibration_version=calibration_version,
                points=points,
                gaps=_find_gaps(points, effective_bucket),
                invalid_count=invalid.get(key, 0),
            )
        )

    payload_series = [group.as_dict() for group in series]
    timestamps = [int(point["ts"]) for group in series for point in group.points]
    return {
        "node_id": node_id,
        "metric": metric,
        "start": int(start),
        "end": int(end),
        "requested_bucket_seconds": bucket_seconds,
        "bucket_seconds": effective_bucket,
        "limit": limit,
        "gap_threshold_seconds": _gap_threshold(effective_bucket, sorted(timestamps)),
        "provenance": provenance,
        "sample_count": sum(group["sample_count"] for group in payload_series),
        "point_count": sum(group["point_count"] for group in payload_series),
        "invalid_count": sum(group["invalid_count"] for group in payload_series),
        "first_ts": min(timestamps) if timestamps else None,
        "last_ts": max(timestamps) if timestamps else None,
        "series": payload_series,
    }


# =====================================
# EVENT ANNOTATIONS
# =====================================

EVENT_LIMIT = 200


def build_events(
    database: Database,
    *,
    start: float,
    end: float,
    node_id: str | None = None,
    limit: int = EVENT_LIMIT,
) -> list[dict[str, Any]]:
    """Return real persisted events in the range. No synthetic markers."""
    if start >= end:
        raise AnalyticsError("invalid_range", "start must be earlier than end.")
    if not 1 <= limit <= 500:
        raise AnalyticsError("invalid_limit", "limit must be between 1 and 500.")

    start_dt = _naive(start)
    end_dt = _naive(end)
    events: list[dict[str, Any]] = []

    with database.session() as session:
        status_statement = select(NodeStatusEvent).where(
            NodeStatusEvent.ts >= start_dt, NodeStatusEvent.ts <= end_dt
        )
        if node_id is not None:
            status_statement = status_statement.where(NodeStatusEvent.node_id == node_id)
        for row in session.scalars(status_statement):
            events.append(
                {
                    "id": f"node-status-{row.id}",
                    "ts": _epoch(row.ts),
                    "kind": "node_status",
                    "severity": "info",
                    "title": f"{row.node_id} reported {row.state}",
                    "description": f"Persisted status transition for {row.node_id}: {row.state}.",
                    "source": "node_status_events",
                    "node_id": row.node_id,
                    "details": {"state": row.state},
                }
            )

        alert_statement = select(Alert).where(
            Alert.created_at >= start_dt, Alert.created_at <= end_dt
        )
        if node_id is not None:
            alert_statement = alert_statement.where(Alert.node_id == node_id)
        for row in session.scalars(alert_statement):
            events.append(
                {
                    "id": f"alert-created-{row.id}",
                    "ts": _epoch(row.created_at),
                    "kind": "alert",
                    "severity": row.severity,
                    "title": row.title,
                    "description": row.description,
                    "source": row.source,
                    "node_id": row.node_id,
                    "details": {
                        "alert_id": row.id,
                        "type": row.type,
                        "status": row.status,
                        "metric": row.metric,
                    },
                }
            )
        resolved_statement = select(Alert).where(
            Alert.resolved_at.is_not(None),
            Alert.resolved_at >= start_dt,
            Alert.resolved_at <= end_dt,
        )
        if node_id is not None:
            resolved_statement = resolved_statement.where(Alert.node_id == node_id)
        for row in session.scalars(resolved_statement):
            events.append(
                {
                    "id": f"alert-resolved-{row.id}",
                    "ts": _epoch(row.resolved_at),
                    "kind": "alert_resolved",
                    "severity": "info",
                    "title": f"Resolved: {row.title}",
                    "description": row.description,
                    "source": row.source,
                    "node_id": row.node_id,
                    "details": {"alert_id": row.id, "type": row.type},
                }
            )

        command_statement = select(CommandRecord).where(
            CommandRecord.ts >= start_dt, CommandRecord.ts <= end_dt
        )
        if node_id is not None:
            command_statement = command_statement.where(CommandRecord.node_id == node_id)
        for row in session.scalars(command_statement):
            events.append(
                {
                    "id": f"command-{row.cmd_id}",
                    "ts": _epoch(row.ts),
                    "kind": "command",
                    "severity": "info",
                    "title": f"{row.actuator} {row.command} on {row.node_id}",
                    "description": (
                        f"Stored command {row.cmd_id}: {row.actuator} {row.command}"
                        + (f" for {row.duration_s} s" if row.duration_s else "")
                        + f". Recorded state: {row.state}."
                    ),
                    "source": "commands",
                    "node_id": row.node_id,
                    "details": {
                        "cmd_id": row.cmd_id,
                        "state": row.state,
                        "reason": row.reason,
                        "duration_s": row.duration_s,
                    },
                }
            )

    events.sort(key=lambda item: (item["ts"], item["id"]))
    if len(events) > limit:
        events = events[-limit:]
    return events


def series_provenance(hardware: str) -> str:
    """Map the deployment setting to a provenance label. Never guesses."""
    return hardware if hardware in ("real", "sim", "mixed") else "unknown"


def now_epoch() -> float:
    return float(utcnow().replace(tzinfo=UTC).timestamp())


def metric_exists_for_node(node_id: str, metric: str, farm_metrics, reservoir_metrics) -> bool:  # noqa: ANN001
    if node_id == RESERVOIR_NODE_ID:
        return metric in reservoir_metrics
    return metric in farm_metrics


def origin_for_settings(settings: object) -> str:
    hardware = getattr(settings, "hardware", "unknown")
    return series_provenance(str(hardware))


def group_summary(series: list[Mapping[str, Any]]) -> dict[str, int]:
    """Small helper for tests and reports."""
    return {
        "series": len(series),
        "points": sum(int(item.get("point_count", 0)) for item in series),
        "invalid": sum(int(item.get("invalid_count", 0)) for item in series),
    }
