"""S-17 ForecastService: model lifecycle, serving and provenance.

The service predicts only. It never publishes MQTT messages, never writes
command rows and never allocates water. The deterministic urgency engine,
allocator and safety gateway remain separate responsibilities.
"""

from __future__ import annotations

import bisect
import json
import logging
import math
import os
import tempfile
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from backend.app.calibration import FRESHNESS_THRESHOLD_S
from backend.app.config import REPO_ROOT
from backend.app.db import Database
from backend.app.forecast import FORECAST_VERSION
from backend.app.forecast.artifacts import ArtifactStore, FarmArtifact
from backend.app.forecast.evaluation import chronological_split_examples
from backend.app.forecast.exponential import (
    REASON_INSUFFICIENT,
    REASON_TOO_CLOSE_TO_MIN,
    ExponentialFit,
    bound_moisture,
    fit_exponential_decay,
    predict_exponential,
)
from backend.app.forecast.features import (
    DEFAULT_EMA_ALPHA,
    DEFAULT_EMA_GAP_RESET_S,
    FEATURE_SCHEMA_VERSION,
    RAIN_FEATURE_SCHEMA_VERSION,
    RAIN_PROBABILITY_FEATURE,
    Observation,
    extract_feature_rows,
    extract_prediction_features,
    feature_names,
    observation_eligible,
    valid_moisture,
)
from backend.app.forecast.models import (
    MODEL_BOOSTING,
    MODEL_RIDGE,
    fit_and_select_for_horizon,
)
from backend.app.forecast.policy import (
    ConsumerForecastPolicy,
    ForecastPolicy,
    load_forecast_policy,
)
from backend.app.forecast.training_data import (
    DEFAULT_HORIZONS,
    DEFAULT_TRAINING_WINDOW_S,
    HORIZON_30M_S,
    HORIZON_60M_S,
    TrainingExample,
    build_training_examples,
    filter_observations_window,
)
from backend.app.forecast.ttc import (
    REASON_UNSUPPORTED_MODEL,
    TTC_MAX_HORIZON_H,
    TTC_STEP_S,
    TTC_UNAVAILABLE,
    project_ttc,
)
from backend.app.forecast_provenance import build_forecast_provenance
from backend.app.models import CommandRecord, Reading, utcnow
from backend.app.state import WorldState

LOG = logging.getLogger("samanvay.forecast.service")

DEFAULT_ARTIFACT_DIR = REPO_ROOT / "data" / "forecast_models"
DEFAULT_SYNTHETIC_DIR = REPO_ROOT / "sim" / "data"
TRAINING_MANIFEST_NAME = "training_manifest.json"
RETRAIN_INTERVAL_S = 30 * 60.0
DEFAULT_PREDICTION_WINDOW_S = 3 * 24 * 3600.0
ENV_ALIGN_TOLERANCE_S = 60.0
MODEL_NAME = "samanvay-forecaster-v1"
MODEL_BOUNDS = (0.0, 100.0)

STATUS_VALID = "valid"
STATUS_RESERVED = "reserved"
STATUS_INSUFFICIENT = "insufficient_data"
STATUS_STALE = "stale_input"
STATUS_INVALID = "invalid_input"
STATUS_MODEL_UNAVAILABLE = "model_unavailable"
STATUS_OUT_OF_RANGE = "out_of_range"

SOIL_METRIC = "soil_raw"
ENV_METRICS = ("air_temp_c", "humidity_pct", "soil_temp_c")
HISTORY_METRICS = (SOIL_METRIC, *ENV_METRICS)

REASON_RESERVED = "RESERVED"
REASON_NO_OBSERVATIONS = "NO_MOISTURE_OBSERVATIONS"
REASON_UNCALIBRATED = "MOISTURE_UNCALIBRATED"
REASON_MISSING = "MOISTURE_MISSING"
REASON_INVALID = "MOISTURE_INVALID"
REASON_STALE = "STALE_INPUT"
REASON_STALE_TELEMETRY = "STALE_TELEMETRY"
REASON_NO_TRAINED_MODEL = "NO_TRAINED_MODEL"
REASON_MODEL_NOT_VALIDATED = "MODEL_NOT_VALIDATED"
REASON_SELECTED_MODEL_UNAVAILABLE = "SELECTED_MODEL_UNAVAILABLE"
REASON_NO_VALID_MODEL = "NO_VALID_MODEL"
REASON_PACK_CONFIGURATION = "PACK_CONFIGURATION_INVALID"
REASON_CLIPPED = "PREDICTION_CLIPPED"
REASON_TTC_UNAVAILABLE = "TTC_UNAVAILABLE"


def _epoch(value: datetime | None) -> float | None:
    if value is None:
        return None
    return float(value.replace(tzinfo=UTC).timestamp())


def _naive(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, UTC).replace(tzinfo=None)


def _iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat().replace("+00:00", "Z")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


@dataclass(frozen=True)
class _HistoryBundle:
    observations: list[Observation]
    watering_completed: tuple[float, ...]
    watering_intervals: tuple[tuple[float, float], ...]
    latest_soil: Observation | None
    latest_valid: Observation | None


@dataclass
class _TrainOutcome:
    farm_id: str
    status: str
    reason: str | None = None
    artifact: FarmArtifact | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)


