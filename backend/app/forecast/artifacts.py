"""Filesystem persistence for S-17 model artifacts.

Model artifacts are stored under ``data/forecast_models`` (never in the
production telemetry database). Each farm has a metadata JSON file; Ridge
parameters and preprocessing are plain JSON and gradient-boosting estimators
are stored as a companion pickle. Version metadata and failed training
attempts are preserved across backend restarts.
"""

from __future__ import annotations

import json
import logging
import os
import pickle
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from backend.app.forecast.features import FeaturePreprocessor, feature_names
from backend.app.forecast.models import (
    MODEL_BOOSTING,
    DirectForecastModel,
)

LOG = logging.getLogger("samanvay.forecast.artifacts")

ATTEMPTS_FILE = "training_attempts.json"
MAX_ATTEMPTS = 200


def _atomic_write_text(path: Path, text: str) -> None:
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


class FarmArtifact:
    """One farm's persisted model bundle and metadata."""

    def __init__(
        self,
        *,
        farm_id: str,
        version: str,
        version_number: int,
        trained_at: str,
        trained_ts: float,
        provenance: str,
        feature_names_used: list[str],
        feature_schema_version: str,
        training_window_start: float | None,
        training_window_end: float | None,
        sample_count: int,
        selected: dict[str, dict[str, Any]],
        validation_metrics: dict[str, Any],
        exponential: dict[str, Any] | None,
        models: dict[str, DirectForecastModel],
        errors: dict[str, str] | None = None,
        source_paths: list[str] | None = None,
        rain_probability_available: bool = False,
        weather_provenance: dict[str, Any] | None = None,
    ) -> None:
        self.farm_id = farm_id
        self.version = version
        self.version_number = version_number
        self.trained_at = trained_at
        self.trained_ts = trained_ts
        self.provenance = provenance
        self.feature_names_used = feature_names_used
        self.feature_schema_version = feature_schema_version
        self.training_window_start = training_window_start
        self.training_window_end = training_window_end
        self.sample_count = sample_count
        self.selected = selected
        self.validation_metrics = validation_metrics
        self.exponential = exponential
        self.models = models
        self.errors = errors or {}
        self.source_paths = source_paths or []
        self.rain_probability_available = rain_probability_available
        self.weather_provenance = dict(weather_provenance or {})

    def model(self, kind: str, horizon_s: int) -> DirectForecastModel | None:
        return self.models.get(f"{kind}_{horizon_s}")

    def selected_model(self, horizon_s: int) -> str:
        item = self.selected.get(str(horizon_s)) or {}
        return str(item.get("model") or "none")

    def metadata(self) -> dict[str, Any]:
        return {
            "schema_version": "1.0.0",
            "farm_id": self.farm_id,
            "version": self.version,
            "version_number": self.version_number,
            "trained_at": self.trained_at,
            "trained_at_epoch": self.trained_ts,
            "provenance": self.provenance,
            "feature_names": list(self.feature_names_used),
            "feature_schema_version": self.feature_schema_version,
            "training_window_start": self.training_window_start,
            "training_window_end": self.training_window_end,
            "sample_count": self.sample_count,
            "selected_models": dict(self.selected),
            "validation_metrics": dict(self.validation_metrics),
            "exponential": dict(self.exponential) if self.exponential else None,
            "models": {key: model.metadata() for key, model in self.models.items()},
            "errors": dict(self.errors),
            "source_paths": list(self.source_paths),
            "rain_probability_available": self.rain_probability_available,
            "weather_provenance": dict(self.weather_provenance),
        }

    def as_dict(self) -> dict[str, Any]:
        return self.metadata()


