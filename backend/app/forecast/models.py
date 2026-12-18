"""Model 2 (Ridge) and Model 3 (HistGradientBoostingRegressor).

Both models use the same feature schema, the same training-only preprocessing
pipeline and the same chronological validation split. Gradient boosting is
selected only when it demonstrably beats Ridge on held-out validation data.

Compatibility note: Ridge is solved directly with NumPy normal equations so
it does not need scikit-learn's compiled extensions. HistGradientBoosting is
imported lazily; if the runtime blocks its DLLs or the library is missing,
training reports ``GRADIENT_BOOSTING_UNAVAILABLE`` and falls back to Ridge.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from backend.app.forecast.evaluation import (
    EvaluationMetrics,
    mean_absolute_error,
    r_squared,
)
from backend.app.forecast.features import (
    FeaturePreprocessor,
    feature_names,
)
from backend.app.forecast.training_data import TrainingExample

RIDGE_ALPHA = 1.0
MIN_RIDGE_SAMPLES = 5
BOOSTING_MIN_SAMPLES = 80
BOOSTING_MIN_SPAN_S = 2 * 24 * 3600.0

MODEL_RIDGE = "ridge"
MODEL_BOOSTING = "gradient_boosting"

BOOSTING_PARAMS: dict[str, Any] = {
    "max_iter": 60,
    "max_depth": 3,
    "learning_rate": 0.1,
    "random_state": 0,
    "early_stopping": False,
    "l2_regularization": 0.0,
}


def _samples_with_target(examples: list[TrainingExample], horizon_s: int) -> list[TrainingExample]:
    return [item for item in examples if item.target(horizon_s) is not None]


def persistence_predictions(examples: list[TrainingExample]) -> list[float]:
    return [float(item.current_moisture) for item in examples]


def evaluate_model(
    model: DirectForecastModel,
    examples: list[TrainingExample],
    *,
    horizon_s: int,
    provenance: str = "unknown",
) -> EvaluationMetrics:
    usable = _samples_with_target(examples, horizon_s)
    y_true = [float(item.target(horizon_s)) for item in usable]  # type: ignore[arg-type]
    predictions = [model.predict_raw(item.features) for item in usable]
    persistence = persistence_predictions(usable)
    mae = mean_absolute_error(y_true, predictions)
    persistence_mae = mean_absolute_error(y_true, persistence)
    beats = None
    if mae is not None and persistence_mae is not None:
        beats = mae < persistence_mae
    return EvaluationMetrics(
        farm_id=model.farm_id,
        horizon_s=horizon_s,
        model_name=model.kind,
        model_version=model.version,
        provenance=provenance,
        sample_count=len(usable),
        mae=mae,
        r2=r_squared(y_true, predictions),
        interval_start=usable[0].ts if usable else None,
        interval_end=usable[-1].ts if usable else None,
        persistence_mae=persistence_mae,
        persistence_r2=r_squared(y_true, persistence),
        persistence_sample_count=len(usable),
        beats_persistence=beats,
    )


def persistence_metrics(
    examples: list[TrainingExample],
    *,
    horizon_s: int,
    farm_id: str = "",
    provenance: str = "unknown",
) -> EvaluationMetrics:
    usable = _samples_with_target(examples, horizon_s)
    y_true = [float(item.target(horizon_s)) for item in usable]  # type: ignore[arg-type]
    predictions = persistence_predictions(usable)
    mae = mean_absolute_error(y_true, predictions)
    return EvaluationMetrics(
        farm_id=farm_id,
        horizon_s=horizon_s,
        model_name="persistence",
        model_version="baseline",
        provenance=provenance,
        sample_count=len(usable),
        mae=mae,
        r2=r_squared(y_true, predictions),
        interval_start=usable[0].ts if usable else None,
        interval_end=usable[-1].ts if usable else None,
        persistence_mae=mae,
        persistence_r2=r_squared(y_true, predictions),
        persistence_sample_count=len(usable),
        beats_persistence=None,
    )


@dataclass
class DirectForecastModel:
    kind: str
    farm_id: str
    horizon_s: int
    feature_names: tuple[str, ...]
    preprocessor: FeaturePreprocessor
    version: str
    trained_at: str
    training_window_start: float | None
    training_window_end: float | None
    training_sample_count: int
    provenance: str
    validation_metrics: dict[str, Any] | None = None
    eligible: bool = False
    selection_reason: str | None = None
    coef: list[float] | None = None
    intercept: float | None = None
    estimator: Any | None = None
    hyperparameters: dict[str, Any] = field(default_factory=dict)

    def predict_raw(self, features: dict[str, float | None]) -> float | None:
        try:
            vector = np.asarray(self.preprocessor.transform_dict(features), dtype=float).reshape(
                1, -1
            )
            if self.kind == MODEL_RIDGE:
                if self.coef is None or self.intercept is None:
                    return None
                value = float(
                    vector.reshape(-1) @ np.asarray(self.coef, dtype=float) + float(self.intercept)
                )
            elif self.kind == MODEL_BOOSTING:
                if self.estimator is None:
                    return None
                value = float(np.ravel(self.estimator.predict(vector))[0])
            else:
                return None
        except Exception:  # noqa: BLE001 - a model failure is reported, not faked
            return None
        return value if math.isfinite(value) else None

    def metadata(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "kind": self.kind,
            "farm_id": self.farm_id,
            "horizon_s": self.horizon_s,
            "feature_names": list(self.feature_names),
            "feature_schema_version": "1.0.0",
            "preprocessor": self.preprocessor.to_dict(),
            "version": self.version,
            "trained_at": self.trained_at,
            "training_window_start": self.training_window_start,
            "training_window_end": self.training_window_end,
            "training_sample_count": self.training_sample_count,
            "provenance": self.provenance,
            "validation_metrics": self.validation_metrics,
            "eligible": self.eligible,
            "selection_reason": self.selection_reason,
            "hyperparameters": dict(self.hyperparameters),
        }
        if self.kind == MODEL_RIDGE:
            payload["coef"] = list(self.coef or [])
            payload["intercept"] = self.intercept
        return payload


def fit_ridge_model(
    *,
    farm_id: str,
    train_examples: list[TrainingExample],
    horizon_s: int,
    version: str,
    trained_at: str,
    provenance: str,
    include_rain: bool = False,
    alpha: float = RIDGE_ALPHA,
) -> tuple[DirectForecastModel | None, str | None]:
    """Fit one Ridge model for one farm and horizon."""
    samples = _samples_with_target(train_examples, horizon_s)
    if len(samples) < MIN_RIDGE_SAMPLES:
        return None, "INSUFFICIENT_TRAINING_SAMPLES"
    names = feature_names(include_rain)
    long_names = names
    if getattr(samples[0], "features", None) and set(samples[0].features) != set(long_names):
        # Honour the schema actually stored on the examples.
        long_names = tuple(samples[0].features.keys())
    preprocessor = FeaturePreprocessor(feature_names=long_names)
    try:
        preprocessor.fit([item.features for item in samples])
        matrix = preprocessor.transform([item.features for item in samples])
        targets = np.asarray(
            [float(item.target(horizon_s)) for item in samples],  # type: ignore[arg-type]
            dtype=float,
        )
        if matrix.ndim != 2 or matrix.shape[0] != targets.shape[0]:
            return None, "RIDGE_FIT_FAILED"
        if not np.all(np.isfinite(matrix)) or not np.all(np.isfinite(targets)):
            return None, "RIDGE_FIT_FAILED"
        # Closed-form Ridge with an unpenalised intercept (centred design),
        # identical in objective to sklearn's Ridge(alpha=alpha, fit_intercept=True).
        x_mean = np.mean(matrix, axis=0)
        y_mean = float(np.mean(targets))
        centred = matrix - x_mean
        centred_y = targets - y_mean
        gram = centred.T @ centred
        gram.flat[:: gram.shape[0] + 1] += float(alpha)
        rhs = centred.T @ centred_y
        try:
            weights = np.linalg.solve(gram, rhs)
        except np.linalg.LinAlgError:
            weights = np.linalg.lstsq(gram, rhs, rcond=None)[0]
        if not np.all(np.isfinite(weights)):
            return None, "RIDGE_FIT_FAILED"
        coef = [float(value) for value in np.ravel(weights)]
        intercept = float(y_mean - np.dot(x_mean, weights))
        if not math.isfinite(intercept):
            return None, "RIDGE_FIT_FAILED"
        model = DirectForecastModel(
            kind=MODEL_RIDGE,
            farm_id=farm_id,
            horizon_s=horizon_s,
            feature_names=long_names,
            preprocessor=preprocessor,
            version=version,
            trained_at=trained_at,
            training_window_start=samples[0].ts,
            training_window_end=samples[-1].ts,
            training_sample_count=len(samples),
            provenance=provenance,
            coef=coef,
            intercept=intercept,
            hyperparameters={
                "alpha": float(alpha),
                "solver": "numpy_normal_equations",
            },
        )
    except Exception:  # noqa: BLE001 - return an explicit failure
        return None, "RIDGE_FIT_FAILED"
    return model, None


def boosting_eligible(
    examples: list[TrainingExample],
    horizon_s: int,
    *,
    min_samples: int = BOOSTING_MIN_SAMPLES,
    min_span_s: float = BOOSTING_MIN_SPAN_S,
) -> tuple[bool, str | None]:
    samples = _samples_with_target(examples, horizon_s)
    if len(samples) < min_samples:
        return False, "INSUFFICIENT_TRAINING_SAMPLES_FOR_BOOSTING"
    span = samples[-1].ts - samples[0].ts
    if span < min_span_s:
        return False, "TRAINING_SPAN_TOO_SHORT_FOR_BOOSTING"
    return True, None


def _load_hist_gradient_boosting() -> Any:
    """Import sklearn's HistGradientBoostingRegressor on demand."""
    from sklearn.ensemble import HistGradientBoostingRegressor

    return HistGradientBoostingRegressor