class ForecastService:
    """Owns per-farm models, retraining, forecast payloads and provenance."""

    def __init__(
        self,
        database: Database,
        state: WorldState,
        *,
        clock: Callable[[], datetime] = utcnow,
        events: Any | None = None,
        hardware: str = "unknown",
        artifact_dir: Path | str | None = None,
        synthetic_dir: Path | str | None = None,
        manifest_path: Path | str | None = None,
        policy_loader: Callable[[str], ForecastPolicy] = load_forecast_policy,
        retrain_interval_s: float = RETRAIN_INTERVAL_S,
        train_on_init: bool = True,
        weather: Any | None = None,
    ) -> None:
        self.database = database
        self.state = state
        self.clock = clock
        self.events = events
        self.hardware = hardware
        self.weather = weather
        self.artifact_dir = Path(artifact_dir) if artifact_dir is not None else DEFAULT_ARTIFACT_DIR
        self.store = ArtifactStore(self.artifact_dir)
        self.synthetic_dir = (
            Path(synthetic_dir) if synthetic_dir is not None else DEFAULT_SYNTHETIC_DIR
        )
        self.manifest_path = (
            Path(manifest_path)
            if manifest_path is not None
            else self.synthetic_dir / TRAINING_MANIFEST_NAME
        )
        self.policy_loader = policy_loader
        self.retrain_interval_s = float(retrain_interval_s)
        self._lock = threading.RLock()
        self._training_lock = threading.Lock()
        self._artifacts: dict[str, FarmArtifact] = {}
        self._attempts: list[dict[str, Any]] = []
        self._last_attempt_ts: float | None = None
        self._last_success_ts: float | None = None
        self._trained_at_iso: str | None = None
        self._load_state(train_on_init=train_on_init)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def _load_state(self, *, train_on_init: bool) -> None:
        try:
            self._artifacts = self.store.load_all()
        except Exception:  # noqa: BLE001 - keep serving from empty state
            LOG.exception("Forecast model artifacts could not be loaded")
            self._artifacts = {}
        try:
            self._attempts = self.store.load_attempts()
        except Exception:  # noqa: BLE001
            LOG.exception("Forecast training attempt history could not be loaded")
            self._attempts = []
        if self._attempts:
            last_attempt = self._attempts[-1]
            try:
                self._last_attempt_ts = float(last_attempt.get("attempted_at") or 0.0)
            except TypeError, ValueError:
                self._last_attempt_ts = None
        if self._artifacts:
            latest = max(self._artifacts.values(), key=lambda item: item.trained_ts)
            self._trained_at_iso = latest.trained_at
            self._last_success_ts = latest.trained_ts
            LOG.info("Loaded forecast artifacts for %s farm(s)", len(self._artifacts))
        if train_on_init and not self._artifacts:
            # Artifacts are restored at startup; training is scheduled in the
            # background monitor so it never blocks ingest or the API.
            LOG.debug("No persisted forecast artifacts are present yet")

    @property
    def provenance_token(self) -> str:
        mapping = {
            "real": "REAL",
            "sim": "SIMULATED",
            "mixed": "MIXED",
        }
        return mapping.get(self.hardware, "UNKNOWN")

    def artifacts_snapshot(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {farm_id: artifact.metadata() for farm_id, artifact in self._artifacts.items()}

    def training_attempts(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._attempts)

    # ------------------------------------------------------------------
    # Provenance
    # ------------------------------------------------------------------
    def provenance(self) -> dict[str, Any]:
        return build_forecast_provenance(
            synthetic_dir=self.synthetic_dir, manifest_path=self.manifest_path
        )

    def _training_provenance(self, artifact: FarmArtifact | None) -> dict[str, Any]:
        if artifact is None:
            return {
                "provenance": "NONE",
                "sources": [],
                "badge": "not_trained",
                "label": "No trained model",
                "trained_on_simulated": False,
                "includes_simulated": False,
                "trained_on_real": False,
            }
        token = artifact.provenance.upper()
        sources = [
            {"path": path, "provenance": token, "records": artifact.sample_count}
            for path in artifact.source_paths
        ]
        if token in ("SYNTHETIC", "SIMULATED", "SIM"):
            return {
                "provenance": token,
                "sources": sources,
                "badge": "trained_on_simulated",
                "label": "Trained on simulated data",
                "trained_on_simulated": True,
                "includes_simulated": False,
                "trained_on_real": False,
            }
        if token in ("REAL", "MEASURED", "HARDWARE"):
            return {
                "provenance": token,
                "sources": sources,
                "badge": "trained_on_real",
                "label": "Trained on real data",
                "trained_on_simulated": False,
                "includes_simulated": False,
                "trained_on_real": True,
            }
        if token == "MIXED":
            return {
                "provenance": token,
                "sources": sources,
                "badge": "includes_simulated",
                "label": "Includes simulated training data",
                "trained_on_simulated": False,
                "includes_simulated": True,
                "trained_on_real": False,
            }
        return {
            "provenance": token,
            "sources": sources,
            "badge": "unknown",
            "label": "Training data provenance unknown",
            "trained_on_simulated": False,
            "includes_simulated": False,
            "trained_on_real": False,
        }

    def _write_manifest(self) -> None:
        with self._lock:
            artifacts = list(self._artifacts.values())
        if not artifacts:
            return
        sources: list[dict[str, Any]] = []
        farms: dict[str, Any] = {}
        for artifact in artifacts:
            farms[artifact.farm_id] = {
                "version": artifact.version,
                "trained_at": artifact.trained_at,
                "provenance": artifact.provenance,
                "selected_models": artifact.selected,
                "sample_count": artifact.sample_count,
            }
            for path in artifact.source_paths:
                sources.append(
                    {
                        "path": path,
                        "provenance": artifact.provenance,
                        "records": artifact.sample_count,
                        "farm_id": artifact.farm_id,
                        "model_version": artifact.version,
                    }
                )
            self._trained_at_iso = max(
                filter(None, (self._trained_at_iso, artifact.trained_at)),
                default=artifact.trained_at,
            )
        active_rain_schema = any(
            RAIN_PROBABILITY_FEATURE in artifact.feature_names_used for artifact in artifacts
        )
        payload = {
            "schema_version": "1.0.0",
            "forecaster_implemented": True,
            "model_name": MODEL_NAME,
            "forecast_version": FORECAST_VERSION,
            "trained_at": self._trained_at_iso,
            "feature_schema": list(feature_names(active_rain_schema)),
            "rain_probability_available": any(
                bool(artifact.rain_probability_available) for artifact in artifacts
            ),
            "training_sources": sources,
            "farms": farms,
        }
        try:
            _atomic_write(
                self.manifest_path,
                json.dumps(payload, indent=2, sort_keys=True) + "\n",
            )
        except OSError:
            LOG.exception("Could not write forecast training manifest")

    # ------------------------------------------------------------------
    # History loading
    # ------------------------------------------------------------------
    def _load_history(self, node_id: str, *, now: float, window_s: float) -> _HistoryBundle:
        start = now - window_s
        try:
            with self.database.session() as session:
                rows = list(
                    session.scalars(
                        select(Reading)
                        .where(
                            Reading.node_id == node_id,
                            Reading.metric.in_(HISTORY_METRICS),
                            Reading.ts >= _naive(start),
                            Reading.ts <= _naive(now),
                        )
                        .order_by(Reading.ts, Reading.id)
                    )
                )
                commands = list(
                    session.scalars(
                        select(CommandRecord)
                        .where(
                            CommandRecord.node_id == node_id,
                            CommandRecord.actuator == "pump",
                            CommandRecord.command == "on",
                            CommandRecord.state == "done",
                        )
                        .order_by(CommandRecord.updated.desc(), CommandRecord.ts.desc())
                        .limit(200)
                    )
                )
        except Exception:  # noqa: BLE001 - reported as unavailable, never faked
            LOG.exception("Forecast history query failed for %s", node_id)
            return _HistoryBundle([], (), (), None, None)

        soil_rows = [row for row in rows if row.metric == SOIL_METRIC]
        env_rows: dict[str, list[tuple[float, float]]] = {name: [] for name in ENV_METRICS}
        for row in rows:
            if row.metric not in env_rows:
                continue
            if row.quality != "valid" or row.value is None:
                continue
            value = float(row.value)
            if not math.isfinite(value):
                continue
            env_rows[row.metric].append((_epoch(row.ts) or 0.0, value))

        latest_revision: tuple[str | None, int | None] | None = None
        for row in soil_rows:
            if row.calibrated:
                latest_revision = (row.calibration_id, row.calibration_version)
        observations: list[Observation] = []
        for row in soil_rows:
            stamp = _epoch(row.ts) or 0.0
            calibrated = bool(row.calibrated)
            quality = row.quality or "missing"
            value = row.calibrated_value if calibrated else None
            if (
                latest_revision is not None
                and calibrated
                and (row.calibration_id, row.calibration_version) != latest_revision
            ):
                quality = "superseded_calibration"
                value = None
            if calibrated and row.quality == "valid" and value is not None:
                checked = valid_moisture(value)
                if checked is None:
                    quality = "out_of_range"
                    value = None
                else:
                    value = checked
            else:
                value = None
            env_values: dict[str, float | None] = {}
            for metric in ENV_METRICS:
                env_values[metric] = _nearest_value(env_rows[metric], stamp, ENV_ALIGN_TOLERANCE_S)
            observations.append(
                Observation(
                    ts=stamp,
                    soil_moisture_pct=value,
                    quality=quality,
                    calibrated=calibrated,
                    air_temperature_c=env_values["air_temp_c"],
                    humidity_pct=env_values["humidity_pct"],
                    soil_temperature_c=env_values["soil_temp_c"],
                    rainfall_mm_per_hour=None,
                    irrigation_on=False,
                    rain_probability_pct=None,
                )
            )
        observations.sort(key=lambda item: item.ts)
        latest_soil = observations[-1] if observations else None
        valid = [item for item in observations if observation_eligible(item)]
        latest_valid = valid[-1] if valid else None

        completed: list[float] = []
        intervals: list[tuple[float, float]] = []
        for command in commands:
            completed_ts = _epoch(command.updated) or _epoch(command.ts)
            if completed_ts is None:
                continue
            completed.append(float(completed_ts))
            start_ts = _epoch(command.ts) or completed_ts
            if start_ts <= completed_ts:
                if completed_ts >= start and start_ts <= now:
                    intervals.append((start_ts, completed_ts))
            else:
                intervals.append((completed_ts, start_ts))
        completed.sort()
        return _HistoryBundle(
            observations=observations,
            watering_completed=tuple(completed),
            watering_intervals=tuple(intervals),
            latest_soil=latest_soil,
            latest_valid=latest_valid,
        )

    # ------------------------------------------------------------------
    # Training and retraining lifecycle
    # ------------------------------------------------------------------
    def _clock_epoch(self, now: float | datetime | None) -> float:
        if now is None:
            return _epoch(self.clock()) or 0.0
        if isinstance(now, datetime):
            return _epoch(now) or 0.0
        return float(now)

    def retrain_if_due(self, now: float | None = None, *, force: bool = False) -> dict[str, Any]:
        current = self._clock_epoch(now)
        if (
            not force
            and self._last_attempt_ts is not None
            and current - self._last_attempt_ts < self.retrain_interval_s
        ):
            return {
                "status": "skipped_not_due",
                "next_due_at": self._last_attempt_ts + self.retrain_interval_s,
                "attempted_at": current,
            }
        return self.retrain(now=current, force=force)

    def retrain(self, now: float | None = None, *, force: bool = False) -> dict[str, Any]:
        current = self._clock_epoch(now)
        if (
            not force
            and self._last_attempt_ts is not None
            and current - self._last_attempt_ts < self.retrain_interval_s
        ):
            return {"status": "skipped_not_due", "attempted_at": current}
        if not self._training_lock.acquire(blocking=False):
            return {"status": "skipped_in_progress", "attempted_at": current}
        try:
            return self._run_training(current)
        except Exception as exc:  # noqa: BLE001 - preserve last valid models
            LOG.exception("Forecast retraining failed")
            attempt = {
                "attempted_at": current,
                "attempted_at_iso": _iso(current),
                "status": "failed",
                "error": f"{exc.__class__.__name__}: {exc}",
                "farms": {},
            }
            self._finish_attempt(attempt)
            return attempt
        finally:
            self._training_lock.release()

    def _run_training(self, now: float) -> dict[str, Any]:
        policy = self.policy_loader(self.state.pack)
        trained_at_iso = _iso(now)
        outcomes: dict[str, dict[str, Any]] = {}
        saved_any = False
        errors: dict[str, str] = {}
        if policy.error:
            errors["policy"] = policy.error
        for farm_id in self.state.active_farm_ids:
            if policy.error or policy.consumer(farm_id) is None:
                outcomes[farm_id] = {
                    "status": "skipped",
                    "reason": "MISSING_FARM_POLICY",
                }
                errors[farm_id] = "MISSING_FARM_POLICY"
                continue
            consumer = policy.consumer(farm_id)
            if consumer is None or not consumer.valid:
                outcomes[farm_id] = {
                    "status": "skipped",
                    "reason": "INVALID_FARM_POLICY",
                    "errors": list(consumer.errors) if consumer else [],
                }
                errors[farm_id] = "INVALID_FARM_POLICY"
                continue
            try:
                outcome = self._train_farm(
                    farm_id, consumer, now=now, trained_at_iso=trained_at_iso
                )
            except Exception as exc:  # noqa: BLE001 - one farm never breaks others
                LOG.exception("Forecast training failed for %s", farm_id)
                outcome = _TrainOutcome(
                    farm_id=farm_id,
                    status="failed",
                    reason=f"{exc.__class__.__name__}",
                )
            outcomes[farm_id] = {
                "status": outcome.status,
                "reason": outcome.reason,
                "errors": dict(outcome.errors),
                "selected": dict(outcome.artifact.selected) if outcome.artifact else None,
                "version": outcome.artifact.version if outcome.artifact else None,
                "metrics": dict(outcome.metrics),
            }
            if outcome.artifact is not None:
                try:
                    self.store.save(outcome.artifact)
                    with self._lock:
                        self._artifacts[farm_id] = outcome.artifact
                    saved_any = True
                    self._last_success_ts = now
                except Exception as exc:  # noqa: BLE001 - preserve old artifact
                    LOG.exception("Could not persist forecast artifact for %s", farm_id)
                    errors[farm_id] = f"ARTIFACT_SAVE_FAILED:{exc.__class__.__name__}"
            if outcome.status != "success":
                errors[farm_id] = outcome.reason or outcome.status
        status = "success" if saved_any else "failed"
        attempt = {
            "attempted_at": now,
            "attempted_at_iso": trained_at_iso,
            "finished_at": self._clock_epoch(None),
            "status": status,
            "farms": outcomes,
            "errors": errors,
            "interval_s": self.retrain_interval_s,
        }
        if saved_any:
            self._write_manifest()
        self._finish_attempt(attempt)
        return attempt

    def _weather_feature(self, now: float | None = None) -> dict[str, Any]:
        if self.weather is None:
            return {
                "available": False,
                "value": None,
                "status": "UNAVAILABLE",
                "freshness": "UNAVAILABLE",
                "source": None,
                "provider": None,
                "reason": "WEATHER_NOT_CONFIGURED",
            }
        try:
            feature = self.weather.feature(now)
            if isinstance(feature, Mapping):
                return dict(feature)
        except Exception:  # noqa: BLE001 - weather must never break forecasting
            LOG.exception("Weather feature read failed")
        return {
            "available": False,
            "value": None,
            "status": "ERROR",
            "freshness": "ERROR",
            "source": None,
            "provider": None,
            "reason": "WEATHER_READ_FAILED",
        }

    def _weather_assessment(
        self, artifact: FarmArtifact | None, now: float
    ) -> tuple[dict[str, Any], float | None, bool]:
        feature = self._weather_feature(now)
        schema_includes_rain = bool(
            artifact is not None and RAIN_PROBABILITY_FEATURE in artifact.feature_names_used
        )
        available = bool(feature.get("available"))
        rain_value: float | None = None
        used = False
        reason: str | None = None
        if artifact is None:
            reason = feature.get("reason") or "NO_TRAINED_MODEL"
        elif not schema_includes_rain:
            reason = "MODEL_SCHEMA_WITHOUT_RAIN"
        elif not available:
            reason = feature.get("reason") or "WEATHER_UNAVAILABLE"
        elif feature.get("value") is None:
            reason = "RAIN_FEATURE_MISSING"
        else:
            try:
                rain_value = float(feature["value"])
                used = True
            except TypeError, ValueError:
                rain_value = None
                reason = "RAIN_FEATURE_INVALID"
        metadata = {
            "provider": feature.get("provider")
            or (getattr(self.weather, "provider_name", None) if self.weather else None),
            "provider_connected": self.weather is not None,
            "available": available,
            "freshness": feature.get("freshness") or feature.get("status"),
            "status": feature.get("status") or feature.get("freshness"),
            "source": feature.get("source"),
            "forecast_created_at": feature.get("forecast_created_at"),
            "forecast_age_s": feature.get("forecast_age_s"),
            "feature_value": feature.get("value") if available else None,
            "feature_unit": feature.get("unit") or "%",
            "aggregation": feature.get("aggregation") or "max",
            "method": feature.get("method"),
            "model_schema_includes_rain": schema_includes_rain,
            "model_uses_weather": used,
            "used_by_model": used,
            "reason": reason,
            "stale": bool(feature.get("stale", False)),
        }
        return metadata, rain_value, schema_includes_rain

    def _train_farm(
        self,
        farm_id: str,
        consumer: ConsumerForecastPolicy,
        *,
        now: float,
        trained_at_iso: str,
    ) -> _TrainOutcome:
        history = self._load_history(farm_id, now=now, window_s=DEFAULT_TRAINING_WINDOW_S)
        windowed = filter_observations_window(
            history.observations, now=now, window_s=DEFAULT_TRAINING_WINDOW_S
        )
        training_weather = self._weather_feature(now)
        weather_available = bool(training_weather.get("available"))
        training_observations = windowed
        rain_observed = False
        if weather_available and self.weather is not None:
            annotated: list[Observation] = []
            for observation in windowed:
                try:
                    anchored = self.weather.feature_at(observation.ts)
                except Exception:  # noqa: BLE001
                    anchored = {"available": False, "value": None}
                if anchored.get("available") and anchored.get("value") is not None:
                    value = float(anchored["value"])
                    annotated.append(replace(observation, rain_probability_pct=value))
                    rain_observed = True
                else:
                    annotated.append(observation)
            training_observations = annotated
        include_rain = bool(weather_available and rain_observed)
        examples = build_training_examples(
            training_observations,
            watering_completed_timestamps=history.watering_completed,
            exclude_intervals=history.watering_intervals,
            farm_id=farm_id,
            include_rain=include_rain,
        )
        if not examples:
            return _TrainOutcome(
                farm_id=farm_id,
                status="insufficient_data",
                reason="INSUFFICIENT_TRAINING_EXAMPLES",
            )
        train_examples, validation_examples, boundary = chronological_split_examples(
            examples, max_horizon_s=max(DEFAULT_HORIZONS), fraction=0.8
        )
        if not train_examples or not validation_examples:
            return _TrainOutcome(
                farm_id=farm_id,
                status="insufficient_data",
                reason="INSUFFICIENT_VALIDATION_EXAMPLES",
            )
        previous = self._artifacts.get(farm_id)
        version_number = (previous.version_number if previous else 0) + 1
        version = f"v{version_number}"
        models: dict[str, Any] = {}
        selected: dict[str, dict[str, Any]] = {}
        validation_metrics: dict[str, Any] = {}
        errors: dict[str, str] = {}
        for horizon in DEFAULT_HORIZONS:
            result = fit_and_select_for_horizon(
                farm_id=farm_id,
                train_examples=train_examples,
                validation_examples=validation_examples,
                horizon_s=horizon,
                version=version,
                trained_at=trained_at_iso,
                provenance=self.provenance_token,
                include_rain=include_rain,
                allow_boosting=True,
            )
            if result["ridge"] is not None:
                models[f"{MODEL_RIDGE}_{horizon}"] = result["ridge"]
            if result["boosting"] is not None:
                models[f"{MODEL_BOOSTING}_{horizon}"] = result["boosting"]
            selected[str(horizon)] = {
                "model": result["selected_model"],
                "reason": result["selection_reason"],
                "fallback_order": [
                    "gradient_boosting",
                    "ridge",
                    "exponential_decay",
                    "none",
                ],
            }
            validation_metrics[str(horizon)] = result["validation_metrics"]
            errors.update({f"{key}_{horizon}": value for key, value in result["errors"].items()})
        exponential = fit_exponential_decay(
            farm_id,
            windowed,
            end_ts=now,
            m_min=float(consumer.m_min),  # type: ignore[arg-type]
            exclude_intervals=history.watering_intervals,
        )
        selected_models = [item["model"] for item in selected.values()]
        if all(item == "none" for item in selected_models):
            # Never replace a previously valid model with an unvalidated one.
            return _TrainOutcome(
                farm_id=farm_id,
                status="no_validated_model",
                reason="NO_MODEL_BEAT_PERSISTENCE",
                metrics=validation_metrics,
                errors=errors,
            )
        artifact = FarmArtifact(
            farm_id=farm_id,
            version=version,
            version_number=version_number,
            trained_at=trained_at_iso,
            trained_ts=now,
            provenance=self.provenance_token,
            feature_names_used=list(feature_names(include_rain)),
            feature_schema_version=(
                RAIN_FEATURE_SCHEMA_VERSION if include_rain else FEATURE_SCHEMA_VERSION
            ),
            training_window_start=examples[0].ts,
            training_window_end=examples[-1].ts,
            sample_count=len(examples),
            selected=selected,
            validation_metrics=validation_metrics,
            exponential=exponential.as_dict(),
            models=models,
            errors=errors,
            source_paths=[f"telemetry_db:{self.database.path.as_posix()}"],
            rain_probability_available=bool(include_rain),
            weather_provenance={
                "weather_available": weather_available,
                "provider": training_weather.get("provider"),
                "source": training_weather.get("source"),
                "status": training_weather.get("status"),
                "freshness": training_weather.get("freshness"),
                "forecast_created_at": training_weather.get("forecast_created_at"),
                "schema_includes_rain": include_rain,
                "used_rain_feature": bool(include_rain and rain_observed),
                "rain_observed_in_training_window": rain_observed,
                "reason": (
                    None
                    if include_rain
                    else (
                        "NO_HISTORICAL_RAIN_FEATURES"
                        if weather_available
                        else (training_weather.get("reason") or "WEATHER_UNAVAILABLE")
                    )
                ),
            },
        )
        del boundary
        return _TrainOutcome(
            farm_id=farm_id,
            status="success",
            artifact=artifact,
            metrics=validation_metrics,
            errors=errors,
        )

    def _finish_attempt(self, attempt: dict[str, Any]) -> None:
        self._last_attempt_ts = float(attempt.get("attempted_at") or 0.0)
        try:
            self._attempts = self.store.record_attempt(attempt)
        except Exception:  # noqa: BLE001 - attempt logging must not break training
            LOG.exception("Could not persist forecast training attempt")
            self._attempts.append(attempt)
            self._attempts = self._attempts[-200:]

    # ------------------------------------------------------------------
    # Serving
    # ------------------------------------------------------------------
    def capture_snapshots(self, now: float | None = None, *, force: bool = False) -> dict[str, Any]:
        """Capture a forecast cycle. Dashboard reads never create snapshots."""
        from backend.app.forecast.snapshot_store import capture_snapshots

        return capture_snapshots(self.database, self, now=now, force=force)

    def forecast_all(self, now: float | None = None) -> dict[str, Any]:
        current = self._clock_epoch(now)
        policy = self.policy_loader(self.state.pack)
        snapshot = self.state.snapshot()
        farms = [self._evaluate_farm(farm, current, policy) for farm in snapshot.farms]
        weather_feature = self._weather_feature(current)
        with self._lock:
            artifacts = list(self._artifacts.values())
        active_rain_schema = any(
            RAIN_PROBABILITY_FEATURE in artifact.feature_names_used for artifact in artifacts
        )
        return {
            "generated_at": int(current),
            "active_pack": self.state.pack,
            "forecast_version": FORECAST_VERSION,
            "model_name": MODEL_NAME,
            "weather_available": bool(weather_feature.get("available")),
            "rain_probability_available": any(
                bool(farm.get("rain_probability_available")) for farm in farms
            ),
            "feature_schema": list(feature_names(active_rain_schema)),
            "rain_feature_schema": list(feature_names(True)),
            "weather_provenance": {
                "provider": weather_feature.get("provider"),
                "provider_connected": self.weather is not None,
                "available": bool(weather_feature.get("available")),
                "status": weather_feature.get("status"),
                "freshness": weather_feature.get("freshness"),
                "source": weather_feature.get("source"),
                "forecast_created_at": weather_feature.get("forecast_created_at"),
                "feature_value": weather_feature.get("value"),
                "reason": weather_feature.get("reason"),
                "active_trained_schema_includes_rain": active_rain_schema,
            },
            "prediction_bounds": {"min": MODEL_BOUNDS[0], "max": MODEL_BOUNDS[1]},
            "ttc_step_s": TTC_STEP_S,
            "ttc_horizon_h": TTC_MAX_HORIZON_H,
            "count": len(farms),
            "farms": farms,
        }

    def forecast_node(self, node_id: str, now: float | None = None) -> dict[str, Any] | None:
        current = self._clock_epoch(now)
        policy = self.policy_loader(self.state.pack)
        snapshot = self.state.snapshot()
        farm = next((item for item in snapshot.farms if item.node_id == node_id), None)
        if farm is None:
            return None
        return self._evaluate_farm(farm, current, policy)

    def _unavailable_farm(
        self,
        *,
        farm_id: str,
        configured: bool,
        deployment_status: str,
        status: str,
        reasons: Sequence[str],
        now: float,
        last_input_timestamp: float | None,
        current_moisture: float | None,
        consumer: ConsumerForecastPolicy | None,
        artifact: FarmArtifact | None,
        data_quality: dict[str, Any],
    ) -> dict[str, Any]:
        output_30 = _unavailable_output(status, reasons[0] if reasons else None)
        output_60 = _unavailable_output(status, reasons[0] if reasons else None)
        return {
            "farm_id": farm_id,
            "configured": configured,
            "deployment_status": deployment_status,
            "status": status,
            "status_reason": reasons[0] if reasons else None,
            "reasons": list(dict.fromkeys(reasons)),
            "forecast_timestamp": int(now),
            "last_input_timestamp": (
                None if last_input_timestamp is None else int(last_input_timestamp)
            ),
            "current_moisture": current_moisture,
            "current_calibrated_moisture": current_moisture,
            "moisture_unit": "%",
            "critical_threshold": consumer.critical if consumer else None,
            "wilt_threshold": consumer.wilt if consumer else None,
            "m_min": consumer.m_min if consumer else None,
            "target_moisture": consumer.target if consumer else None,
            "predicted_moisture_30m": None,
            "predicted_moisture_60m": None,
            "forecast_30m": output_30,
            "forecast_60m": output_60,
            "ttc_hours": None,
            "ttc_status": TTC_UNAVAILABLE,
            "ttc_reason": reasons[0] if reasons else None,
            "ttc_model": None,
            "ttc_source": {
                "step_s": TTC_STEP_S,
                "horizon_h": TTC_MAX_HORIZON_H,
                "model": None,
            },
            "selected_model": {
                "moisture_30m": "none",
                "moisture_60m": "none",
                "ttc": "none",
            },
            "model_training_timestamp": (
                int(artifact.trained_ts) if artifact is not None else None
            ),
            "model_version": artifact.version if artifact else None,
            "validation_metrics": artifact.validation_metrics if artifact else {},
            "training_provenance": self._training_provenance(artifact),
            "weather_input": self._weather_assessment(artifact, now)[0],
            "rain_probability_available": False,
            "data_quality": data_quality,
            "prediction_bounds": {"min": MODEL_BOUNDS[0], "max": MODEL_BOUNDS[1]},
            "clipping_warning": False,
            "warnings": [],
        }

    def _evaluate_farm(self, farm: Any, now: float, policy: ForecastPolicy) -> dict[str, Any]:
        farm_id = str(farm.node_id)
        configured = farm_id in self.state.active_farm_ids
        consumer = policy.consumer(farm_id) if policy else None
        artifact = self._artifacts.get(farm_id)
        if farm.deployment_status == "reserved":
            return self._unavailable_farm(
                farm_id=farm_id,
                configured=False,
                deployment_status="reserved",
                status=STATUS_RESERVED,
                reasons=[REASON_RESERVED],
                now=now,
                last_input_timestamp=None,
                current_moisture=None,
                consumer=consumer,
                artifact=artifact,
                data_quality={
                    "status": "missing",
                    "quality": "missing",
                    "calibrated": False,
                    "age_seconds": None,
                },
            )

        if policy.error or consumer is None or not consumer.valid:
            return self._unavailable_farm(
                farm_id=farm_id,
                configured=configured,
                deployment_status="active",
                status=STATUS_MODEL_UNAVAILABLE,
                reasons=[
                    REASON_PACK_CONFIGURATION,
                    *([policy.error] if policy.error else []),
                    *(list(consumer.errors) if consumer else []),
                ],
                now=now,
                last_input_timestamp=None,
                current_moisture=None,
                consumer=consumer,
                artifact=artifact,
                data_quality={
                    "status": "unavailable",
                    "quality": "unavailable",
                    "calibrated": False,
                    "age_seconds": None,
                },
            )

        history = self._load_history(farm_id, now=now, window_s=DEFAULT_PREDICTION_WINDOW_S)
        observations = history.observations
        latest = history.latest_soil
        last_valid = history.latest_valid
        last_valid_ts = (
            last_valid.ts if last_valid is not None else (latest.ts if latest is not None else None)
        )
        if latest is None:
            return self._unavailable_farm(
                farm_id=farm_id,
                configured=configured,
                deployment_status="active",
                status=STATUS_INSUFFICIENT,
                reasons=["INSUFFICIENT_DATA", REASON_NO_OBSERVATIONS],
                now=now,
                last_input_timestamp=None,
                current_moisture=None,
                consumer=consumer,
                artifact=artifact,
                data_quality={
                    "status": "missing",
                    "quality": "missing",
                    "calibrated": False,
                    "age_seconds": None,
                    "last_input_timestamp": None,
                },
            )

        age_seconds = max(0.0, now - latest.ts)
        quality = latest.quality
        if not observation_eligible(latest):
            if latest.calibrated and latest.soil_moisture_pct is None:
                reason = REASON_INVALID
            elif not latest.calibrated:
                reason = REASON_UNCALIBRATED
            elif latest.soil_moisture_pct is None:
                reason = REASON_MISSING
            else:
                reason = REASON_INVALID
            return self._unavailable_farm(
                farm_id=farm_id,
                configured=configured,
                deployment_status="active",
                status=STATUS_INVALID,
                reasons=["INVALID_INPUT", reason],
                now=now,
                last_input_timestamp=last_valid_ts,
                current_moisture=None,
                consumer=consumer,
                artifact=artifact,
                data_quality={
                    "status": "invalid",
                    "quality": quality,
                    "calibrated": bool(latest.calibrated),
                    "age_seconds": age_seconds,
                    "last_input_timestamp": int(latest.ts),
                },
            )

        if age_seconds > FRESHNESS_THRESHOLD_S:
            return self._unavailable_farm(
                farm_id=farm_id,
                configured=configured,
                deployment_status="active",
                status=STATUS_STALE,
                reasons=[REASON_STALE, REASON_STALE_TELEMETRY],
                now=now,
                last_input_timestamp=latest.ts,
                current_moisture=float(latest.soil_moisture_pct),  # type: ignore[arg-type]
                consumer=consumer,
                artifact=artifact,
                data_quality={
                    "status": "stale",
                    "quality": "stale",
                    "calibrated": True,
                    "age_seconds": age_seconds,
                    "last_input_timestamp": int(latest.ts),
                },
            )

        current_moisture = float(latest.soil_moisture_pct)  # type: ignore[arg-type]
        weather_input, rain_value, schema_includes_rain = self._weather_assessment(artifact, now)
        features = extract_prediction_features(
            observations,
            prediction_ts=now,
            watering_completed_timestamps=history.watering_completed,
            include_rain=schema_includes_rain,
            rain_probability_pct=rain_value,
            alpha=DEFAULT_EMA_ALPHA,
            gap_reset_s=DEFAULT_EMA_GAP_RESET_S,
        )
        if current_moisture <= 0.0:
            return self._unavailable_farm(
                farm_id=farm_id,
                configured=configured,
                deployment_status="active",
                status=STATUS_INVALID,
                reasons=["INVALID_INPUT", REASON_INVALID],
                now=now,
                last_input_timestamp=latest.ts,
                current_moisture=current_moisture,
                consumer=consumer,
                artifact=artifact,
                data_quality={
                    "status": "invalid",
                    "quality": "out_of_range",
                    "calibrated": True,
                    "age_seconds": age_seconds,
                    "last_input_timestamp": int(latest.ts),
                },
            )

        exponential = fit_exponential_decay(
            farm_id,
            observations,
            end_ts=now,
            m_min=float(consumer.m_min),  # type: ignore[arg-type]
            exclude_intervals=history.watering_intervals,
        )
        output_30, model_30, reason_30 = self._predict_horizon(
            HORIZON_30M_S,
            current_moisture=current_moisture,
            artifact=artifact,
            features=features,
            exponential=exponential,
        )
        output_60, model_60, reason_60 = self._predict_horizon(
            HORIZON_60M_S,
            current_moisture=current_moisture,
            artifact=artifact,
            features=features,
            exponential=exponential,
        )
        reasons: list[str] = []
        warnings: list[str] = []
        clipped = bool(output_30.get("clipped") or output_60.get("clipped"))
        for output in (output_30, output_60):
            if output.get("clipped"):
                warnings.append(REASON_CLIPPED)
            if output.get("reason") and output.get("value") is None:
                reasons.append(str(output["reason"]))
        available_outputs = [
            output for output in (output_30, output_60) if output.get("value") is not None
        ]
        selected_direct = any(
            model in (MODEL_RIDGE, MODEL_BOOSTING) for model in (model_30, model_60)
        )
        if len(available_outputs) == 2:
            overall_status = STATUS_OUT_OF_RANGE if clipped else STATUS_VALID
            if clipped:
                reasons.append(REASON_CLIPPED)
        else:
            if not available_outputs:
                if exponential.reason in (REASON_INSUFFICIENT, REASON_TOO_CLOSE_TO_MIN):
                    overall_status = STATUS_INSUFFICIENT
                    reasons.append(exponential.reason)
                else:
                    overall_status = STATUS_MODEL_UNAVAILABLE
                    reasons.append(exponential.reason or REASON_NO_VALID_MODEL)
            else:
                overall_status = STATUS_MODEL_UNAVAILABLE
        if not reasons:
            reasons = ["OK"] if overall_status == STATUS_VALID else []
        reasons = list(dict.fromkeys(reasons))

        ttc_payload = self._compute_ttc(
            current_moisture=current_moisture,
            consumer=consumer,
            exponential=exponential,
            selected_direct=selected_direct,
        )
        selected_ttc = ttc_payload.get("ttc_model") or "none"
        provenance = self._training_provenance(artifact)
        last_input = latest.ts if latest is not None else last_valid_ts
        del reason_30, reason_60, last_valid
        return {
            "farm_id": farm_id,
            "configured": configured,
            "deployment_status": "active",
            "status": overall_status,
            "status_reason": reasons[0] if reasons else None,
            "reasons": reasons,
            "forecast_timestamp": int(now),
            "last_input_timestamp": int(last_input) if last_input is not None else None,
            "current_moisture": round(current_moisture, 4),
            "current_calibrated_moisture": round(current_moisture, 4),
            "moisture_unit": "%",
            "critical_threshold": consumer.critical,
            "wilt_threshold": consumer.wilt,
            "m_min": consumer.m_min,
            "target_moisture": consumer.target,
            "predicted_moisture_30m": output_30.get("value"),
            "predicted_moisture_60m": output_60.get("value"),
            "forecast_30m": output_30,
            "forecast_60m": output_60,
            "ttc_hours": ttc_payload.get("ttc_hours"),
            "ttc_status": ttc_payload.get("ttc_status"),
            "ttc_reason": ttc_payload.get("ttc_reason"),
            "ttc_model": ttc_payload.get("ttc_model"),
            "ttc_source": ttc_payload.get("ttc_source"),
            "selected_model": {
                "moisture_30m": model_30 or "none",
                "moisture_60m": model_60 or "none",
                "ttc": selected_ttc,
            },
            "model_training_timestamp": (
                int(artifact.trained_ts) if artifact is not None else None
            ),
            "model_version": artifact.version if artifact else None,
            "validation_metrics": artifact.validation_metrics if artifact else {},
            "training_provenance": provenance,
            "weather_input": weather_input,
            "rain_probability_available": bool(
                weather_input.get("used_by_model") and features.rain_probability_available
            ),
            "data_quality": {
                "status": "valid",
                "quality": quality,
                "calibrated": True,
                "age_seconds": age_seconds,
                "last_input_timestamp": int(latest.ts),
            },
            "prediction_bounds": {"min": MODEL_BOUNDS[0], "max": MODEL_BOUNDS[1]},
            "clipping_warning": clipped,
            "warnings": list(dict.fromkeys(warnings)),
        }

    def _predict_horizon(
        self,
        horizon_s: int,
        *,
        current_moisture: float,
        artifact: FarmArtifact | None,
        features: Any,
        exponential: ExponentialFit,
    ) -> tuple[dict[str, Any], str | None, str | None]:
        fallback_reason = REASON_NO_TRAINED_MODEL if artifact is None else None
        if artifact is not None:
            selected_kind = artifact.selected_model(horizon_s)
            if selected_kind in (MODEL_RIDGE, MODEL_BOOSTING):
                model = artifact.model(selected_kind, horizon_s)
                if model is not None:
                    raw = model.predict_raw(features.features)
                    if raw is not None:
                        bounded, clipped = bound_moisture(raw, *MODEL_BOUNDS)
                        return (
                            {
                                "value": None if bounded is None else round(bounded, 4),
                                "model": selected_kind,
                                "status": STATUS_OUT_OF_RANGE if clipped else STATUS_VALID,
                                "clipped": clipped,
                                "raw_value": round(raw, 4),
                                "bounds": {"min": MODEL_BOUNDS[0], "max": MODEL_BOUNDS[1]},
                                "warning": REASON_CLIPPED if clipped else None,
                                "reason": None,
                                "fallback_reason": None,
                            },
                            selected_kind,
                            None,
                        )
                    fallback_reason = REASON_SELECTED_MODEL_UNAVAILABLE
                else:
                    fallback_reason = REASON_SELECTED_MODEL_UNAVAILABLE
            elif selected_kind == "none":
                fallback_reason = REASON_MODEL_NOT_VALIDATED

        if exponential.valid and current_moisture > float(exponential.m_min or 0.0):
            raw = predict_exponential(
                current_moisture,
                m_min=float(exponential.m_min),  # type: ignore[arg-type]
                k_per_hour=float(exponential.k_per_hour),  # type: ignore[arg-type]
                hours=horizon_s / 3600.0,
            )
            if raw is not None:
                bounded, clipped = bound_moisture(raw, *MODEL_BOUNDS)
                return (
                    {
                        "value": None if bounded is None else round(bounded, 4),
                        "model": "exponential_decay",
                        "status": STATUS_OUT_OF_RANGE if clipped else STATUS_VALID,
                        "clipped": clipped,
                        "raw_value": round(raw, 4),
                        "bounds": {"min": MODEL_BOUNDS[0], "max": MODEL_BOUNDS[1]},
                        "warning": REASON_CLIPPED if clipped else None,
                        "reason": None,
                        "fallback_reason": fallback_reason,
                    },
                    "exponential_decay",
                    None,
                )
        reason = fallback_reason or exponential.reason or REASON_NO_VALID_MODEL
        return _unavailable_output(STATUS_MODEL_UNAVAILABLE, reason), "none", reason

    def _compute_ttc(
        self,
        *,
        current_moisture: float,
        consumer: ConsumerForecastPolicy,
        exponential: ExponentialFit,
        selected_direct: bool,
    ) -> dict[str, Any]:
        critical = float(consumer.critical)  # type: ignore[arg-type]
        if current_moisture <= critical:
            return {
                "ttc_hours": 0.0,
                "ttc_status": "already_critical",
                "ttc_reason": "ALREADY_CRITICAL",
                "ttc_model": "critical_threshold",
                "ttc_source": {
                    "step_s": TTC_STEP_S,
                    "horizon_h": TTC_MAX_HORIZON_H,
                    "model": "critical_threshold",
                    "fallback_used": False,
                    "steps": 0,
                },
            }
        if exponential.valid and current_moisture > float(exponential.m_min or 0.0):
            source = "exponential_decay_fallback" if selected_direct else "exponential_decay"
            result = project_ttc(
                current_moisture=current_moisture,
                critical_threshold=critical,
                m_min=float(exponential.m_min),  # type: ignore[arg-type]
                k_per_hour=float(exponential.k_per_hour),  # type: ignore[arg-type]
                step_s=TTC_STEP_S,
                horizon_h=TTC_MAX_HORIZON_H,
                dynamics="exponential_decay",
                model_source=source,
                fallback_used=selected_direct,
            )
            details = result.as_dict()
            return {
                "ttc_hours": details["ttc_hours"],
                "ttc_status": result.status,
                "ttc_reason": result.reason,
                "ttc_model": result.model_source,
                "ttc_source": {
                    **details,
                    "selected_direct_model": selected_direct,
                },
            }
        reason = exponential.reason if exponential.reason else REASON_UNSUPPORTED_MODEL
        return {
            "ttc_hours": None,
            "ttc_status": TTC_UNAVAILABLE,
            "ttc_reason": reason,
            "ttc_model": None,
            "ttc_source": {
                "step_s": TTC_STEP_S,
                "horizon_h": TTC_MAX_HORIZON_H,
                "model": None,
                "fallback_used": False,
                "reason": reason,
            },
        }


class ForecastRetrainMonitor:
    """Background 30-minute retraining scheduler. No overlapping jobs."""

    def __init__(
        self,
        service: ForecastService,
        *,
        interval_s: float | None = None,
        poll_s: float = 5.0,
    ) -> None:
        self.service = service
        self.interval_s = (
            float(interval_s) if interval_s is not None else service.retrain_interval_s
        )
        self.poll_s = max(0.05, float(poll_s))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_error: str | None = None
        self._runs = 0

    @property
    def last_error(self) -> str | None:
        return self._last_error

    @property
    def runs(self) -> int:
        return self._runs

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="samanvay-forecast-retrain", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=2.0)
        self._thread = None

    def tick(self) -> dict[str, Any] | None:
        try:
            result = self.service.retrain_if_due()
            try:
                from backend.app.forecast.snapshot_store import capture_snapshots

                capture_snapshots(self.service.database, self.service)
            except Exception:  # noqa: BLE001 - snapshot capture must not stop retraining
                LOG.exception("Forecast snapshot capture failed")
            self._runs += 1
            self._last_error = None
            return result
        except Exception as exc:  # noqa: BLE001 - scheduler never kills ingest
            LOG.exception("Forecast retrain monitor tick failed")
            self._last_error = str(exc)
            return None

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.tick()
            self._stop.wait(self.poll_s)


