"""S-20 reservoir net-flow estimator and time-to-reserve-floor forecast.

Deterministic, read-only forecast service. It calibrates no measurements and
consumes S-08 calibrated ``%`` readings. It never converts percentage to litres
without a validated level-volume mapping. It attributes completed pump commands
only and never adds pump volume to the measured depletion trend. It exposes
honest UNKNOWN expected refill unless a configured provider exists. It implements
the S-15 ``ForecastProvider`` protocol; drought activation stays in
``ControlService`` and this module never issues pump commands.
"""

from __future__ import annotations

import logging
import math
import statistics
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Protocol

import yaml
from sqlalchemy import select

from backend.app.calibration import (
    FRESHNESS_THRESHOLD_S,
    QUALITY_VALID,
    RESERVOIR_LEVEL,
)
from backend.app.config import REPO_ROOT
from backend.app.db import Database
from backend.app.models import CommandRecord, Reading, utcnow
from backend.app.pack_config import load_allocation_policy
from backend.app.state import WorldState

LOG = logging.getLogger("samanvay.forecast.reservoir")

S20_VERSION = "1.0.0"

DEFAULT_WINDOW_S = 60 * 60.0
DEFAULT_HORIZON_H = 48.0
DEFAULT_MIN_DEPLETION_PP_PER_H = 0.1
MIN_OBSERVATIONS = 4
MIN_OBSERVATION_SPAN_S = 600.0
BIN_S = 60.0
COMPLETION_GRACE_S = 10.0
RESIDUAL_MAD_LIMIT_PP = 2.0
MAX_ABS_RATE_PP_PER_H = 100.0
METHOD = "theil_sen_60min_median_bins"

SUPPORTED_GEOMETRIES = ("tabular", "piecewise_linear", "constant_cross_section")

STATUS_VALID = "valid"
STATUS_STABLE = "stable"
STATUS_INCREASING = "increasing"
STATUS_BEYOND_HORIZON = "beyond_horizon"
STATUS_REACHED = "reserve_floor_reached"
STATUS_UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class VolumeMappingPoint:
    level_pct: float
    volume_l: float


@dataclass(frozen=True)
class ReservoirVolumeMapping:
    reservoir_id: str
    version: str
    points: tuple[VolumeMappingPoint, ...]

    def volume_l(self, level_pct: float) -> float:
        """Piecewise-linear interpolation. Rejects extrapolation."""
        value = float(level_pct)
        if not math.isfinite(value):
            raise ValueError("INVALID_LEVEL")
        if value < self.points[0].level_pct or value > self.points[-1].level_pct:
            raise ValueError("EXTRAPOLATION_REJECTED")
        for left, right in zip(self.points, self.points[1:], strict=False):
            if left.level_pct <= value <= right.level_pct:
                if right.level_pct == left.level_pct:
                    return left.volume_l
                ratio = (value - left.level_pct) / (right.level_pct - left.level_pct)
                return left.volume_l + ratio * (right.volume_l - left.volume_l)
        return self.points[-1].volume_l


@dataclass(frozen=True)
class ForecastConfig:
    reservoir_id: str
    reserve_floor_pct: float
    reserve_floor_source: str
    horizon_h: float
    window_s: float
    min_depletion_pp_per_h: float
    volume_mapping: ReservoirVolumeMapping | None
    error: str | None = None
    mapping_error: str | None = None
    pack_version: str | None = None


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _load_volume_mapping(
    raw: Any, reservoir_id: str
) -> tuple[ReservoirVolumeMapping | None, str | None]:
    if raw is None:
        return None, "VOLUME_MAPPING_NOT_CONFIGURED"
    if not isinstance(raw, Mapping):
        return None, "INVALID_VOLUME_MAPPING"
    if "geometry" in raw:
        geometry = str(raw.get("geometry") or "").strip().lower()
        if geometry not in SUPPORTED_GEOMETRIES:
            return None, "UNSUPPORTED_VOLUME_GEOMETRY"
    version = str(raw.get("version") or "").strip()
    mapped_reservoir = str(raw.get("reservoir_id") or "").strip()
    if not version or not mapped_reservoir:
        return None, "INVALID_VOLUME_MAPPING"
    if mapped_reservoir != reservoir_id:
        return None, "VOLUME_MAPPING_RESERVOIR_MISMATCH"
    raw_points = raw.get("points")
    if not isinstance(raw_points, list) or len(raw_points) < 2:
        return None, "INVALID_VOLUME_MAPPING"
    points: list[VolumeMappingPoint] = []
    for item in raw_points:
        if not isinstance(item, Mapping):
            return None, "INVALID_VOLUME_MAPPING"
        level = _finite(item.get("level_pct"))
        volume = _finite(item.get("volume_l"))
        if level is None or volume is None:
            return None, "INVALID_VOLUME_MAPPING"
        if level < 0.0 or level > 100.0 or volume < 0.0:
            return None, "INVALID_VOLUME_MAPPING"
        if points and (level <= points[-1].level_pct or volume < points[-1].volume_l):
            return None, "INVALID_VOLUME_GEOMETRY"
        points.append(VolumeMappingPoint(level_pct=level, volume_l=volume))
    return (
        ReservoirVolumeMapping(
            reservoir_id=mapped_reservoir,
            version=version,
            points=tuple(points),
        ),
        None,
    )


