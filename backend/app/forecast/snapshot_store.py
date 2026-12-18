"""S-18 forecast snapshot persistence, actual matching and evaluation metrics.

Snapshots are captured explicitly from a forecasting cycle. Serving
``/api/forecast`` never writes snapshots, so dashboard refreshes cannot create
duplicates. Original prediction fields are immutable; later matching only
attaches actual observation fields.
"""

from __future__ import annotations

import hashlib
import logging
import math
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.app.config import SUPPORTED_FARM_IDS
from backend.app.db import Database
from backend.app.forecast.evaluation import mean_absolute_error, r_squared
from backend.app.models import ForecastSnapshot, Reading, utcnow

LOG = logging.getLogger("samanvay.forecast.snapshot")

HORIZONS: tuple[int, ...] = (1800, 3600)
SNAPSHOT_INTERVAL_S = 30 * 60.0
DEFAULT_MATCH_TOLERANCE_S = 5 * 60.0
MAX_SNAPSHOT_LIMIT = 2000
MAX_EVALUATION_LIMIT = 5000
VALID_FORECAST_STATUSES = frozenset({"valid", "out_of_range"})

MATCH_MATCHED = "MATCHED"
MATCH_AWAITING = "AWAITING_ACTUAL"
MATCH_UNMATCHED = "UNMATCHED"


def _naive(epoch_seconds: float) -> datetime:
    return datetime.fromtimestamp(epoch_seconds, UTC).replace(tzinfo=None)


def _epoch(value: datetime | None) -> int | None:
    if value is None:
        return None
    return int(value.replace(tzinfo=UTC).timestamp())


def deterministic_snapshot_id(
    farm_id: str, forecast_ts: float, horizon_s: int, target_ts: float
) -> str:
    raw = f"{farm_id}|{int(forecast_ts)}|{int(horizon_s)}|{int(target_ts)}"
    return "fs-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


def _source_label(token: str) -> str:
    value = token.upper()
    if value in ("SIMULATED", "SIM", "SYNTHETIC"):
        return "simulation"
    if value in ("REAL", "MEASURED", "HARDWARE"):
        return "hardware"
    if value == "MIXED":
        return "mixed"
    return "unknown"


def _now_epoch(forecast_service: Any, now: float | datetime | None) -> float:
    if isinstance(now, datetime):
        return float(now.replace(tzinfo=UTC).timestamp())
    if now is not None:
        return float(now)
    try:
        return float(forecast_service._clock_epoch(None))  # noqa: SLF001
    except Exception:  # noqa: BLE001 - fall back to wall clock
        return float(utcnow().replace(tzinfo=UTC).timestamp())