def fit_boosting_model(
    *,
    farm_id: str,
    train_examples: list[TrainingExample],
    horizon_s: int,
    version: str,
    trained_at: str,
    provenance: str,
    include_rain: bool = False,
) -> tuple[DirectForecastModel | None, str | None]:
    """Fit one gradient-boosting model when the training span is sufficient."""
    eligible, reason = boosting_eligible(train_examples, horizon_s)
    if not eligible:
        return None, reason
    try:
        hist_gradient_boosting = _load_hist_gradient_boosting()
    except Exception:  # noqa: BLE001 - unavailable library falls back to Ridge
        return None, "GRADIENT_BOOSTING_UNAVAILABLE"
    samples = _samples_with_target(train_examples, horizon_s)
    names = feature_names(include_rain)
    long_names = names
    if getattr(samples[0], "features", None) and set(samples[0].features) != set(long_names):
        long_names = tuple(samples[0].features.keys())
    preprocessor = FeaturePreprocessor(feature_names=long_names)
    try:
        preprocessor.fit([item.features for item in samples])
        matrix = preprocessor.transform([item.features for item in samples])
        targets = np.asarray(
            [float(item.target(horizon_s)) for item in samples],  # type: ignore[arg-type]
            dtype=float,
        )
        estimator = hist_gradient_boosting(**BOOSTING_PARAMS)
        estimator.fit(matrix, targets)
        model = DirectForecastModel(
            kind=MODEL_BOOSTING,
            farm_id=farm_id,
            horizon_s=horizon_s,
            feature_names=long_names,
            preprocessor=preprocessor,
            version=version,
            trained_at=trained_at,
            training_window_start=samples[0].ts,
            training_window_end=samples[-1].ts,
            training_sample_count=len(samples),
            provenance=provenance,
            estimator=estimator,
            hyperparameters=dict(BOOSTING_PARAMS),
        )
    except Exception:  # noqa: BLE001 - fallback to Ridge
        return None, "GRADIENT_BOOSTING_FIT_FAILED"
    return model, None