class ArtifactStore:
    """Read/write artifact bundles under one directory."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    def save(
        self, artifact: FarmArtifact, models_with_estimator: Mapping[str, Any] | None = None
    ) -> None:
        directory = self.root / artifact.farm_id
        directory.mkdir(parents=True, exist_ok=True)
        estimators = models_with_estimator or {}
        for key, model in artifact.models.items():
            pickle_name: str | None = None
            if model.kind == MODEL_BOOSTING and model.estimator is not None:
                pickle_name = f"{key}.pkl"
                payload = pickle.dumps(model.estimator, protocol=pickle.HIGHEST_PROTOCOL)
                pickle_path = directory / pickle_name
                _atomic_write_text(pickle_path, "")
                with pickle_path.open("wb") as handle:
                    handle.write(payload)
            elif key in estimators:
                pickle_name = f"{key}.pkl"
                with (directory / pickle_name).open("wb") as handle:
                    pickle.dump(estimators[key], handle, protocol=pickle.HIGHEST_PROTOCOL)
            if model.kind == MODEL_BOOSTING and pickle_name is not None:
                model.hyperparameters["estimator_file"] = pickle_name
        metadata = artifact.metadata()
        _atomic_write_text(
            directory / "metadata.json",
            json.dumps(metadata, indent=2, sort_keys=True) + "\n",
        )

    def load_all(self) -> dict[str, FarmArtifact]:
        artifacts: dict[str, FarmArtifact] = {}
        if not self.root.is_dir():
            return artifacts
        for directory in sorted(self.root.iterdir()):
            if not directory.is_dir():
                continue
            metadata_path = directory / "metadata.json"
            if not metadata_path.is_file():
                continue
            try:
                payload = json.loads(metadata_path.read_text(encoding="utf-8"))
            except OSError, ValueError:
                LOG.warning("Skipping unreadable model metadata: %s", metadata_path)
                continue
            try:
                artifact = self._build_artifact(directory, payload)
            except Exception:  # noqa: BLE001 - a broken artifact must not stop startup
                LOG.exception("Skipping broken model artifact in %s", directory)
                continue
            artifacts[artifact.farm_id] = artifact
        return artifacts

    def _build_artifact(self, directory: Path, payload: Mapping[str, Any]) -> FarmArtifact:
        models: dict[str, DirectForecastModel] = {}
        models_payload = payload.get("models") or {}
        if isinstance(models_payload, Mapping):
            for key, raw in models_payload.items():
                if not isinstance(raw, Mapping):
                    continue
                kind = str(raw.get("kind"))
                preprocessor = FeaturePreprocessor.from_dict(raw.get("preprocessor") or {})
                estimator = None
                if kind == MODEL_BOOSTING:
                    pickle_name = raw.get("hyperparameters", {}).get("estimator_file")
                    if not pickle_name:
                        pickle_name = f"{key}.pkl"
                    pickle_path = directory / str(pickle_name)
                    if not pickle_path.is_file():
                        continue
                    with pickle_path.open("rb") as handle:
                        estimator = pickle.load(handle)  # noqa: S301 - local artifact
                model = DirectForecastModel(
                    kind=kind,
                    farm_id=str(raw.get("farm_id") or payload.get("farm_id")),
                    horizon_s=int(raw.get("horizon_s") or 0),
                    feature_names=tuple(str(item) for item in raw.get("feature_names", [])),
                    preprocessor=preprocessor,
                    version=str(raw.get("version") or ""),
                    trained_at=str(raw.get("trained_at") or ""),
                    training_window_start=raw.get("training_window_start"),
                    training_window_end=raw.get("training_window_end"),
                    training_sample_count=int(raw.get("training_sample_count") or 0),
                    provenance=str(raw.get("provenance") or "UNKNOWN"),
                    validation_metrics=raw.get("validation_metrics"),
                    eligible=bool(raw.get("eligible", False)),
                    selection_reason=raw.get("selection_reason"),
                    coef=raw.get("coef"),
                    intercept=raw.get("intercept"),
                    estimator=estimator,
                    hyperparameters=dict(raw.get("hyperparameters") or {}),
                )
                if model.kind == MODEL_BOOSTING and estimator is None:
                    continue
                models[str(key)] = model
        return FarmArtifact(
            farm_id=str(payload.get("farm_id")),
            version=str(payload.get("version") or ""),
            version_number=int(payload.get("version_number") or 0),
            trained_at=str(payload.get("trained_at") or ""),
            trained_ts=float(payload.get("trained_at_epoch") or 0.0),
            provenance=str(payload.get("provenance") or "UNKNOWN"),
            feature_names_used=[str(item) for item in payload.get("feature_names", [])]
            or list(feature_names(False)),
            feature_schema_version=str(payload.get("feature_schema_version") or "1.0.0"),
            training_window_start=payload.get("training_window_start"),
            training_window_end=payload.get("training_window_end"),
            sample_count=int(payload.get("sample_count") or 0),
            selected=dict(payload.get("selected_models") or {}),
            validation_metrics=dict(payload.get("validation_metrics") or {}),
            exponential=payload.get("exponential"),
            models=models,
            errors=dict(payload.get("errors") or {}),
            source_paths=[str(item) for item in payload.get("source_paths", [])],
            rain_probability_available=bool(payload.get("rain_probability_available", False)),
            weather_provenance=dict(payload.get("weather_provenance") or {}),
        )

    # ------------------------------------------------------------------
    # Training attempt log
    # ------------------------------------------------------------------
    @property
    def attempts_path(self) -> Path:
        return self.root / ATTEMPTS_FILE

    def load_attempts(self) -> list[dict[str, Any]]:
        if not self.attempts_path.is_file():
            return []
        try:
            payload = json.loads(self.attempts_path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            return []
        if isinstance(payload, dict):
            payload = payload.get("attempts", [])
        return [item for item in payload if isinstance(item, dict)][-MAX_ATTEMPTS:]

    def record_attempt(self, attempt: Mapping[str, Any]) -> list[dict[str, Any]]:
        attempts = self.load_attempts()
        attempts.append(dict(attempt))
        attempts = attempts[-MAX_ATTEMPTS:]
        _atomic_write_text(
            self.attempts_path,
            json.dumps({"attempts": attempts}, indent=2, sort_keys=True) + "\n",
        )
        return attempts