def capture_snapshots(
    database: Database,
    forecast_service: Any,
    *,
    now: float | datetime | None = None,
    force: bool = False,
    interval_s: float = SNAPSHOT_INTERVAL_S,
) -> dict[str, Any]:
    """Capture one forecast cycle into persistent snapshots exactly once."""
    current = _now_epoch(forecast_service, now)
    with database.session() as session:
        latest = session.scalar(
            select(ForecastSnapshot).order_by(ForecastSnapshot.forecast_created_at.desc()).limit(1)
        )
        existing_rows = list(session.scalars(select(ForecastSnapshot)))
    existing_ids = {row.id for row in existing_rows}
    existing_targets = {
        (row.farm_id, int(row.horizon_s), _epoch(row.target_timestamp)) for row in existing_rows
    }
    if (
        not force
        and latest is not None
        and current - float(_epoch(latest.forecast_created_at) or 0.0) < interval_s
    ):
        return {
            "status": "skipped_not_due",
            "captured": 0,
            "duplicates": 0,
            "skipped_unavailable": 0,
            "timestamp": int(current),
            "next_due_at": int(float(_epoch(latest.forecast_created_at) or 0.0) + interval_s),
        }

    payload = forecast_service.forecast_all(now=current)
    origin = float(payload["generated_at"])
    origin_dt = _naive(origin)
    source_label = _source_label(str(forecast_service.provenance_token))
    captured = 0
    duplicates = 0
    skipped = 0

    rows: list[ForecastSnapshot] = []
    for farm in payload.get("farms", []):
        farm_id = str(farm.get("farm_id") or "")
        if farm_id not in SUPPORTED_FARM_IDS:
            continue
        if farm.get("deployment_status") != "active":
            skipped += 2
            continue
        if farm.get("status") not in VALID_FORECAST_STATUSES:
            skipped += 2
            continue
        training_provenance = str(
            (farm.get("training_provenance") or {}).get("provenance") or "UNKNOWN"
        )
        data_quality = farm.get("data_quality") or {}
        source_reading = data_quality.get("last_input_timestamp") or farm.get(
            "last_input_timestamp"
        )
        model_version = farm.get("model_version")
        for horizon_s in HORIZONS:
            minutes = int(horizon_s // 60)
            output = farm.get(f"forecast_{minutes}m") or {}
            value = output.get("value")
            if value is None or not math.isfinite(float(value)):
                skipped += 1
                continue
            target_ts = origin + float(horizon_s)
            snapshot_id = deterministic_snapshot_id(farm_id, origin, horizon_s, target_ts)
            key = (farm_id, horizon_s, int(target_ts))
            if snapshot_id in existing_ids or key in existing_targets:
                duplicates += 1
                continue
            model_name = str(output.get("model") or "none")
            version = str(
                model_version or ("baseline" if model_name == "exponential_decay" else "unknown")
            )
            rows.append(
                ForecastSnapshot(
                    id=snapshot_id,
                    farm_id=farm_id,
                    forecast_created_at=origin_dt,
                    target_timestamp=_naive(target_ts),
                    horizon_s=horizon_s,
                    predicted_moisture=float(value),
                    model_name=model_name,
                    model_version=version,
                    training_provenance=training_provenance,
                    source_reading_timestamp=(
                        _naive(float(source_reading)) if source_reading is not None else None
                    ),
                    forecast_status=str(output.get("status") or farm.get("status") or "valid"),
                    quality_status=str(data_quality.get("quality") or "valid"),
                    source=source_label,
                    match_status=MATCH_AWAITING,
                    match_reason="TARGET_NOT_REACHED",
                )
            )
    if rows:
        try:
            with database.session() as session:
                session.add_all(rows)
            captured = len(rows)
        except IntegrityError:
            # Concurrent cycles may race; insert deterministically one at a time.
            for row in rows:
                try:
                    with database.session() as session:
                        session.add(row)
                    captured += 1
                except IntegrityError:
                    duplicates += 1
    return {
        "status": "captured" if captured else "no_new_snapshots",
        "captured": captured,
        "duplicates": duplicates,
        "skipped_unavailable": skipped,
        "timestamp": int(origin),
    }


def _eligible_readings(
    session: Any,
    *,
    farm_id: str,
    target: float,
    tolerance_s: float,
    used_timestamps: set[datetime],
    current: float,
) -> list[Reading]:
    start = _naive(target - tolerance_s)
    end = _naive(min(target + tolerance_s, current))
    rows = list(
        session.scalars(
            select(Reading)
            .where(
                Reading.node_id == farm_id,
                Reading.metric == "soil_raw",
                Reading.ts >= start,
                Reading.ts <= end,
                Reading.calibrated.is_(True),
                Reading.quality == "valid",
            )
            .order_by(Reading.ts, Reading.id)
        )
    )
    eligible = []
    for row in rows:
        if row.ts in used_timestamps:
            continue
        value = row.calibrated_value
        if value is None or not math.isfinite(float(value)) or not 0.0 <= float(value) <= 100.0:
            continue
        eligible.append(row)
    return eligible


def match_snapshots(
    database: Database,
    *,
    now: float | datetime | None = None,
    tolerance_s: float = DEFAULT_MATCH_TOLERANCE_S,
) -> dict[str, Any]:
    """Attach eligible actual observations to due snapshots within tolerance."""
    if tolerance_s < 0 or not math.isfinite(tolerance_s):
        raise ValueError("tolerance_s must be a non-negative finite number.")
    current = (
        float(now.replace(tzinfo=UTC).timestamp())
        if isinstance(now, datetime)
        else float(now)
        if now is not None
        else float(utcnow().replace(tzinfo=UTC).timestamp())
    )
    matched = awaiting = unmatched = 0
    with database.session() as session:
        snapshots = list(
            session.scalars(select(ForecastSnapshot).order_by(ForecastSnapshot.target_timestamp))
        )
        used: dict[tuple[str, int], set[datetime]] = defaultdict(set)
        for snapshot in snapshots:
            if snapshot.actual_timestamp is not None:
                used[(snapshot.farm_id, snapshot.horizon_s)].add(snapshot.actual_timestamp)
        for snapshot in snapshots:
            if snapshot.actual_moisture is not None and snapshot.match_status == MATCH_MATCHED:
                matched += 1
                continue
            target = float(_epoch(snapshot.target_timestamp) or 0.0)
            if target > current:
                snapshot.match_status = MATCH_AWAITING
                snapshot.match_reason = "TARGET_NOT_REACHED"
                awaiting += 1
                continue
            key = (snapshot.farm_id, snapshot.horizon_s)
            candidates = _eligible_readings(
                session,
                farm_id=snapshot.farm_id,
                target=target,
                tolerance_s=tolerance_s,
                used_timestamps=used[key],
                current=current,
            )
            if candidates:
                chosen = min(
                    candidates,
                    key=lambda row: (abs(float(_epoch(row.ts) or 0.0) - target), row.ts),
                )
                actual = float(chosen.calibrated_value)  # type: ignore[arg-type]
                snapshot.actual_moisture = round(actual, 4)
                snapshot.actual_timestamp = chosen.ts
                snapshot.match_distance_s = abs(float(_epoch(chosen.ts) or 0.0) - target)
                snapshot.match_status = MATCH_MATCHED
                snapshot.match_reason = "WITHIN_TOLERANCE"
                snapshot.matched_at = _naive(current)
                used[key].add(chosen.ts)
                matched += 1
            else:
                if current > target + tolerance_s:
                    snapshot.match_status = MATCH_UNMATCHED
                    snapshot.match_reason = "NO_ELIGIBLE_OBSERVATION"
                    unmatched += 1
                else:
                    snapshot.match_status = MATCH_AWAITING
                    snapshot.match_reason = "AWAITING_TARGET_OBSERVATION"
                    awaiting += 1
    return {
        "matched": matched,
        "awaiting_actual": awaiting,
        "unmatched": unmatched,
        "tolerance_s": tolerance_s,
        "timestamp": int(current),
    }


def _snapshot_dict(snapshot: ForecastSnapshot) -> dict[str, Any]:
    return {
        "id": snapshot.id,
        "farm_id": snapshot.farm_id,
        "forecast_timestamp": _epoch(snapshot.forecast_created_at),
        "target_timestamp": _epoch(snapshot.target_timestamp),
        "horizon_s": snapshot.horizon_s,
        "horizon_minutes": snapshot.horizon_s / 60.0,
        "predicted_moisture": snapshot.predicted_moisture,
        "model_name": snapshot.model_name,
        "model_version": snapshot.model_version,
        "training_provenance": snapshot.training_provenance,
        "source_reading_timestamp": _epoch(snapshot.source_reading_timestamp),
        "forecast_status": snapshot.forecast_status,
        "quality_status": snapshot.quality_status,
        "source": snapshot.source,
        "actual_moisture": snapshot.actual_moisture,
        "actual_timestamp": _epoch(snapshot.actual_timestamp),
        "match_status": snapshot.match_status,
        "match_reason": snapshot.match_reason,
        "match_distance_s": snapshot.match_distance_s,
        "matched_at": _epoch(snapshot.matched_at),
        "created_at": _epoch(snapshot.created_at),
    }


def _validate_filters(
    *,
    farm_id: str | None,
    horizon_s: int | None,
    start: float | None,
    end: float | None,
    limit: int,
    max_limit: int,
) -> None:
    if farm_id is not None and farm_id not in SUPPORTED_FARM_IDS:
        raise ValueError("Unknown farm_id.")
    if horizon_s is not None and horizon_s not in HORIZONS:
        raise ValueError("horizon_s must be 1800 or 3600.")
    if start is not None and start < 0:
        raise ValueError("start must be non-negative.")
    if end is not None and end < 0:
        raise ValueError("end must be non-negative.")
    if start is not None and end is not None and start >= end:
        raise ValueError("start must be earlier than end.")
    if not 1 <= limit <= max_limit:
        raise ValueError(f"limit must be between 1 and {max_limit}.")


def build_snapshots_payload(
    database: Database,
    *,
    farm_id: str | None = None,
    horizon_s: int | None = None,
    start: float | None = None,
    end: float | None = None,
    limit: int = 500,
) -> dict[str, Any]:
    _validate_filters(
        farm_id=farm_id,
        horizon_s=horizon_s,
        start=start,
        end=end,
        limit=limit,
        max_limit=MAX_SNAPSHOT_LIMIT,
    )
    statement = select(ForecastSnapshot)
    if farm_id is not None:
        statement = statement.where(ForecastSnapshot.farm_id == farm_id)
    if horizon_s is not None:
        statement = statement.where(ForecastSnapshot.horizon_s == horizon_s)
    if start is not None:
        statement = statement.where(ForecastSnapshot.target_timestamp >= _naive(start))
    if end is not None:
        statement = statement.where(ForecastSnapshot.target_timestamp <= _naive(end))
    statement = statement.order_by(
        ForecastSnapshot.target_timestamp.desc(), ForecastSnapshot.farm_id
    ).limit(limit)
    with database.session() as session:
        rows = list(session.scalars(statement))
        counts_statement = select(ForecastSnapshot)
        if farm_id is not None:
            counts_statement = counts_statement.where(ForecastSnapshot.farm_id == farm_id)
        if horizon_s is not None:
            counts_statement = counts_statement.where(ForecastSnapshot.horizon_s == horizon_s)
        all_rows = list(session.scalars(counts_statement))
    counts = {
        "total": len(all_rows),
        "matched": sum(1 for row in all_rows if row.match_status == MATCH_MATCHED),
        "awaiting_actual": sum(1 for row in all_rows if row.match_status == MATCH_AWAITING),
        "unmatched": sum(1 for row in all_rows if row.match_status == MATCH_UNMATCHED),
    }
    snapshots = [_snapshot_dict(row) for row in rows]
    snapshots.sort(key=lambda item: (item["target_timestamp"], item["farm_id"]))
    return {
        "generated_at": int(utcnow().replace(tzinfo=UTC).timestamp()),
        "count": len(snapshots),
        "counts": counts,
        "filters": {
            "farm_id": farm_id,
            "horizon_s": horizon_s,
            "start": int(start) if start is not None else None,
            "end": int(end) if end is not None else None,
            "limit": limit,
        },
        "status": "available" if snapshots else "unavailable",
        "reason": None if snapshots else "NO_FORECAST_SNAPSHOTS",
        "snapshots": snapshots,
    }


def _group_metrics(rows: list[ForecastSnapshot]) -> list[dict[str, Any]]:
    grouped: dict[tuple, list[ForecastSnapshot]] = defaultdict(list)
    for row in rows:
        grouped[
            (
                row.farm_id,
                row.horizon_s,
                row.training_provenance,
                row.source,
                row.model_name,
                row.model_version or "",
            )
        ].append(row)
    groups: list[dict[str, Any]] = []
    for key in sorted(grouped):
        items = sorted(grouped[key], key=lambda row: (row.target_timestamp, row.id))
        farm_id, horizon_s, provenance, source, model_name, model_version = key
        actual = [float(row.actual_moisture) for row in items]  # type: ignore[arg-type]
        predicted = [float(row.predicted_moisture) for row in items]
        groups.append(
            {
                "farm_id": farm_id,
                "horizon_s": horizon_s,
                "horizon_minutes": horizon_s / 60.0,
                "training_provenance": provenance,
                "source": source,
                "model_name": model_name,
                "model_version": model_version or None,
                "sample_count": len(items),
                "mae": mean_absolute_error(actual, predicted),
                "r2": r_squared(actual, predicted),
                "interval_start": _epoch(items[0].target_timestamp),
                "interval_end": _epoch(items[-1].target_timestamp),
                "status": "valid",
                "reason": None,
            }
        )
    return groups


def build_evaluation_payload(
    database: Database,
    *,
    farm_id: str | None = None,
    horizon_s: int | None = None,
    start: float | None = None,
    end: float | None = None,
    now: float | datetime | None = None,
    tolerance_s: float = DEFAULT_MATCH_TOLERANCE_S,
    limit: int = 1000,
    match: bool = True,
) -> dict[str, Any]:
    _validate_filters(
        farm_id=farm_id,
        horizon_s=horizon_s,
        start=start,
        end=end,
        limit=limit,
        max_limit=MAX_EVALUATION_LIMIT,
    )
    matching: dict[str, Any] | None = None
    if match:
        matching = match_snapshots(database, now=now, tolerance_s=tolerance_s)
    statement = select(ForecastSnapshot)
    if farm_id is not None:
        statement = statement.where(ForecastSnapshot.farm_id == farm_id)
    if horizon_s is not None:
        statement = statement.where(ForecastSnapshot.horizon_s == horizon_s)
    if start is not None:
        statement = statement.where(ForecastSnapshot.target_timestamp >= _naive(start))
    if end is not None:
        statement = statement.where(ForecastSnapshot.target_timestamp <= _naive(end))
    statement = statement.order_by(ForecastSnapshot.target_timestamp, ForecastSnapshot.farm_id)
    with database.session() as session:
        rows = list(session.scalars(statement))
    all_counts = {
        "total": len(rows),
        "matched": sum(1 for row in rows if row.match_status == MATCH_MATCHED),
        "awaiting_actual": sum(1 for row in rows if row.match_status == MATCH_AWAITING),
        "unmatched": sum(1 for row in rows if row.match_status == MATCH_UNMATCHED),
    }
    matched_rows = [
        row
        for row in rows
        if row.match_status == MATCH_MATCHED
        and row.actual_moisture is not None
        and row.actual_timestamp is not None
    ]
    groups = _group_metrics(matched_rows)
    matches = [_snapshot_dict(row) for row in matched_rows[-limit:]]
    status = "available" if matched_rows else "unavailable"
    reason = None
    if not rows:
        reason = "NO_FORECAST_SNAPSHOTS"
    elif not matched_rows:
        reason = "NO_MATCHED_OBSERVATIONS"
    generated = (
        float(now.replace(tzinfo=UTC).timestamp())
        if isinstance(now, datetime)
        else float(now)
        if now is not None
        else float((matching or {}).get("timestamp") or utcnow().replace(tzinfo=UTC).timestamp())
    )
    return {
        "generated_at": int(generated),
        "status": status,
        "reason": reason,
        "counts": all_counts,
        "matching": matching,
        "filters": {
            "farm_id": farm_id,
            "horizon_s": horizon_s,
            "start": int(start) if start is not None else None,
            "end": int(end) if end is not None else None,
            "limit": limit,
            "tolerance_s": tolerance_s,
        },
        "groups": groups,
        "matches": matches,
        "offline_validation": [],
    }


def offline_validation_for(
    forecast_service: Any,
    *,
    farm_id: str | None = None,
    horizon_s: int | None = None,
) -> list[dict[str, Any]]:
    """Return S-17 offline validation metrics without recalculating models."""
    if forecast_service is None:
        return []
    try:
        artifacts = forecast_service.artifacts_snapshot()
    except Exception:  # noqa: BLE001 - keep the endpoint available
        LOG.exception("Could not read offline validation artifacts")
        return []
    output: list[dict[str, Any]] = []
    for artifact_farm, meta in sorted(artifacts.items()):
        if farm_id is not None and artifact_farm != farm_id:
            continue
        validation = meta.get("validation_metrics") or {}
        selected = meta.get("selected_models") or {}
        provenance = str(meta.get("provenance") or "UNKNOWN")
        for key, metrics in validation.items():
            try:
                h_s = int(key)
            except TypeError, ValueError:
                continue
            if horizon_s is not None and h_s != horizon_s:
                continue
            chosen = (selected.get(str(h_s)) or {}).get("model") or "none"
            model_metrics = metrics.get(chosen) if isinstance(metrics, dict) else None
            if model_metrics is None and isinstance(metrics, dict):
                model_metrics = metrics.get("ridge")
            persistence = metrics.get("persistence") if isinstance(metrics, dict) else None
            if not isinstance(model_metrics, dict):
                continue
            output.append(
                {
                    "farm_id": artifact_farm,
                    "horizon_s": h_s,
                    "horizon_minutes": h_s / 60.0,
                    "model_name": str(model_metrics.get("model_name") or chosen),
                    "model_version": meta.get("version"),
                    "training_provenance": provenance,
                    "evaluation_source": "offline_synthetic_validation"
                    if provenance.upper() in ("SYNTHETIC", "SIMULATED", "SIM")
                    else "offline_validation",
                    "sample_count": int(model_metrics.get("sample_count") or 0),
                    "mae": model_metrics.get("mae"),
                    "r2": model_metrics.get("r2"),
                    "interval_start": model_metrics.get("interval_start"),
                    "interval_end": model_metrics.get("interval_end"),
                    "persistence_baseline": persistence,
                    "trained_at": meta.get("trained_at"),
                    "status": "available",
                }
            )
    return output