def _config_error(reservoir_id: str, error: str) -> ForecastConfig:
    return ForecastConfig(
        reservoir_id=reservoir_id,
        reserve_floor_pct=0.0,
        reserve_floor_source="invalid",
        horizon_h=DEFAULT_HORIZON_H,
        window_s=DEFAULT_WINDOW_S,
        min_depletion_pp_per_h=DEFAULT_MIN_DEPLETION_PP_PER_H,
        volume_mapping=None,
        error=error,
        mapping_error="VOLUME_MAPPING_NOT_CONFIGURED",
    )


def load_forecast_config(pack: str, reservoir_id: str) -> ForecastConfig:
    """Load reservoir forecast settings from the active pack, safely."""
    try:
        path = REPO_ROOT / "packs" / f"{pack}.yaml"
        if not path.exists():
            return _config_error(reservoir_id, "PACK_NOT_FOUND")
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        resource = raw.get("resource") if isinstance(raw, Mapping) else None
        if not isinstance(resource, Mapping):
            return _config_error(reservoir_id, "RESERVOIR_CONFIGURATION_INVALID")
        forecast_raw = resource.get("reservoir_forecast")
        forecast_raw = forecast_raw if isinstance(forecast_raw, Mapping) else {}
        if "reserve_floor_pct" in resource:
            floor = _finite(resource.get("reserve_floor_pct"))
            floor_source = "reserve_floor_pct"
        else:
            floor = _finite(resource.get("min_level_pct"))
            floor_source = "min_level_pct"
        if floor is None or floor < 0.0 or floor >= 100.0:
            return _config_error(reservoir_id, "INVALID_RESERVE_FLOOR")
        horizon = _finite(forecast_raw.get("horizon_h"))
        horizon = DEFAULT_HORIZON_H if horizon is None else horizon
        if horizon <= 0.0 or horizon > 168.0:
            return _config_error(reservoir_id, "INVALID_HORIZON")
        window_minutes = _finite(forecast_raw.get("window_minutes"))
        window_minutes = 60.0 if window_minutes is None else window_minutes
        if window_minutes < 5.0 or window_minutes > 1440.0:
            return _config_error(reservoir_id, "INVALID_WINDOW")
        min_dep = _finite(forecast_raw.get("min_depletion_pp_per_hour"))
        min_dep = DEFAULT_MIN_DEPLETION_PP_PER_H if min_dep is None else min_dep
        if min_dep < 0.0:
            return _config_error(reservoir_id, "INVALID_DEPLETION_THRESHOLD")
        mapping_raw = resource.get("volume_mapping")
        if mapping_raw is None:
            mapping_raw = forecast_raw.get("volume_mapping")
        mapping, mapping_error = _load_volume_mapping(mapping_raw, reservoir_id)
        return ForecastConfig(
            reservoir_id=reservoir_id,
            reserve_floor_pct=floor,
            reserve_floor_source=floor_source,
            horizon_h=horizon,
            window_s=window_minutes * 60.0,
            min_depletion_pp_per_h=min_dep,
            volume_mapping=mapping,
            mapping_error=mapping_error,
            pack_version=str(raw.get("version") or "") or None,
        )
    except Exception:  # noqa: BLE001 - never leak parser exceptions
        LOG.exception("Reservoir forecast configuration could not be loaded")
        return _config_error(reservoir_id, "RESERVOIR_CONFIGURATION_INVALID")


class RefillProvider(Protocol):
    def __call__(self, *, reservoir_id: str, now: float) -> Mapping[str, Any] | None: ...


def _epoch(value: datetime) -> float:
    return float(value.replace(tzinfo=UTC).timestamp())


def _naive(epoch_seconds: float) -> datetime:
    return datetime.fromtimestamp(epoch_seconds, UTC).replace(tzinfo=None)


def _iso(epoch_seconds: float | None) -> str | None:
    if epoch_seconds is None:
        return None
    return datetime.fromtimestamp(epoch_seconds, UTC).isoformat()


@dataclass(frozen=True)
class _Sample:
    ts: float
    level: float
    ts_int: int


def _theil_sen(points: list[tuple[float, float]]) -> float | None:
    slopes: list[float] = []
    for i in range(len(points)):
        for j in range(i + 1, len(points)):
            dt = points[j][0] - points[i][0]
            if dt > 0:
                slopes.append((points[j][1] - points[i][1]) / dt)
    if not slopes:
        return None
    return float(statistics.median(slopes))


def _median_bins(samples: list[_Sample]) -> list[_Sample]:
    bins: dict[int, list[_Sample]] = {}
    for sample in samples:
        key = int(math.floor(sample.ts / BIN_S))
        bins.setdefault(key, []).append(sample)
    binned: list[_Sample] = []
    for key in sorted(bins):
        group = bins[key]
        ts_int = int(round(statistics.fmean(item.ts for item in group)))
        level = float(statistics.median(item.level for item in group))
        binned.append(_Sample(ts=ts_int, level=level, ts_int=ts_int))
    return binned