def _nearest_value(
    points: Sequence[tuple[float, float]], target: float, tolerance_s: float
) -> float | None:
    if not points:
        return None
    timestamps = [item[0] for item in points]
    index = bisect.bisect_left(timestamps, target)
    candidates = []
    if index < len(points):
        candidates.append(points[index])
    if index > 0:
        candidates.append(points[index - 1])
    stamp, value = min(candidates, key=lambda item: abs(item[0] - target))
    if abs(stamp - target) <= tolerance_s:
        return float(value)
    return None


def _unavailable_output(status: str, reason: str | None) -> dict[str, Any]:
    return {
        "value": None,
        "model": "none",
        "status": "unavailable" if status != STATUS_OUT_OF_RANGE else status,
        "clipped": False,
        "raw_value": None,
        "bounds": {"min": MODEL_BOUNDS[0], "max": MODEL_BOUNDS[1]},
        "warning": None,
        "reason": reason,
        "fallback_reason": None,
    }


def training_examples_from_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    farm_id: str,
    feature_names_arg: Sequence[str] | None = None,
    include_rain: bool = False,
    watering_completed: Sequence[float] = (),
    exclude_intervals: Sequence[tuple[float, float]] = (),
) -> list[TrainingExample]:
    """Helper used by evaluation to convert observations into examples."""
    observations = [item if isinstance(item, Observation) else Observation(**item) for item in rows]
    del feature_names_arg
    return build_training_examples(
        observations,
        watering_completed_timestamps=watering_completed,
        exclude_intervals=exclude_intervals,
        farm_id=farm_id,
        include_rain=include_rain,
    )


def feature_rows_from_observations(
    observations: Sequence[Observation],
    *,
    farm_id: str,
    include_rain: bool = False,
) -> list[Any]:
    return extract_feature_rows(observations, farm_id=farm_id, include_rain=include_rain)