def fit_and_select_for_horizon(
    *,
    farm_id: str,
    train_examples: list[TrainingExample],
    validation_examples: list[TrainingExample],
    horizon_s: int,
    version: str,
    trained_at: str,
    provenance: str,
    include_rain: bool = False,
    allow_boosting: bool = True,
) -> dict[str, Any]:
    """Fit Ridge, optionally fit Boosting, and select using validation MAE.

    Returns a dictionary with ``ridge``, ``boosting``, ``selected_model``,
    ``validation_metrics`` and ``errors``. A model is never selected just
    because it trained successfully.
    """
    errors: dict[str, str] = {}
    ridge, ridge_error = fit_ridge_model(
        farm_id=farm_id,
        train_examples=train_examples,
        horizon_s=horizon_s,
        version=version,
        trained_at=trained_at,
        provenance=provenance,
        include_rain=include_rain,
    )
    if ridge_error:
        errors["ridge"] = ridge_error
    persistence = persistence_metrics(
        validation_examples,
        horizon_s=horizon_s,
        farm_id=farm_id,
        provenance=provenance,
    )
    ridge_metrics = None
    if ridge is not None:
        ridge_metrics = evaluate_model(
            ridge, validation_examples, horizon_s=horizon_s, provenance=provenance
        )
        ridge.validation_metrics = ridge_metrics.as_dict()
        ridge.eligible = bool(ridge_metrics.beats_persistence)
        ridge.selection_reason = (
            "VALIDATED_BETTER_THAN_PERSISTENCE" if ridge.eligible else "NOT_BETTER_THAN_PERSISTENCE"
        )

    boosting = None
    boosting_metrics = None
    boosting_reason = None
    if allow_boosting:
        boosting, boosting_reason = fit_boosting_model(
            farm_id=farm_id,
            train_examples=train_examples,
            horizon_s=horizon_s,
            version=version,
            trained_at=trained_at,
            provenance=provenance,
            include_rain=include_rain,
        )
        if boosting_reason:
            errors["gradient_boosting"] = boosting_reason
        if boosting is not None:
            boosting_metrics = evaluate_model(
                boosting,
                validation_examples,
                horizon_s=horizon_s,
                provenance=provenance,
            )
            boosting.validation_metrics = boosting_metrics.as_dict()
            ridge_mae = ridge_metrics.mae if ridge_metrics else None
            if (
                boosting_metrics.mae is not None
                and ridge_mae is not None
                and boosting_metrics.mae < ridge_mae
                and (ridge.eligible if ridge is not None else False)
            ):
                boosting.eligible = True
                boosting.selection_reason = "VALIDATED_BETTER_THAN_RIDGE"
            else:
                boosting.eligible = False
                boosting.selection_reason = "NOT_BETTER_THAN_RIDGE"

    selected_model = "none"
    selected_reason = "NO_VALIDATED_MODEL"
    if boosting is not None and boosting.eligible:
        selected_model = MODEL_BOOSTING
        selected_reason = "VALIDATED_BETTER_THAN_RIDGE"
    elif ridge is not None and ridge.eligible:
        selected_model = MODEL_RIDGE
        selected_reason = "VALIDATED_BETTER_THAN_PERSISTENCE"
    elif ridge is not None:
        selected_reason = "RIDGE_NOT_BETTER_THAN_PERSISTENCE"
    elif ridge_error:
        selected_reason = ridge_error

    return {
        "ridge": ridge,
        "boosting": boosting,
        "selected_model": selected_model,
        "selection_reason": selected_reason,
        "validation_metrics": {
            "ridge": ridge_metrics.as_dict() if ridge_metrics else None,
            "gradient_boosting": (boosting_metrics.as_dict() if boosting_metrics else None),
            "persistence": persistence.as_dict(),
        },
        "errors": errors,
    }