class ReservoirForecastService:
    """S-20 forecast service implementing the S-15 ForecastProvider protocol."""

    implemented = True

    def __init__(
        self,
        database: Database,
        state: WorldState,
        *,
        clock: Callable[[], datetime] = utcnow,
        events: Any | None = None,
        hardware: str = "unknown",
        config_loader: Callable[[str, str], ForecastConfig] | None = None,
        refill_provider: RefillProvider | None = None,
        freshness_s: float = FRESHNESS_THRESHOLD_S,
    ) -> None:
        self.database = database
        self.state = state
        self.clock = clock
        self.events = events
        self.hardware = hardware
        self.config_loader = config_loader or load_forecast_config
        self.refill_provider = refill_provider
        self.freshness_s = float(freshness_s)
        self._lock = threading.RLock()
        self._latest: dict[str, Any] | None = None
        self._event_signature: str | None = None
        self.control: Any | None = None

    def _now(self) -> float:
        value = self.clock()
        if isinstance(value, (int, float)):
            return float(value)
        return _epoch(value)

    def set_control(self, control: Any) -> None:
        """Attach the S-15 control service for a read-only drought relationship."""
        self.control = control

    def _drought_snapshot(self) -> dict[str, Any] | None:
        if self.control is None:
            return None
        try:
            payload = self.control.drought_status()
        except Exception:  # noqa: BLE001
            return None
        return dict(payload) if isinstance(payload, Mapping) else None

    def _mapping_block(
        self, config: ForecastConfig, mapping: ReservoirVolumeMapping | None
    ) -> dict[str, Any]:
        reason = None
        if mapping is None:
            reason = config.mapping_error or "VOLUME_MAPPING_NOT_CONFIGURED"
        return {
            "available": mapping is not None,
            "version": mapping.version if mapping else None,
            "reservoir_id": mapping.reservoir_id if mapping else None,
            "pack_version": config.pack_version,
            "units": "litres" if mapping else None,
            "reason": reason,
        }

    def _base(
        self,
        now: float,
        config: ForecastConfig,
        mapping: ReservoirVolumeMapping | None,
        *,
        status: str = STATUS_UNAVAILABLE,
        reason: str,
        current_level: float | None = None,
        current_ts: int | None = None,
        sample_count: int = 0,
        span_s: float = 0.0,
        stale: bool = False,
        data_quality: str = "UNKNOWN",
        stats: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "version": S20_VERSION,
            "method": METHOD,
            "reservoir_id": config.reservoir_id,
            "generated_at": int(now),
            "generated_at_iso": _iso(now),
            "last_update": int(now),
            "last_update_iso": _iso(now),
            "status": status,
            "available": False,
            "trustworthy": False,
            "reason": reason,
            "reason_code": reason,
            "reason_detail": None,
            "configuration_error": config.error,
            "reserve_floor_pct": (
                round(config.reserve_floor_pct, 3) if config.error is None else None
            ),
            "reserve_floor_source": config.reserve_floor_source,
            "reserve_floor": {
                "level_pct": round(config.reserve_floor_pct, 3) if config.error is None else None,
                "source": config.reserve_floor_source,
                "basis": "calibrated_percentage",
            },
            "horizon_h": config.horizon_h,
            "window_minutes": round(config.window_s / 60.0, 2),
            "current_level_pct": (round(current_level, 2) if current_level is not None else None),
            "current_level_timestamp": current_ts,
            "current_level_iso": _iso(current_ts),
            "input_timestamp": current_ts,
            "input_age_s": (
                round(max(0.0, now - current_ts), 1) if current_ts is not None else None
            ),
            "input_timestamps": [current_ts] if current_ts is not None else [],
            "data_quality": data_quality,
            "stale": stale,
            "sample_count": sample_count,
            "observation_window_s": round(span_s, 1),
            "observation_span_s": round(span_s, 1),
            "rate_unit": "pp_per_hour",
            "depletion_rate_pp_per_hour": None,
            "net_depletion_rate_pp_per_hour": None,
            "net_depletion_rate_unit": "pp_per_hour",
            "depletion_rate": None,
            "litres_per_hour": None,
            "volume_basis": "percentage",
            "volume_mapping": self._mapping_block(config, mapping),
            "time_to_floor_hours": None,
            "estimated_hours_to_reserve_floor": None,
            "crossing_timestamp": None,
            "crossing_timestamp_iso": None,
            "crossing_iso": None,
            "horizon_exceeded": False,
            "confidence": "unavailable",
            "residual_mad_pp": None,
            "trend_unstable": False,
            "predicts_reserve_breach": False,
            "predicts_reserve_floor_breach": False,
            "predicts_reserve_breach_before_refill": False,
            "drought_decision": False,
            "decision_reason": "FORECAST_UNAVAILABLE",
            "no_known_refill": False,
            "drought": self._drought_snapshot(),
            "expected_refill": {
                "available": False,
                "status": "UNKNOWN",
                "expected_refill_at": None,
                "expected_refill_iso": None,
                "source": None,
                "evidence": None,
                "reason": "REFILL_UNKNOWN",
            },
            "replenishment": {
                "observed_in_measured_trend": True,
                "refill_within_window": None,
            },
            "pump": {
                "completed_commands": 0,
                "incomplete_commands_ignored": 0,
                "gross_consumption_l": None,
                "gross_consumption_complete": True,
                "litres_per_hour": None,
                "unknown_flow_commands": 0,
                "attribution": [],
                "crosscheck": {
                    "available": False,
                    "reason": config.mapping_error or "VOLUME_MAPPING_NOT_CONFIGURED",
                },
                "double_counting_prevented": True,
                "counted_in_depletion_rate": False,
            },
            "sampling": {
                "required_samples": MIN_OBSERVATIONS,
                "required_span_s": MIN_OBSERVATION_SPAN_S,
                "bin_s": BIN_S,
                **(stats or {}),
            },
        }

    def _load_samples(
        self, reservoir_id: str, now: float, window_s: float
    ) -> tuple[Reading | None, list[Reading]]:
        metric = RESERVOIR_LEVEL.metric
        with self.database.session() as session:
            latest = session.scalars(
                select(Reading)
                .where(
                    Reading.node_id == reservoir_id,
                    Reading.metric == metric,
                    Reading.ts <= _naive(now),
                )
                .order_by(Reading.ts.desc(), Reading.id.desc())
                .limit(1)
            ).first()
            rows = list(
                session.scalars(
                    select(Reading)
                    .where(
                        Reading.node_id == reservoir_id,
                        Reading.metric == metric,
                        Reading.ts >= _naive(now - window_s),
                        Reading.ts <= _naive(now),
                    )
                    .order_by(Reading.ts.asc(), Reading.id.asc())
                )
            )
        return latest, rows

    @staticmethod
    def _row_valid(row: Reading) -> tuple[bool, str | None]:
        value = _finite(row.calibrated_value)
        if value is None:
            return False, "RESERVOIR_UNCALIBRATED"
        if row.calibrated_unit != RESERVOIR_LEVEL.output_unit:
            return False, "RESERVOIR_UNCALIBRATED"
        if value < 0.0 or value > 100.0:
            return False, "RESERVOIR_OUT_OF_RANGE"
        if row.quality == "BAD":
            return False, "RESERVOIR_OUT_OF_RANGE"
        if row.quality != QUALITY_VALID:
            return False, "RESERVOIR_INVALID_READING"
        return True, None

    def _expected_refill(self, reservoir_id: str, now: float) -> dict[str, Any]:
        base = {
            "available": False,
            "status": "UNKNOWN",
            "expected_refill_at": None,
            "expected_refill_iso": None,
            "source": None,
            "evidence": None,
            "reason": "REFILL_UNKNOWN",
        }
        if self.refill_provider is None:
            return base
        try:
            raw = self.refill_provider(reservoir_id=reservoir_id, now=now)
        except Exception:  # noqa: BLE001
            LOG.exception("Expected refill provider failed")
            base["reason"] = "REFILL_PROVIDER_ERROR"
            return base
        if not isinstance(raw, Mapping):
            return base
        if raw.get("available") is False:
            reason = raw.get("reason")
            base["reason"] = str(reason) if reason else "REFILL_UNKNOWN"
            if raw.get("source"):
                base["source"] = str(raw.get("source"))
            if raw.get("evidence") is not None:
                base["evidence"] = raw.get("evidence")
            return base
        at = _finite(raw.get("expected_refill_at"))
        if at is None:
            base["reason"] = "REFILL_TIME_INVALID"
            return base
        if at <= now:
            base["reason"] = "REFILL_TIME_NOT_FUTURE"
            return base
        source = raw.get("source")
        if not isinstance(source, str) or not source.strip():
            base["reason"] = "REFILL_SOURCE_MISSING"
            return base
        return {
            "available": True,
            "status": "AVAILABLE",
            "expected_refill_at": int(at),
            "expected_refill_iso": _iso(at),
            "source": source,
            "evidence": raw.get("evidence"),
            "reason": None,
        }

    def _pump_attribution(
        self,
        *,
        now: float,
        window_start: float,
        config: ForecastConfig,
        mapping: ReservoirVolumeMapping | None,
        samples: list[_Sample],
        current_level: float,
    ) -> dict[str, Any]:
        base: dict[str, Any] = {
            "completed_commands": 0,
            "incomplete_commands_ignored": 0,
            "gross_consumption_l": None,
            "gross_consumption_complete": True,
            "litres_per_hour": None,
            "unknown_flow_commands": 0,
            "attribution": [],
            "crosscheck": {
                "available": False,
                "reason": config.mapping_error or "VOLUME_MAPPING_NOT_CONFIGURED",
            },
            "double_counting_prevented": True,
            "counted_in_depletion_rate": False,
        }
        farm_ids = list(getattr(self.state, "active_farm_ids", []) or [])
        if not farm_ids:
            return base
        try:
            with self.database.session() as session:
                rows = list(
                    session.scalars(
                        select(CommandRecord)
                        .where(
                            CommandRecord.node_id.in_(farm_ids),
                            CommandRecord.actuator == "pump",
                            CommandRecord.command == "on",
                            CommandRecord.ts >= _naive(window_start - 7200.0),
                            CommandRecord.ts <= _naive(now),
                        )
                        .order_by(CommandRecord.ts.asc(), CommandRecord.cmd_id.asc())
                    )
                )
        except Exception:  # noqa: BLE001
            LOG.exception("Pump command history could not be read")
            base["crosscheck"]["reason"] = "COMMAND_HISTORY_UNAVAILABLE"
            return base

        flows: dict[str, float] = {}
        policy_error: str | None = None
        try:
            policy = load_allocation_policy(self.state.pack)
            if getattr(policy, "error", None):
                policy_error = "ALLOCATION_POLICY_INVALID"
            else:
                consumers = getattr(policy, "consumers", None)
                for node_id in farm_ids:
                    consumer = consumers.get(node_id) if isinstance(consumers, Mapping) else None
                    flow = _finite(getattr(consumer, "flow_lps", None))
                    if flow is not None and flow > 0.0:
                        flows[node_id] = flow
        except Exception:  # noqa: BLE001
            LOG.exception("Pump flow calibration could not be loaded")
            policy_error = "FLOW_CALIBRATION_UNAVAILABLE"

        attribution: list[dict[str, Any]] = []
        completed = 0
        incomplete = 0
        unknown_flow = 0
        total_l = 0.0
        all_have_flow = True
        for row in rows:
            state_name = (row.lifecycle_status or row.state or "").upper()
            if state_name != "DONE":
                incomplete += 1
                if len(attribution) < 20:
                    attribution.append(
                        {
                            "command_id": row.cmd_id,
                            "node_id": row.node_id,
                            "lifecycle_status": row.lifecycle_status,
                            "state": row.state,
                            "counted": False,
                            "reason": "COMMAND_NOT_COMPLETED",
                        }
                    )
                continue
            started = row.started_at
            completed_at = row.completed_at
            if started is None or completed_at is None:
                incomplete += 1
                if len(attribution) < 20:
                    attribution.append(
                        {
                            "command_id": row.cmd_id,
                            "node_id": row.node_id,
                            "lifecycle_status": row.lifecycle_status,
                            "state": row.state,
                            "counted": False,
                            "reason": "COMPLETION_TIME_UNTRUSTWORTHY",
                        }
                    )
                continue
            start_s = _epoch(started)
            end_s = _epoch(completed_at)
            duration_s = end_s - start_s
            requested = _finite(row.duration_s)
            if (
                duration_s <= 0.0
                or end_s < window_start
                or start_s > now
                or (
                    requested is not None
                    and requested >= 0.0
                    and duration_s > requested + COMPLETION_GRACE_S
                )
            ):
                incomplete += 1
                if len(attribution) < 20:
                    attribution.append(
                        {
                            "command_id": row.cmd_id,
                            "node_id": row.node_id,
                            "lifecycle_status": row.lifecycle_status,
                            "state": row.state,
                            "counted": False,
                            "reason": "COMPLETION_TIME_UNTRUSTWORTHY",
                        }
                    )
                continue
            completed += 1
            overlap_s = max(0.0, min(end_s, now) - max(start_s, window_start))
            flow = flows.get(row.node_id)
            entry: dict[str, Any] = {
                "command_id": row.cmd_id,
                "node_id": row.node_id,
                "started_at": int(start_s),
                "completed_at": int(end_s),
                "duration_s": round(duration_s, 3),
                "overlap_s": round(overlap_s, 3),
                "flow_lps": flow,
                "counted": True,
            }
            if flow is None:
                unknown_flow += 1
                all_have_flow = False
                entry["volume_l"] = None
                entry["reason"] = policy_error or "UNKNOWN_FLOW_CALIBRATION"
            else:
                volume = flow * overlap_s
                entry["volume_l"] = round(volume, 3)
                entry["reason"] = None
                total_l += volume
            if len(attribution) < 20:
                attribution.append(entry)

        base["completed_commands"] = completed
        base["incomplete_commands_ignored"] = incomplete
        base["unknown_flow_commands"] = unknown_flow
        base["attribution"] = attribution
        base["gross_consumption_complete"] = all_have_flow
        if not all_have_flow:
            base["gross_consumption_l"] = None
            base["litres_per_hour"] = None
        elif completed > 0:
            span_h = max(
                1e-6,
                ((samples[-1].ts - samples[0].ts) if len(samples) >= 2 else now - window_start)
                / 3600.0,
            )
            base["gross_consumption_l"] = round(total_l, 3)
            base["litres_per_hour"] = round(total_l / span_h, 3)
        else:
            base["gross_consumption_l"] = 0.0
            base["litres_per_hour"] = 0.0

        if mapping is None:
            return base
        if not all_have_flow:
            base["crosscheck"] = {
                "available": False,
                "reason": policy_error or "UNKNOWN_FLOW_CALIBRATION",
            }
            return base
        try:
            start_level = samples[0].level
            start_volume = mapping.volume_l(start_level)
            current_volume = mapping.volume_l(current_level)
        except ValueError as exc:
            base["crosscheck"] = {"available": False, "reason": str(exc)}
            return base
        observed_drop_l = start_volume - current_volume
        disagreement_l = observed_drop_l - total_l
        if disagreement_l > 0.5:
            interpretation = "measured_drop_exceeds_pump_consumption"
        elif disagreement_l < -0.5:
            interpretation = "pump_consumption_exceeds_measured_drop"
        else:
            interpretation = "consistent_within_tolerance"
        base["crosscheck"] = {
            "available": True,
            "reason": None,
            "window_start_level_pct": round(start_level, 3),
            "current_level_pct": round(current_level, 3),
            "observed_level_drop_pp": round(start_level - current_level, 3),
            "observed_volume_drop_l": round(observed_drop_l, 3),
            "expected_pump_consumption_l": round(total_l, 3),
            "disagreement_l": round(disagreement_l, 3),
            "interpretation": interpretation,
            "mapping_version": mapping.version,
            "note": "Cross-check only; pump volume is never added to measured depletion.",
        }
        return base

    def _store(self, payload: dict[str, Any]) -> None:
        with self._lock:
            self._latest = payload

    def latest(self) -> dict[str, Any] | None:
        with self._lock:
            return dict(self._latest) if self._latest is not None else None

    def forecast(self, now: float | None = None) -> dict[str, Any]:
        """Compute the current deterministic forecast payload."""
        now_s = self._now() if now is None else float(now)
        reservoir_id = getattr(self.state, "reservoir_node_id", None) or "reservoir"
        config = self.config_loader(self.state.pack, reservoir_id)
        mapping = config.volume_mapping
        if mapping is not None and mapping.reservoir_id != reservoir_id:
            mapping = None
            config = ForecastConfig(
                reservoir_id=config.reservoir_id,
                reserve_floor_pct=config.reserve_floor_pct,
                reserve_floor_source=config.reserve_floor_source,
                horizon_h=config.horizon_h,
                window_s=config.window_s,
                min_depletion_pp_per_h=config.min_depletion_pp_per_h,
                volume_mapping=None,
                error=config.error,
                mapping_error="VOLUME_MAPPING_RESERVOIR_MISMATCH",
                pack_version=config.pack_version,
            )
        if config.error is None and (
            config.reserve_floor_pct < 0.0 or config.reserve_floor_pct >= 100.0
        ):
            config = replace(config, error="INVALID_RESERVE_FLOOR")
        if config.error is not None:
            payload = self._base(
                now_s,
                config,
                mapping,
                reason=config.error,
                data_quality="INVALID_CONFIGURATION",
            )
            self._store(payload)
            return payload

        try:
            latest, rows = self._load_samples(reservoir_id, now_s, config.window_s)
        except Exception:  # noqa: BLE001
            LOG.exception("Reservoir telemetry could not be read")
            payload = self._base(now_s, config, mapping, reason="TELEMETRY_READ_FAILED")
            self._store(payload)
            return payload

        if latest is None:
            payload = self._base(
                now_s,
                config,
                mapping,
                reason="NO_RESERVOIR_OBSERVATIONS",
                data_quality="MISSING",
            )
            self._store(payload)
            return payload

        latest_ts = _epoch(latest.ts)
        latest_ts_int = int(latest_ts)
        latest_level = _finite(latest.calibrated_value)
        latest_valid, latest_reason = self._row_valid(latest)
        if not latest_valid:
            payload = self._base(
                now_s,
                config,
                mapping,
                reason=latest_reason or "RESERVOIR_INVALID_READING",
                current_level=(latest_level if latest_reason == "RESERVOIR_OUT_OF_RANGE" else None),
                current_ts=latest_ts_int,
                data_quality="INVALID",
            )
            self._store(payload)
            return payload
        assert latest_level is not None
        if max(0.0, now_s - latest_ts) > self.freshness_s:
            payload = self._base(
                now_s,
                config,
                mapping,
                reason="RESERVOIR_STALE",
                current_level=latest_level,
                current_ts=latest_ts_int,
                sample_count=1,
                stale=True,
                data_quality="STALE",
            )
            self._store(payload)
            return payload

        revision = latest.calibration_version
        samples: list[_Sample] = []
        filtered_out = 0
        for row in rows:
            ok, _ = self._row_valid(row)
            ts = _epoch(row.ts)
            if not ok or (revision is not None and row.calibration_version != revision):
                filtered_out += 1
                continue
            level = _finite(row.calibrated_value)
            if level is None:
                filtered_out += 1
                continue
            samples.append(_Sample(ts=ts, level=level, ts_int=int(ts)))
        samples.sort(key=lambda item: item.ts)
        if not samples or samples[-1].ts_int != latest_ts_int:
            samples.append(_Sample(ts=latest_ts, level=latest_level, ts_int=latest_ts_int))
            samples.sort(key=lambda item: item.ts)
        span_s = (samples[-1].ts - samples[0].ts) if len(samples) >= 2 else 0.0
        stats = {
            "filtered_out": filtered_out,
            "calibration_revision": revision,
            "latest_quality": latest.quality,
            "latest_ts": latest_ts_int,
        }
        expected_refill = self._expected_refill(reservoir_id, now_s)
        timestamps = [samples[0].ts_int, latest_ts_int] if len(samples) > 1 else [latest_ts_int]

        if latest_level <= config.reserve_floor_pct:
            payload = self._base(
                now_s,
                config,
                mapping,
                status=STATUS_REACHED,
                reason="RESERVE_FLOOR_REACHED",
                current_level=latest_level,
                current_ts=latest_ts_int,
                sample_count=len(samples),
                span_s=span_s,
                data_quality="GOOD",
                stats=stats,
            )
            payload.update(
                {
                    "available": True,
                    "trustworthy": True,
                    "reason_detail": (
                        "Calibrated level is at or below the configured reserve floor."
                    ),
                    "confidence": "medium",
                    "time_to_floor_hours": 0.0,
                    "estimated_hours_to_reserve_floor": 0.0,
                    "crossing_timestamp": int(now_s),
                    "crossing_timestamp_iso": _iso(now_s),
                    "crossing_iso": _iso(now_s),
                    "predicts_reserve_breach": True,
                    "predicts_reserve_floor_breach": True,
                    "input_timestamps": timestamps,
                }
            )
            payload["pump"] = self._pump_attribution(
                now=now_s,
                window_start=now_s - config.window_s,
                config=config,
                mapping=mapping,
                samples=samples,
                current_level=latest_level,
            )
            self._store(payload)
            return self._finish(payload, config, mapping, expected_refill, now_s)

        if len(samples) < MIN_OBSERVATIONS or span_s < MIN_OBSERVATION_SPAN_S:
            payload = self._base(
                now_s,
                config,
                mapping,
                reason="INSUFFICIENT_HISTORY",
                current_level=latest_level,
                current_ts=latest_ts_int,
                sample_count=len(samples),
                span_s=span_s,
                data_quality="PARTIAL",
                stats=stats,
            )
            self._store(payload)
            return payload

        binned = _median_bins(samples)
        if len(binned) < 3:
            payload = self._base(
                now_s,
                config,
                mapping,
                reason="INSUFFICIENT_HISTORY",
                current_level=latest_level,
                current_ts=latest_ts_int,
                sample_count=len(samples),
                span_s=span_s,
                data_quality="PARTIAL",
                stats={**stats, "binned_samples": len(binned)},
            )
            self._store(payload)
            return payload

        points = [((item.ts - binned[0].ts) / 3600.0, item.level) for item in binned]
        rate = _theil_sen(points)
        if rate is None or not math.isfinite(rate):
            payload = self._base(
                now_s,
                config,
                mapping,
                reason="UNSTABLE_TREND",
                current_level=latest_level,
                current_ts=latest_ts_int,
                sample_count=len(samples),
                span_s=span_s,
                data_quality="PARTIAL",
                stats={**stats, "binned_samples": len(binned)},
            )
            payload["trend_unstable"] = True
            self._store(payload)
            return payload
        depletion_rate = -rate
        mean_x = statistics.fmean(x for x, _ in points)
        mean_y = statistics.fmean(level for _, level in points)
        residuals = [level - (mean_y + rate * (x - mean_x)) for x, level in points]
        residual_mad = float(statistics.median(abs(value) for value in residuals))
        trend_unstable = residual_mad > RESIDUAL_MAD_LIMIT_PP or abs(rate) > MAX_ABS_RATE_PP_PER_H
        summary_stats = {
            **stats,
            "binned_samples": len(binned),
            "theil_sen_slope_pp_per_hour": round(rate, 4),
            "residual_mad_pp": round(residual_mad, 4),
        }
        if trend_unstable:
            payload = self._base(
                now_s,
                config,
                mapping,
                reason="UNSTABLE_TREND",
                current_level=latest_level,
                current_ts=latest_ts_int,
                sample_count=len(samples),
                span_s=span_s,
                data_quality="NOISY",
                stats=summary_stats,
            )
            payload["residual_mad_pp"] = round(residual_mad, 4)
            payload["trend_unstable"] = True
            self._store(payload)
            return payload

        if depletion_rate <= config.min_depletion_pp_per_h:
            status = (
                STATUS_INCREASING
                if depletion_rate < -config.min_depletion_pp_per_h
                else STATUS_STABLE
            )
            reason = (
                "RESERVOIR_LEVEL_INCREASING" if status == STATUS_INCREASING else "RESERVOIR_STABLE"
            )
            payload = self._base(
                now_s,
                config,
                mapping,
                status=status,
                reason=reason,
                current_level=latest_level,
                current_ts=latest_ts_int,
                sample_count=len(samples),
                span_s=span_s,
                data_quality="GOOD",
                stats=summary_stats,
            )
            payload.update(
                {
                    "available": True,
                    "trustworthy": True,
                    "reason_detail": (
                        "Measured net trend is stable (no meaningful depletion)."
                        if status == STATUS_STABLE
                        else "Measured reservoir level is increasing; no depletion countdown."
                    ),
                    "depletion_rate_pp_per_hour": round(depletion_rate, 3),
                    "net_depletion_rate_pp_per_hour": round(depletion_rate, 3),
                    "depletion_rate": round(depletion_rate, 3),
                    "residual_mad_pp": round(residual_mad, 4),
                    "confidence": self._confidence(len(samples), span_s, residual_mad),
                    "input_timestamps": timestamps,
                }
            )
            if mapping is not None:
                try:
                    litres_per_h = mapping.volume_l(latest_level) - mapping.volume_l(
                        max(0.0, latest_level + depletion_rate)
                    )
                    payload["litres_per_hour"] = round(-litres_per_h, 3)
                    payload["volume_basis"] = "litres"
                except ValueError:
                    payload["litres_per_hour"] = None
            payload["pump"] = self._pump_attribution(
                now=now_s,
                window_start=now_s - config.window_s,
                config=config,
                mapping=mapping,
                samples=samples,
                current_level=latest_level,
            )
            self._store(payload)
            return self._finish(payload, config, mapping, expected_refill, now_s)

        remaining = latest_level - config.reserve_floor_pct
        time_h = remaining / depletion_rate
        beyond = time_h > config.horizon_h
        status = STATUS_BEYOND_HORIZON if beyond else STATUS_VALID
        reason = "BEYOND_HORIZON" if beyond else "RESERVE_FLOOR_CROSSING_ESTIMATED"
        confidence = "low" if beyond else self._confidence(len(samples), span_s, residual_mad)
        crossing = int(round(now_s + time_h * 3600.0))
        payload = self._base(
            now_s,
            config,
            mapping,
            status=status,
            reason=reason,
            current_level=latest_level,
            current_ts=latest_ts_int,
            sample_count=len(samples),
            span_s=span_s,
            data_quality="GOOD",
            stats=summary_stats,
        )
        payload.update(
            {
                "available": True,
                "trustworthy": True,
                "reason_detail": (
                    f"Projected crossing is beyond the supported {config.horizon_h:g} h horizon."
                    if beyond
                    else "Projected crossing is within the supported horizon."
                ),
                "depletion_rate_pp_per_hour": round(depletion_rate, 3),
                "net_depletion_rate_pp_per_hour": round(depletion_rate, 3),
                "depletion_rate": round(depletion_rate, 3),
                "residual_mad_pp": round(residual_mad, 4),
                "time_to_floor_hours": round(time_h, 2),
                "estimated_hours_to_reserve_floor": round(time_h, 2),
                "crossing_timestamp": crossing,
                "crossing_timestamp_iso": _iso(crossing),
                "crossing_iso": _iso(crossing),
                "horizon_exceeded": beyond,
                "confidence": confidence,
                "input_timestamps": timestamps,
            }
        )
        if mapping is not None:
            try:
                start_l = mapping.volume_l(latest_level)
                floor_l = mapping.volume_l(config.reserve_floor_pct)
                payload["litres_per_hour"] = round((start_l - floor_l) / time_h, 3)
                payload["volume_basis"] = "litres"
                payload["remaining_volume_to_floor_l"] = round(start_l - floor_l, 3)
            except ValueError:
                payload["litres_per_hour"] = None
        payload["pump"] = self._pump_attribution(
            now=now_s,
            window_start=now_s - config.window_s,
            config=config,
            mapping=mapping,
            samples=samples,
            current_level=latest_level,
        )
        self._store(payload)
        return self._finish(payload, config, mapping, expected_refill, now_s)

    @staticmethod
    def _confidence(samples: int, span_s: float, mad: float) -> str:
        if samples >= 12 and span_s >= 1800.0 and mad <= 0.5:
            return "high"
        if samples >= 6 and span_s >= 900.0 and mad <= 1.0:
            return "medium"
        return "low"

    def _finish(
        self,
        payload: dict[str, Any],
        config: ForecastConfig,
        mapping: ReservoirVolumeMapping | None,
        expected_refill: dict[str, Any],
        now: float,
    ) -> dict[str, Any]:
        payload["expected_refill"] = expected_refill
        predicts = bool(
            payload.get("available")
            and payload.get("trustworthy")
            and (
                payload.get("status") == STATUS_REACHED
                or (
                    payload.get("status") == STATUS_VALID
                    and payload.get("time_to_floor_hours") is not None
                    and float(payload["time_to_floor_hours"]) <= config.horizon_h
                )
            )
        )
        crossing = payload.get("crossing_timestamp")
        decision = False
        no_known_refill = False
        decision_reason = "NO_BREACH_WITHIN_HORIZON"
        if not predicts:
            if payload.get("status") == STATUS_STABLE:
                decision_reason = "RESERVOIR_STABLE"
            elif payload.get("status") == STATUS_INCREASING:
                decision_reason = "RESERVOIR_LEVEL_INCREASING"
            elif payload.get("status") == STATUS_BEYOND_HORIZON:
                decision_reason = "BEYOND_HORIZON"
        elif expected_refill.get("available") and expected_refill.get("expected_refill_at"):
            if int(expected_refill["expected_refill_at"]) <= int(crossing or now):
                decision = False
                decision_reason = "REFILL_EXPECTED_BEFORE_BREACH"
            else:
                decision = True
                decision_reason = "BREACH_BEFORE_EXPECTED_REFILL"
        else:
            decision = True
            no_known_refill = True
            decision_reason = "BREACH_BEFORE_UNKNOWN_REFILL"
        payload["predicts_reserve_breach"] = predicts
        payload["predicts_reserve_floor_breach"] = predicts
        payload["drought_decision"] = decision
        payload["predicts_reserve_breach_before_refill"] = decision
        payload["decision_reason"] = decision_reason
        payload["no_known_refill"] = no_known_refill
        payload["drought"] = self._drought_snapshot()
        if mapping is None:
            payload["litres_per_hour"] = None
            payload["volume_basis"] = "percentage"
        self._store(payload)
        return payload

    @staticmethod
    def _signature(payload: Mapping[str, Any]) -> str:
        mapping = payload.get("volume_mapping")
        return "|".join(
            str(value)
            for value in (
                payload.get("status"),
                payload.get("reason"),
                payload.get("reserve_floor_pct"),
                payload.get("current_level_pct"),
                payload.get("net_depletion_rate_pp_per_hour"),
                payload.get("time_to_floor_hours"),
                payload.get("horizon_exceeded"),
                payload.get("confidence"),
                payload.get("volume_basis"),
                payload.get("decision_reason"),
                payload.get("predicts_reserve_breach_before_refill"),
                mapping.get("version") if isinstance(mapping, Mapping) else None,
            )
        )

    def refresh(self, now: float | None = None) -> dict[str, Any]:
        payload = self.forecast(now=now)
        signature = self._signature(payload)
        if signature == self._event_signature:
            return payload
        self._event_signature = signature
        if self.events is not None:
            try:
                self.events.publish("reservoir_forecast_update", payload)
            except Exception:  # noqa: BLE001
                LOG.exception("Reservoir forecast event publish failed")
        return payload


class ReservoirForecastMonitor:
    """Periodic read-only forecast refresh and event publisher."""

    def __init__(
        self,
        service: ReservoirForecastService,
        *,
        interval_s: float = 5.0,
        on_tick: Callable[[], None] | None = None,
    ) -> None:
        self.service = service
        self.interval_s = max(0.05, float(interval_s))
        self.on_tick = on_tick
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="samanvay-reservoir-forecast", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=2.0)
        self._thread = None

    def tick(self) -> dict[str, Any]:
        payload = self.service.refresh()
        if self.on_tick is not None:
            try:
                self.on_tick()
            except Exception:  # noqa: BLE001
                LOG.exception("Reservoir forecast monitor tick callback failed")
        return payload

    def _loop(self) -> None:
        while not self._stop.wait(self.interval_s):
            try:
                self.tick()
            except Exception:  # noqa: BLE001
                LOG.exception("Reservoir forecast monitor tick failed")
