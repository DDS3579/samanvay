"""S-17 forecaster tests: features, models, evaluation, TTC, service and S-10."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.app.db import Database
from backend.app.engine.urgency import (
    METHOD_FORECAST_TTC,
    ForecastTtcInput,
    MoistureObservation,
    UrgencyPolicy,
    WateringEvent,
    evaluate_urgency,
    load_urgency_policy_data,
)
from backend.app.forecast import models as forecast_models
from backend.app.forecast.evaluation import (
    chronological_indices,
    chronological_split_examples,
    mean_absolute_error,
    r_squared,
)
from backend.app.forecast.exponential import fit_exponential_decay, predict_exponential
from backend.app.forecast.features import (
    FEATURE_NAMES_WITH_RAIN,
    FeaturePreprocessor,
    Observation,
    causal_smoothed_series,
    extract_feature_rows,
    extract_prediction_features,
    feature_names,
    hour_encoding,
    minutes_since_watering,
    timestamp_slope,
)
from backend.app.forecast.models import (
    MODEL_BOOSTING,
    MODEL_RIDGE,
    DirectForecastModel,
    boosting_eligible,
    evaluate_model,
    fit_and_select_for_horizon,
    fit_ridge_model,
    persistence_metrics,
)
from backend.app.forecast.service import ForecastService
from backend.app.forecast.training_data import TrainingExample, build_training_examples
from backend.app.forecast.ttc import (
    TTC_AVAILABLE,
    TTC_BEYOND_HORIZON,
    TTC_STEP_S,
    TTC_UNAVAILABLE,
    project_ttc,
)
from backend.app.main import create_app
from backend.app.models import CommandRecord, Reading
from backend.app.state import WorldState
from backend.app.urgency_service import UrgencyService
from backend.tests.test_api import FakeBridge

T0 = datetime(2026, 1, 1, 12, 0, 0)


def epoch(value: datetime) -> float:
    return float(value.replace(tzinfo=UTC).timestamp())


# =====================================
# FEATURES
# =====================================


def test_timestamp_slopes_use_time_not_row_counts():
    points = [(0.0, 40.0), (300.0, 39.5), (2700.0, 34.5), (3600.0, 34.0)]
    slope_1h = timestamp_slope(points, end_ts=3600.0, window_s=3600.0)
    assert slope_1h is not None
    slope_15m = timestamp_slope(points, end_ts=3600.0, window_s=900.0)
    assert slope_15m is not None
    # A 60-second window has only one point in range; no slope is invented.
    assert timestamp_slope(points, end_ts=3600.0, window_s=60.0) is None
    assert slope_1h < 0.0
    assert slope_15m == pytest.approx((34.0 - 34.5) / (900.0 / 3600.0), rel=0.2)


def test_smoothing_is_causal_and_does_not_leak_future_rows():
    observations = [
        Observation(ts=0, soil_moisture_pct=40.0),
        Observation(ts=600, soil_moisture_pct=30.0),
        Observation(ts=1200, soil_moisture_pct=90.0),
    ]
    full = causal_smoothed_series(observations)
    prefix = causal_smoothed_series(observations[:2])
    assert full[:2] == prefix
    assert full[0] == 40.0
    assert full[1] == pytest.approx(0.3 * 30.0 + 0.7 * 40.0)


def test_hour_encoding_is_cyclical_and_repeats_daily():
    first = hour_encoding(3600.0)
    later = hour_encoding(3600.0 + 86400.0)
    assert first == pytest.approx(later)
    assert first[0] ** 2 + first[1] ** 2 == pytest.approx(1.0)


def test_minutes_since_watering_uses_only_past_verified_completions():
    assert minutes_since_watering(1000.0, ()) is None
    assert minutes_since_watering(1000.0, (2000.0,)) is None
    assert minutes_since_watering(1600.0, (1000.0,)) == pytest.approx(10.0)
    assert minutes_since_watering(1600.0, (1000.0, 1400.0)) == pytest.approx(200 / 60)


def test_missing_environmental_readings_stay_none_and_are_not_zero():
    rows = extract_feature_rows(
        [Observation(ts=0, soil_moisture_pct=40.0, calibrated=True, quality="valid")]
    )
    assert rows[0].features["air_temperature_c"] is None
    assert rows[0].features["humidity_pct"] is None
    assert rows[0].features["soil_temperature_c"] is None
    assert "air_temperature_c" in rows[0].missing


def test_invalid_and_uncalibrated_observations_are_excluded_and_preserve_gaps():
    observations = [
        Observation(ts=0, soil_moisture_pct=40.0),
        Observation(ts=600, soil_moisture_pct=39.0, calibrated=False),
        Observation(ts=1200, soil_moisture_pct=38.0, quality="invalid"),
        Observation(ts=1800, soil_moisture_pct=37.0),
    ]
    rows = extract_feature_rows(observations)
    assert [row.ts for row in rows] == [0.0, 1800.0]
    features = extract_prediction_features(observations, prediction_ts=1800.0)
    assert features.last_valid_moisture == 37.0
    # The 30-minute slope only sees the two valid points 30 minutes apart.
    assert features.features["moisture_slope_30m"] is not None


def test_rain_probability_remains_unavailable_before_s19():
    assert "rain_probability_6h" not in feature_names(False)
    assert "rain_probability_6h" in feature_names(True)
    assert feature_names(True) == FEATURE_NAMES_WITH_RAIN
    features = extract_prediction_features(
        [Observation(ts=0, soil_moisture_pct=40.0)], prediction_ts=0.0
    )
    assert features.rain_probability_available is False
    assert "rain_probability_6h" not in features.features


def test_feature_rows_keep_farms_separate():
    rows_a = extract_feature_rows([Observation(ts=0, soil_moisture_pct=40.0)], farm_id="farm_a")
    rows_b = extract_feature_rows([Observation(ts=0, soil_moisture_pct=70.0)], farm_id="farm_b")
    assert rows_a[0].farm_id == "farm_a"
    assert rows_b[0].farm_id == "farm_b"


def test_preprocessor_learns_medians_from_training_and_keeps_missing_indicators():
    preprocessor = FeaturePreprocessor(feature_names=("a", "b"))
    preprocessor.fit([{"a": 1.0, "b": 10.0}, {"a": 3.0, "b": None}])
    assert preprocessor.medians["b"] == 10.0
    vector = preprocessor.transform_dict({"a": 2.0, "b": None})
    assert vector.shape == (1, 4)
    assert vector[0, 3] == 1.0  # missing indicator for b


# =====================================
# EXPONENTIAL DECAY
# =====================================


def _exponential_observations(
    *, m_min: float = 15.0, m0: float = 55.0, k: float = 0.1, start: float = 0.0
):
    observations = []
    for index in range(25):
        ts = start + index * 300.0
        hours = (ts - start) / 3600.0
        observations.append(
            Observation(
                ts=ts,
                soil_moisture_pct=predict_exponential(m0, m_min=m_min, k_per_hour=k, hours=hours),
            )
        )
    return observations


def test_exponential_recovers_controlled_k():
    observations = _exponential_observations(k=0.1)
    fit = fit_exponential_decay("farm_a", observations, end_ts=observations[-1].ts, m_min=15.0)
    assert fit.valid is True
    assert fit.k_per_hour == pytest.approx(0.1, rel=1e-6)
    assert fit.sample_count == len(observations)
    assert fit.window_start is not None


def test_exponential_excludes_watering_rain_invalid_and_unstable_data():
    observations = _exponential_observations(k=0.1)
    end = observations[-1].ts
    excluded = fit_exponential_decay(
        "farm_a",
        observations,
        end_ts=end,
        m_min=15.0,
        exclude_intervals=[(observations[10].ts, observations[18].ts)],
    )
    assert excluded.sample_count <= 16
    assert excluded.sample_count < len(observations)
    with_invalid = [
        Observation(ts=item.ts, soil_moisture_pct=None, quality="invalid") if index >= 3 else item
        for index, item in enumerate(observations)
    ]
    invalid_fit = fit_exponential_decay("farm_a", with_invalid, end_ts=end, m_min=15.0)
    assert invalid_fit.valid is False
    assert invalid_fit.sample_count == 3
    too_few = fit_exponential_decay(
        "farm_a", observations[:2], end_ts=observations[1].ts, m_min=15.0
    )
    assert too_few.valid is False
    assert too_few.reason == "INSUFFICIENT_DRYING_HISTORY"
    near_min = [Observation(ts=item.ts, soil_moisture_pct=15.2) for item in observations]
    near_fit = fit_exponential_decay("farm_a", near_min, end_ts=end, m_min=15.0)
    assert near_fit.valid is False
    rising = [Observation(ts=i * 300.0, soil_moisture_pct=30.0 + i) for i in range(10)]
    assert not fit_exponential_decay("farm_a", rising, end_ts=rising[-1].ts, m_min=15.0).valid


# =====================================
# RIDGE / BOOSTING / EVALUATION
# =====================================


def _synthetic_examples(farm_id: str = "farm_a", count: int = 120) -> list[TrainingExample]:
    examples: list[TrainingExample] = []
    for index in range(count):
        ts = index * 1800.0
        current = 55.0 - index * 0.05
        features = {
            "smoothed_moisture": current,
            "moisture_slope_15m": -0.1,
            "moisture_slope_30m": None if index % 7 == 0 else -0.1,
            "moisture_slope_60m": -0.1,
            "air_temperature_c": 25.0,
            "humidity_pct": 50.0,
            "soil_temperature_c": 22.0,
            "hour_sin": math.sin(index),
            "hour_cos": math.cos(index),
            "minutes_since_watering": None,
        }
        examples.append(
            TrainingExample(
                farm_id=farm_id,
                ts=ts,
                features=features,
                targets={
                    1800: current - 0.05,
                    3600: current - 0.10,
                },
                current_moisture=current,
            )
        )
    return examples


def test_ridge_fits_per_farm_models_for_both_horizons_and_beats_persistence():
    examples = _synthetic_examples("farm_a")
    for horizon in (1800, 3600):
        model, error = fit_ridge_model(
            farm_id="farm_a",
            train_examples=examples,
            horizon_s=horizon,
            version="v1",
            trained_at="2026-01-01T00:00:00Z",
            provenance="SYNTHETIC",
        )
        assert error is None
        assert model is not None
        assert model.farm_id == "farm_a"
        assert model.horizon_s == horizon
        assert model.feature_names == feature_names(False)
    metrics = evaluate_model(model, examples[:20], horizon_s=3600, provenance="SYNTHETIC")
    baseline = persistence_metrics(
        examples[:20], horizon_s=3600, farm_id="farm_a", provenance="SYNTHETIC"
    )
    assert metrics.sample_count == 20
    assert metrics.mae is not None and metrics.mae < (baseline.mae or 0.0)
    assert metrics.beats_persistence is True


def test_ridge_handles_missing_features_and_insufficient_data():
    examples = _synthetic_examples()
    model, error = fit_ridge_model(
        farm_id="farm_a",
        train_examples=examples,
        horizon_s=1800,
        version="v1",
        trained_at="now",
        provenance="SYNTHETIC",
    )
    assert model is not None and error is None
    assert model.preprocessor.medians["moisture_slope_30m"] is not None
    prediction = model.predict_raw(examples[0].features)
    assert prediction is not None
    assert 0.0 <= prediction <= 100.0
    short, reason = fit_ridge_model(
        farm_id="farm_a",
        train_examples=examples[:2],
        horizon_s=1800,
        version="v1",
        trained_at="now",
        provenance="SYNTHETIC",
    )
    assert short is None and reason == "INSUFFICIENT_TRAINING_SAMPLES"


def test_training_examples_respect_target_gaps_invalid_rows_and_watering():
    observations = [Observation(ts=i * 1800.0, soil_moisture_pct=50.0 - i * 0.5) for i in range(8)]
    examples = build_training_examples(observations, farm_id="farm_a")
    assert examples[0].target(1800) == pytest.approx(49.5)
    assert examples[0].target(3600) == pytest.approx(49.0)
    # An invalid record inside the target horizon removes that target.
    broken = [
        Observation(ts=i * 1800.0, soil_moisture_pct=None, quality="invalid") if i == 2 else item
        for i, item in enumerate(observations)
    ]
    broken_examples = build_training_examples(broken, farm_id="farm_a")
    first = next(item for item in broken_examples if item.ts == 0.0)
    assert first.target(1800) is not None
    assert first.target(3600) is None
    # Watering interval excludes examples whose horizon crosses it.
    watered = build_training_examples(
        observations,
        farm_id="farm_a",
        exclude_intervals=[(700.0, 900.0)],
    )
    assert all(item.ts > 900.0 for item in watered if item.ts >= 700.0)


def test_boosting_eligibility_requires_enough_samples_and_span():
    assert boosting_eligible(_synthetic_examples(count=20), 1800)[0] is False
    assert boosting_eligible(_synthetic_examples(count=100), 1800)[0] is True


def test_gradient_boosting_falls_back_to_ridge_when_unavailable(monkeypatch):
    examples = _synthetic_examples(count=200)
    train, validation, _ = chronological_split_examples(examples, max_horizon_s=3600, fraction=0.8)
    monkeypatch.setattr(
        forecast_models,
        "_load_hist_gradient_boosting",
        lambda: (_ for _ in ()).throw(ImportError("blocked")),
    )
    result = fit_and_select_for_horizon(
        farm_id="farm_a",
        train_examples=train,
        validation_examples=validation,
        horizon_s=1800,
        version="v1",
        trained_at="now",
        provenance="SYNTHETIC",
    )
    assert result["selected_model"] == MODEL_RIDGE
    assert result["errors"]["gradient_boosting"] == "GRADIENT_BOOSTING_UNAVAILABLE"


def _constant_boosting_model(value: float) -> DirectForecastModel:
    examples = _synthetic_examples()
    preprocessor = FeaturePreprocessor(feature_names=feature_names(False))
    preprocessor.fit([item.features for item in examples])
    estimator = _ConstantEstimator(value)
    return DirectForecastModel(
        kind=MODEL_BOOSTING,
        farm_id="farm_a",
        horizon_s=1800,
        feature_names=feature_names(False),
        preprocessor=preprocessor,
        version="v1",
        trained_at="now",
        training_window_start=0.0,
        training_window_end=1.0,
        training_sample_count=100,
        provenance="SYNTHETIC",
        estimator=estimator,
    )


class _ConstantEstimator:
    def __init__(self, value: float) -> None:
        self.value = value

    def predict(self, matrix):  # noqa: ANN001
        return [self.value for _ in range(len(matrix))]


def test_boosting_selected_only_when_it_beats_ridge(monkeypatch):
    examples = _synthetic_examples(count=200)
    train, validation, _ = chronological_split_examples(examples, max_horizon_s=3600, fraction=0.8)
    monkeypatch.setattr(
        forecast_models,
        "fit_boosting_model",
        lambda **kwargs: (kwargs_bad_model(), None),
    )
    bad = fit_and_select_for_horizon(
        farm_id="farm_a",
        train_examples=train,
        validation_examples=validation,
        horizon_s=1800,
        version="v1",
        trained_at="now",
        provenance="SYNTHETIC",
    )
    assert bad["selected_model"] == MODEL_RIDGE
    assert bad["boosting"].eligible is False
    monkeypatch.setattr(
        forecast_models,
        "fit_boosting_model",
        lambda **kwargs: (kwargs_good_model(validation), None),
    )
    good = fit_and_select_for_horizon(
        farm_id="farm_a",
        train_examples=train,
        validation_examples=validation,
        horizon_s=1800,
        version="v1",
        trained_at="now",
        provenance="SYNTHETIC",
    )
    assert good["selected_model"] == MODEL_BOOSTING
    assert good["selection_reason"] == "VALIDATED_BETTER_THAN_RIDGE"


def kwargs_bad_model() -> DirectForecastModel:
    return _constant_boosting_model(0.0)


def kwargs_good_model(validation: list[TrainingExample]) -> DirectForecastModel:
    model = _constant_boosting_model(0.0)
    # Prediction equals the validation target for this synthetic fixture.
    model.estimator = _TargetEstimator(validation)
    return model


class _TargetEstimator:
    def __init__(self, validation: list[TrainingExample]) -> None:
        self.values = iter(
            [item.target(1800) for item in validation if item.target(1800) is not None]
        )

    def predict(self, matrix):  # noqa: ANN001
        return [next(self.values) for _ in range(len(matrix))]


def test_evaluation_metrics_and_undefined_r_squared():
    assert mean_absolute_error([1.0, 2.0], [1.5, None]) == pytest.approx(0.5)
    assert r_squared([5.0], [5.0]) is None
    assert r_squared([5.0, 5.0], [5.0, 5.0]) is None
    assert r_squared([1.0, 2.0], [1.0, 2.0]) == pytest.approx(1.0)
    train_idx, val_idx = chronological_indices(10)
    assert list(train_idx) == list(range(8))
    assert list(val_idx) == [8, 9]
    split_train, split_val, boundary = chronological_split_examples(
        _synthetic_examples(count=10), max_horizon_s=3600, fraction=0.8
    )
    assert boundary is not None
    assert max(item.ts + 3600 for item in split_train) <= boundary
    assert min(item.ts for item in split_val) >= boundary


# =====================================
# TTC
# =====================================


def test_ttc_crosses_threshold_in_five_minute_steps_without_watering():
    steps = {"count": 0}

    def drying(moisture: float, dt_hours: float) -> float:
        steps["count"] += 1
        return moisture - 1.0

    result = project_ttc(
        current_moisture=30.0,
        critical_threshold=25.0,
        step_fn=drying,
        dynamics="custom",
        model_source="test",
    )
    assert result.status == TTC_AVAILABLE
    assert result.available is True
    assert result.hours == pytest.approx(5 * TTC_STEP_S / 3600.0)
    assert result.steps == 5
    assert steps["count"] == 5


def test_ttc_uses_farm_threshold_and_reports_beyond_horizon_or_unavailable():
    already = project_ttc(
        current_moisture=20.0,
        critical_threshold=25.0,
        m_min=15.0,
        k_per_hour=0.1,
    )
    assert already.status == "already_critical"
    assert already.hours == 0.0
    beyond = project_ttc(
        current_moisture=60.0,
        critical_threshold=25.0,
        m_min=15.0,
        k_per_hour=0.0001,
        horizon_h=2.0,
    )
    assert beyond.status == TTC_BEYOND_HORIZON
    assert beyond.hours is None
    unsupported = project_ttc(
        current_moisture=60.0,
        critical_threshold=25.0,
        step_fn=lambda moisture, dt: moisture + 1.0,
        dynamics="bad",
    )
    assert unsupported.status == TTC_UNAVAILABLE
    assert unsupported.hours is None
    no_model = project_ttc(
        current_moisture=60.0,
        critical_threshold=25.0,
        m_min=15.0,
        k_per_hour=None,
    )
    assert no_model.status == TTC_UNAVAILABLE


# =====================================
# SERVICE / API / S-10
# =====================================


def _seed_readings(
    db: Database,
    *,
    node_id: str,
    now: datetime,
    hours: float = 48.0,
    start_moisture: float = 62.0,
    k_per_hour: float = 0.02,
    m_min: float = 15.0,
    calibration_id: str = "cal-v1",
) -> None:
    del k_per_hour
    end = now
    start = now - timedelta(hours=hours)
    moisture = start_moisture
    with db.session() as session:
        stamp = start
        while stamp <= end:
            session.add(
                Reading(
                    ts=stamp,
                    node_id=node_id,
                    metric="soil_raw",
                    raw=2400.0,
                    value=moisture,
                    unit="%",
                    quality="valid",
                    raw_unit="adc",
                    calibrated=True,
                    calibrated_value=moisture,
                    calibrated_unit="%",
                    calibration_id=calibration_id,
                    calibration_version=1,
                )
            )
            hour = stamp.hour + stamp.minute / 60.0
            air_temp = 25.0 + 3.0 * math.sin(2.0 * math.pi * (hour - 6.0) / 24.0)
            for metric, value in (
                ("air_temp_c", air_temp),
                ("humidity_pct", 55.0),
                ("soil_temp_c", 23.0),
            ):
                session.add(
                    Reading(
                        ts=stamp,
                        node_id=node_id,
                        metric=metric,
                        raw=value,
                        value=value,
                        unit="C" if "temp" in metric else "%",
                        quality="valid",
                    )
                )
            rate = 0.30 + 0.8 * (0.5 + 0.5 * math.sin(2.0 * math.pi * (hour - 6.0) / 24.0))
            moisture = max(m_min, moisture - rate * 0.5)
            stamp += timedelta(seconds=1800)
        session.add(
            CommandRecord(
                cmd_id=f"done-{node_id}",
                ts=start - timedelta(hours=1),
                node_id=node_id,
                actuator="pump",
                command="on",
                duration_s=60,
                state="done",
                updated=start - timedelta(minutes=50),
            )
        )


def _service(db: Database, tmp_path, *, clock_ts: float | None = None) -> ForecastService:
    state = WorldState(clock=lambda: T0)
    return ForecastService(
        db,
        state,
        clock=lambda: T0,
        artifact_dir=tmp_path / "models",
        manifest_path=tmp_path / "training_manifest.json",
        hardware="sim",
        retrain_interval_s=1800.0,
    )


def test_service_retrain_forecast_persist_and_restore(db, tmp_path):
    _seed_readings(db, node_id="farm_a", now=T0)
    _seed_readings(db, node_id="farm_b", now=T0, start_moisture=55.0)
    service = _service(db, tmp_path)
    attempt = service.retrain(now=epoch(T0))
    assert attempt["status"] == "success", attempt
    assert service.artifacts_snapshot()["farm_a"]["version"] == "v1"
    first = service.forecast_all(now=epoch(T0))
    assert first["count"] == 4
    by_id = {item["farm_id"]: item for item in first["farms"]}
    farm_a = by_id["farm_a"]
    assert farm_a["status"] in ("valid", "out_of_range")
    assert farm_a["predicted_moisture_30m"] is not None
    assert farm_a["predicted_moisture_60m"] is not None
    assert farm_a["selected_model"]["moisture_30m"] == MODEL_RIDGE
    assert farm_a["ttc_hours"] is not None
    assert farm_a["ttc_model"] == "exponential_decay_fallback"
    assert farm_a["training_provenance"]["badge"] == "trained_on_simulated"
    assert by_id["farm_c"]["status"] == "reserved"
    assert by_id["farm_c"]["predicted_moisture_30m"] is None

    restored = _service(db, tmp_path)
    again = restored.forecast_node("farm_a", now=epoch(T0))
    assert again is not None
    assert again["model_version"] == "v1"
    assert again["predicted_moisture_30m"] == farm_a["predicted_moisture_30m"]

    # No retraining within 30 minutes; overlap and failure preserve the old model.
    skipped = restored.retrain_if_due(now=epoch(T0) + 600)
    assert skipped["status"] == "skipped_not_due"
    restored._training_lock.acquire()
    try:
        overlap = restored.retrain(now=epoch(T0) + 4000)
        assert overlap["status"] == "skipped_in_progress"
    finally:
        restored._training_lock.release()
    with db.session() as session:
        session.query(Reading).delete()
    failed = restored.retrain(now=epoch(T0) + 8000, force=True)
    assert failed["status"] == "failed"
    assert restored.artifacts_snapshot()["farm_a"]["version"] == "v1"
    assert any(item["status"] == "failed" for item in restored.training_attempts())


def test_forecast_does_not_dispatch_commands(db, tmp_path):
    _seed_readings(db, node_id="farm_a", now=T0)
    events = []

    class Events:
        def publish(self, event, data):  # noqa: ANN001
            events.append((event, data))

    state = WorldState(clock=lambda: T0)
    service = ForecastService(
        db,
        state,
        clock=lambda: T0,
        events=Events(),
        artifact_dir=tmp_path / "models",
        manifest_path=tmp_path / "training_manifest.json",
        hardware="sim",
    )
    service.retrain(now=epoch(T0))
    service.forecast_all(now=epoch(T0))
    assert events == []
    with db.session() as session:
        count = session.query(CommandRecord).filter(CommandRecord.cmd_id != "done-farm_a").count()
    assert count == 0


def test_forecast_api_returns_all_configured_farms(settings, tmp_path):
    app = create_app(
        settings=settings,
        database=Database(tmp_path / "api.db"),
        bridge_factory=lambda s, i: FakeBridge(),
        alert_monitor_enabled=False,
    )
    with TestClient(app) as client:
        response = client.get("/api/forecast")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 4
    ids = [item["farm_id"] for item in body["farms"]]
    assert ids == ["farm_a", "farm_b", "farm_c", "farm_d"]
    farm_a = body["farms"][0]
    assert farm_a["status"] == "insufficient_data"
    assert farm_a["predicted_moisture_30m"] is None
    assert farm_a["ttc_status"] == "unavailable"
    assert body["farms"][2]["status"] == "reserved"
    assert body["rain_probability_available"] is False


def _urgency_policy() -> UrgencyPolicy:
    return load_urgency_policy_data(
        {
            "consumers": [
                {
                    "id": "farm_a",
                    "target": 60,
                    "critical": 25,
                    "wilt": 25,
                    "sensitivity": 0.5,
                }
            ],
            "policy": {
                "weights": {"gap": 0.40, "ttc": 0.30, "sens": 0.20, "wait": 0.10},
                "rain_discount": {"probability": 60, "factor": 0.5, "margin": 10},
                "ttc": {"horizon_h": 12},
                "urgency_bands": {"low": 0.4, "moderate": 0.7, "high": 0.9},
            },
        },
        pack="irrigation",
    )


def _base_urgency_kwargs(now: float, forecast: ForecastTtcInput | None = None):
    now_ts = now
    moisture = MoistureObservation(
        value=42.0,
        unit="%",
        quality="valid",
        calibrated=True,
        received_at=now_ts,
        calibration_id="cal",
        calibration_version=1,
    )
    samples = [
        (now_ts - 1800.0, 46.0),
        (now_ts - 900.0, 44.0),
        (now_ts, 42.0),
    ]
    return {
        "node_id": "farm_a",
        "deployment_status": "active",
        "node_online": True,
        "now": now_ts,
        "moisture": moisture,
        "samples": samples,
        "watering": WateringEvent(
            completed_at=now_ts - 3600.0,
            command_id="done-1",
            evidence="command_ack_done",
        ),
        "rain": None,
        "policy": _urgency_policy(),
        "provenance": "sim",
        "forecast": forecast,
    }


def test_urgency_consumes_valid_forecast_ttc_and_preserves_unavailable():
    now = 20_000.0
    available = evaluate_urgency(
        **_base_urgency_kwargs(
            now,
            ForecastTtcInput(
                available=True,
                ttc_hours=3.5,
                model="exponential_decay_fallback",
                status="valid",
                source="forecast_service",
                generated_at=now,
            ),
        )
    )
    trend = available.as_dict()["trend"]
    assert trend["method"] == METHOD_FORECAST_TTC
    assert trend["ttc_hours"] == pytest.approx(3.5)
    assert trend["model"] == "exponential_decay_fallback"
    assert available.status == "scored"
    assert available.score is not None

    unavailable = evaluate_urgency(
        **_base_urgency_kwargs(
            now,
            ForecastTtcInput(
                available=False,
                status="insufficient_data",
                reason="INSUFFICIENT_DRYING_HISTORY",
                valid=False,
            ),
        )
    )
    trend_u = unavailable.as_dict()["trend"]
    assert trend_u["ttc_hours"] is None
    assert trend_u["available"] is False
    assert "TTC_UNAVAILABLE" in unavailable.reasons
    assert unavailable.status != "scored"
    assert unavailable.score is None


def test_urgency_service_uses_forecast_provider_for_supported_ttc(tmp_path):
    from backend.tests.test_urgency_api import calibrated_soil, seed_history

    database = Database(tmp_path / "u.db")
    database.initialize()
    seed_history(database)
    state = WorldState(clock=lambda: T0)
    state.apply_telemetry(calibrated_soil(42.5, T0))

    class Provider:
        def forecast_all(self, now=None):  # noqa: ANN001
            return {
                "farms": [
                    {
                        "farm_id": "farm_a",
                        "status": "valid",
                        "status_reason": "OK",
                        "forecast_timestamp": epoch(T0),
                        "ttc_hours": 2.5,
                        "ttc_status": "available",
                        "ttc_reason": None,
                        "ttc_model": "exponential_decay_fallback",
                    },
                    {
                        "farm_id": "farm_b",
                        "status": "insufficient_data",
                        "status_reason": "INSUFFICIENT_DATA",
                        "forecast_timestamp": epoch(T0),
                        "ttc_hours": None,
                        "ttc_status": "unavailable",
                        "ttc_reason": "INSUFFICIENT_DRYING_HISTORY",
                        "ttc_model": None,
                    },
                ]
            }

    service = UrgencyService(
        database,
        state,
        clock=lambda: T0,
        hardware="sim",
        forecast=Provider(),
    )
    payload = service.evaluate_all(now=epoch(T0))
    nodes = {item["node_id"]: item for item in payload["nodes"]}
    assert nodes["farm_a"]["trend"]["method"] == METHOD_FORECAST_TTC
    assert nodes["farm_a"]["trend"]["ttc_hours"] == pytest.approx(2.5)
    assert nodes["farm_b"]["trend"]["ttc_hours"] is None
    assert nodes["farm_b"]["trend"]["ttc_reason"] == "INSUFFICIENT_DRYING_HISTORY"
    database.dispose()
