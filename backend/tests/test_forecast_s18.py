"""S-18 forecast snapshots, actual matching, evaluation metrics, API and PNG export."""

from __future__ import annotations

import struct
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.app.db import Database
from backend.app.forecast.artifacts import ArtifactStore
from backend.app.forecast.export import export_filename, render_export
from backend.app.forecast.service import ForecastRetrainMonitor, ForecastService
from backend.app.forecast.snapshot_store import (
    MATCH_AWAITING,
    MATCH_MATCHED,
    MATCH_UNMATCHED,
    _eligible_readings,
    _group_metrics,
    build_evaluation_payload,
    build_snapshots_payload,
    capture_snapshots,
    deterministic_snapshot_id,
    match_snapshots,
    offline_validation_for,
)
from backend.app.main import create_app
from backend.app.models import ForecastSnapshot, Reading
from backend.tests.test_api import FakeBridge
from backend.tests.test_forecast_s17 import T0, _seed_readings, _service, epoch


def _add_soil(
    db: Database,
    *,
    ts: datetime,
    value: float,
    node_id: str = "farm_a",
    calibrated: bool = True,
    quality: str = "valid",
    calibrated_value: float | None = None,
):
    with db.session() as session:
        session.add(
            Reading(
                ts=ts,
                node_id=node_id,
                metric="soil_raw",
                raw=2400.0,
                value=value,
                unit="%",
                quality=quality,
                raw_unit="adc",
                calibrated=calibrated,
                calibrated_value=value if calibrated_value is None else calibrated_value,
                calibrated_unit="%" if calibrated else None,
                calibration_id="cal-v1" if calibrated else None,
                calibration_version=1 if calibrated else None,
            )
        )


def _snapshot_rows(db: Database) -> list[ForecastSnapshot]:
    with db.session() as session:
        return list(
            session.query(ForecastSnapshot).order_by(ForecastSnapshot.target_timestamp).all()
        )


def _capture_farm_a(db: Database, tmp_path, *, now: datetime = T0) -> ForecastService:
    _seed_readings(db, node_id="farm_a", now=T0)
    service = _service(db, tmp_path)
    attempt = service.retrain(now=epoch(now))
    assert attempt["status"] == "success", attempt
    result = capture_snapshots(db, service, now=epoch(now), force=True)
    assert result["captured"] >= 2, result
    return service


# =====================================
# SNAPSHOT PERSISTENCE
# =====================================


def test_snapshot_capture_is_deterministic_and_idempotent(db, tmp_path):
    service = _capture_farm_a(db, tmp_path)
    rows = _snapshot_rows(db)
    farm_a = [row for row in rows if row.farm_id == "farm_a"]
    assert len(farm_a) == 2
    assert {row.horizon_s for row in farm_a} == {1800, 3600}
    origin = int(epoch(T0))
    for row in farm_a:
        expected_id = deterministic_snapshot_id(
            "farm_a", origin, row.horizon_s, origin + row.horizon_s
        )
        assert row.id == expected_id
        assert row.id.startswith("fs-")
        assert len(row.id) == 43
        assert row.model_name == "ridge"
        assert row.model_version == "v1"
        assert row.training_provenance == "SIMULATED"
        assert row.source == "simulation"
        assert row.forecast_status in ("valid", "out_of_range")
        assert row.quality_status == "valid"
        assert row.source_reading_timestamp is not None
        assert row.predicted_moisture == row.predicted_moisture  # finite number
        assert row.match_status == MATCH_AWAITING
        assert row.actual_moisture is None

    again = capture_snapshots(db, service, now=epoch(T0), force=True)
    assert again["captured"] == 0
    assert again["duplicates"] >= 2
    assert len(_snapshot_rows(db)) == len(rows)

    # Non-forced capture inside the 30-minute interval is skipped.
    skipped = capture_snapshots(db, service, now=epoch(T0) + 60, force=False)
    assert skipped["status"] == "skipped_not_due"
    assert skipped["captured"] == 0


def test_snapshot_provenance_and_models_survive_restart(tmp_path):
    path = tmp_path / "restart.db"
    database = Database(path)
    database.initialize()
    _capture_farm_a(database, tmp_path)
    before = _snapshot_rows(database)
    assert len(before) == 2
    original_prediction = before[0].predicted_moisture
    database.dispose()

    reopened = Database(path)
    reopened.initialize()
    after = _snapshot_rows(reopened)
    assert len(after) == 2
    assert after[0].id == before[0].id
    assert after[0].predicted_moisture == original_prediction
    assert after[0].model_name == "ridge"
    assert after[0].model_version == "v1"
    assert after[0].training_provenance == "SIMULATED"
    assert after[0].source == "simulation"
    assert after[0].target_timestamp == before[0].target_timestamp
    reopened.dispose()


def test_monitor_tick_captures_snapshots_from_forecast_cycle(db, tmp_path):
    _seed_readings(db, node_id="farm_a", now=T0)
    service = _service(db, tmp_path)
    monitor = ForecastRetrainMonitor(service, interval_s=1800.0, poll_s=0.05)
    result = monitor.tick()
    assert result is not None
    assert result["status"] == "success"
    rows = [row for row in _snapshot_rows(db) if row.farm_id == "farm_a"]
    assert len(rows) == 2
    assert rows[0].model_name == "ridge"
    # A second tick does not duplicate the same cycle.
    monitor.tick()
    assert len([row for row in _snapshot_rows(db) if row.farm_id == "farm_a"]) == 2


def test_dashboard_forecast_reads_do_not_create_snapshots(settings, tmp_path):
    db_path = tmp_path / "api-reads.db"
    database = Database(db_path)
    database.initialize()
    _seed_readings(database, node_id="farm_a", now=T0)
    app = create_app(
        settings=settings,
        database=database,
        bridge_factory=lambda s, i: FakeBridge(),
        alert_monitor_enabled=False,
    )
    with TestClient(app) as client:
        assert client.get("/api/forecast").status_code == 200
        assert _snapshot_rows(database) == []
        result = client.app.state.forecast.capture_snapshots(now=epoch(T0), force=True)
        assert result["captured"] == 2
        for _ in range(3):
            assert client.get("/api/forecast").status_code == 200
        snapshots = _snapshot_rows(database)
        assert len(snapshots) == 2


# =====================================
# ACTUAL MATCHING
# =====================================


def test_matching_uses_target_time_and_attaches_actual_without_rewriting_prediction(db, tmp_path):
    _capture_farm_a(db, tmp_path)
    rows = _snapshot_rows(db)
    prediction_30 = rows[0].predicted_moisture
    target_30 = rows[0].target_timestamp
    _add_soil(db, ts=target_30 + timedelta(seconds=30), value=31.25)

    result = match_snapshots(db, now=epoch(T0) + 1900, tolerance_s=300)
    assert result["matched"] == 1
    assert result["awaiting_actual"] == 1
    rows = _snapshot_rows(db)
    row30 = next(row for row in rows if row.horizon_s == 1800)
    row60 = next(row for row in rows if row.horizon_s == 3600)
    assert row30.match_status == MATCH_MATCHED
    assert row30.actual_moisture == pytest.approx(31.25)
    assert row30.actual_timestamp == target_30 + timedelta(seconds=30)
    assert row30.match_distance_s == pytest.approx(30.0)
    assert row30.predicted_moisture == prediction_30
    assert row60.match_status == MATCH_AWAITING
    assert row60.actual_moisture is None


def test_matching_excludes_invalid_uncalibrated_out_of_range_and_far_readings(db, tmp_path):
    _capture_farm_a(db, tmp_path)
    row30 = next(row for row in _snapshot_rows(db) if row.horizon_s == 1800)
    target = row30.target_timestamp
    _add_soil(db, ts=target, value=30.0, calibrated=False)
    _add_soil(db, ts=target + timedelta(seconds=5), value=30.0, quality="invalid")
    _add_soil(
        db,
        ts=target + timedelta(seconds=10),
        value=150.0,
        calibrated_value=150.0,
    )
    _add_soil(db, ts=target + timedelta(seconds=301), value=30.0)

    first = match_snapshots(db, now=epoch(T0) + 2400, tolerance_s=300)
    assert first["matched"] == 0
    row30 = next(row for row in _snapshot_rows(db) if row.horizon_s == 1800)
    assert row30.match_status == MATCH_UNMATCHED
    assert row30.actual_moisture is None

    # A valid calibrated reading inside tolerance is accepted; invalid rows stay ignored.
    _add_soil(db, ts=target + timedelta(seconds=50), value=31.5)
    second = match_snapshots(db, now=epoch(T0) + 2400, tolerance_s=300)
    assert second["matched"] == 1
    row30 = next(row for row in _snapshot_rows(db) if row.horizon_s == 1800)
    assert row30.match_status == MATCH_MATCHED
    assert row30.actual_moisture == pytest.approx(31.5)
    assert row30.match_distance_s == pytest.approx(50.0)


def test_matching_tolerance_is_configurable_and_enforced(db, tmp_path):
    _capture_farm_a(db, tmp_path)
    row30 = next(row for row in _snapshot_rows(db) if row.horizon_s == 1800)
    _add_soil(db, ts=row30.target_timestamp + timedelta(seconds=320), value=30.4)

    tight = match_snapshots(db, now=epoch(T0) + 2400, tolerance_s=300)
    assert tight["matched"] == 0
    row30 = next(row for row in _snapshot_rows(db) if row.horizon_s == 1800)
    assert row30.match_status == MATCH_UNMATCHED

    wider = match_snapshots(db, now=epoch(T0) + 2400, tolerance_s=330)
    assert wider["matched"] == 1
    row30 = next(row for row in _snapshot_rows(db) if row.horizon_s == 1800)
    assert row30.match_status == MATCH_MATCHED
    assert row30.match_distance_s == pytest.approx(320.0)


def test_awaiting_and_unmatched_are_preserved_and_no_future_data_leaks(db, tmp_path):
    _capture_farm_a(db, tmp_path)
    rows = _snapshot_rows(db)
    row30 = next(row for row in rows if row.horizon_s == 1800)
    # A reading exists in the database before its target time is reached.
    _add_soil(db, ts=row30.target_timestamp, value=30.0)
    early = match_snapshots(db, now=epoch(T0) + 600, tolerance_s=300)
    assert early["matched"] == 0
    row30 = next(row for row in _snapshot_rows(db) if row.horizon_s == 1800)
    assert row30.match_status == MATCH_AWAITING
    assert row30.actual_moisture is None

    # A reading timestamped after `now` is never matched even inside tolerance.
    with db.session() as session:
        session.query(Reading).filter(Reading.ts == row30.target_timestamp).delete()
    future_ts = row30.target_timestamp + timedelta(seconds=250)
    _add_soil(db, ts=future_ts, value=30.0)
    not_yet = match_snapshots(db, now=epoch(T0) + 1900, tolerance_s=300)
    assert not_yet["matched"] == 0
    row30 = next(row for row in _snapshot_rows(db) if row.horizon_s == 1800)
    assert row30.match_status == MATCH_AWAITING
    assert row30.actual_moisture is None

    # Past target + tolerance with no eligible reading is UNMATCHED.
    with db.session() as session:
        session.query(Reading).filter(Reading.ts == future_ts).delete()
    past = match_snapshots(db, now=epoch(T0) + 2200, tolerance_s=300)
    assert past["matched"] == 0
    row30 = next(row for row in _snapshot_rows(db) if row.horizon_s == 1800)
    assert row30.match_status == MATCH_UNMATCHED
    assert row30.actual_moisture is None


def test_one_actual_reading_is_not_reused_across_snapshots(db, tmp_path):
    service = _capture_farm_a(db, tmp_path)
    # Advance the cycle by 60 seconds with fresh input so a new origin is captured.
    _add_soil(db, ts=T0 + timedelta(seconds=60), value=30.9)
    second = capture_snapshots(db, service, now=epoch(T0) + 60, force=True)
    assert second["captured"] >= 2
    rows = [row for row in _snapshot_rows(db) if row.farm_id == "farm_a"]
    targets = sorted(row.target_timestamp for row in rows if row.horizon_s == 1800)
    assert len(targets) == 2
    midpoint = targets[0] + (targets[1] - targets[0]) / 2
    _add_soil(db, ts=midpoint, value=30.7)

    result = match_snapshots(db, now=epoch(T0) + 2300, tolerance_s=300)
    assert result["matched"] == 1
    rows = [row for row in _snapshot_rows(db) if row.farm_id == "farm_a" and row.horizon_s == 1800]
    matched = [row for row in rows if row.match_status == MATCH_MATCHED]
    unmatched = [row for row in rows if row.match_status == MATCH_UNMATCHED]
    assert len(matched) == 1
    assert len(unmatched) == 1
    assert matched[0].actual_timestamp == midpoint
    assert unmatched[0].actual_moisture is None


# =====================================
# METRICS
# =====================================


def test_evaluation_metrics_mae_r2_samples_and_horizon_separation(db, tmp_path):
    service = _capture_farm_a(db, tmp_path)
    # Capture two more 30-minute cycles so both horizons have three observations.
    for offset_s in (60, 120):
        _add_soil(db, ts=T0 + timedelta(seconds=offset_s), value=30.5 - offset_s * 0.001)
        result = capture_snapshots(db, service, now=epoch(T0) + offset_s, force=True)
        assert result["captured"] >= 2
    rows = [row for row in _snapshot_rows(db) if row.farm_id == "farm_a"]
    rows_30 = sorted(
        (row for row in rows if row.horizon_s == 1800), key=lambda row: row.target_timestamp
    )
    rows_60 = sorted(
        (row for row in rows if row.horizon_s == 3600), key=lambda row: row.target_timestamp
    )
    assert len(rows_30) == 3
    assert len(rows_60) == 3
    actual_30 = [31.0, 38.0, 36.0]
    actual_60 = [40.0, 35.0, 42.0]
    for row, value in zip(rows_30, actual_30, strict=True):
        _add_soil(db, ts=row.target_timestamp, value=value)
    for row, value in zip(rows_60, actual_60, strict=True):
        _add_soil(db, ts=row.target_timestamp, value=value)
    now = epoch(T0) + 3800
    match_snapshots(db, now=now, tolerance_s=300)

    payload_30 = build_evaluation_payload(
        db, farm_id="farm_a", horizon_s=1800, now=now, match=False
    )
    groups_30 = payload_30["groups"]
    assert len(groups_30) == 1
    assert groups_30[0]["horizon_minutes"] == 30
    assert groups_30[0]["sample_count"] == 3
    predicted_30 = [row.predicted_moisture for row in rows_30]
    expected_mae = (
        sum(
            abs(actual - predicted)
            for actual, predicted in zip(actual_30, predicted_30, strict=True)
        )
        / 3
    )
    assert groups_30[0]["mae"] == pytest.approx(expected_mae, abs=1e-4)
    mean_actual = sum(actual_30) / 3
    ss_tot = sum((actual - mean_actual) ** 2 for actual in actual_30)
    ss_res = sum(
        (actual - predicted) ** 2 for actual, predicted in zip(actual_30, predicted_30, strict=True)
    )
    assert groups_30[0]["r2"] == pytest.approx(1.0 - ss_res / ss_tot, abs=1e-4)

    payload_60 = build_evaluation_payload(
        db, farm_id="farm_a", horizon_s=3600, now=now, match=False
    )
    assert len(payload_60["groups"]) == 1
    assert payload_60["groups"][0]["horizon_minutes"] == 60
    assert payload_60["groups"][0]["sample_count"] == 3
    assert payload_60["groups"][0]["r2"] is not None
    assert payload_60["groups"][0]["mae"] is not None
    # The 30-minute and 60-minute results are separate groups.
    assert groups_30[0]["horizon_s"] != payload_60["groups"][0]["horizon_s"]
    assert payload_30["counts"]["matched"] == 3


def test_empty_evaluation_period_does_not_fabricate_zero_metrics(db, tmp_path):
    _capture_farm_a(db, tmp_path)
    payload = build_evaluation_payload(
        db,
        farm_id="farm_a",
        horizon_s=1800,
        now=epoch(T0) + 4000,
        match=True,
    )
    assert payload["status"] == "unavailable"
    assert payload["reason"] == "NO_MATCHED_OBSERVATIONS"
    assert payload["groups"] == []
    assert payload["matches"] == []
    assert payload["counts"]["unmatched"] >= 1
    assert not any(group.get("mae") == 0 for group in payload["groups"])


def test_r2_is_undefined_for_constant_actual_values(db, tmp_path):
    origin = datetime.fromtimestamp(epoch(T0), UTC).replace(tzinfo=None)
    rows = [
        ForecastSnapshot(
            id=f"fs-const-{index}",
            farm_id="farm_a",
            forecast_created_at=origin,
            target_timestamp=origin + timedelta(minutes=30 * (index + 1)),
            horizon_s=1800,
            predicted_moisture=predicted,
            model_name="ridge",
            model_version="v1",
            training_provenance="SYNTHETIC",
            source_reading_timestamp=origin,
            forecast_status="valid",
            quality_status="valid",
            source="simulation",
            match_status=MATCH_MATCHED,
            match_reason="WITHIN_TOLERANCE",
            actual_moisture=33.0,
            actual_timestamp=origin + timedelta(minutes=30 * (index + 1)),
        )
        for index, predicted in enumerate((32.0, 34.0))
    ]
    groups = _group_metrics(rows)
    assert len(groups) == 1
    assert groups[0]["sample_count"] == 2
    assert groups[0]["mae"] == pytest.approx(1.0)
    assert groups[0]["r2"] is None


def test_source_and_provenance_groups_are_never_combined(db):
    origin = datetime.fromtimestamp(epoch(T0), UTC).replace(tzinfo=None)
    target_a = origin + timedelta(minutes=30)
    target_b = origin + timedelta(minutes=60)
    with db.session() as session:
        session.add_all(
            [
                ForecastSnapshot(
                    id="fs-sim",
                    farm_id="farm_a",
                    forecast_created_at=origin,
                    target_timestamp=target_a,
                    horizon_s=1800,
                    predicted_moisture=30.0,
                    model_name="ridge",
                    model_version="v1",
                    training_provenance="SYNTHETIC",
                    source_reading_timestamp=origin,
                    forecast_status="valid",
                    quality_status="valid",
                    source="simulation",
                    match_status=MATCH_AWAITING,
                    match_reason="TARGET_NOT_REACHED",
                ),
                ForecastSnapshot(
                    id="fs-hw",
                    farm_id="farm_b",
                    forecast_created_at=origin,
                    target_timestamp=target_b,
                    horizon_s=1800,
                    predicted_moisture=45.0,
                    model_name="ridge",
                    model_version="v1",
                    training_provenance="REAL",
                    source_reading_timestamp=origin,
                    forecast_status="valid",
                    quality_status="valid",
                    source="hardware",
                    match_status=MATCH_AWAITING,
                    match_reason="TARGET_NOT_REACHED",
                ),
            ]
        )
    _add_soil(db, ts=target_a, value=30.5, node_id="farm_a")
    _add_soil(db, ts=target_b, value=44.0, node_id="farm_b")
    matched = match_snapshots(db, now=epoch(T0) + 3700, tolerance_s=300)
    assert matched["matched"] == 2
    payload = build_evaluation_payload(
        db, farm_id=None, horizon_s=1800, now=epoch(T0) + 3700, match=False
    )
    assert len(payload["groups"]) == 2
    by_source = {
        (group["source"], group["training_provenance"]): group for group in payload["groups"]
    }
    assert set(by_source) == {("simulation", "SYNTHETIC"), ("hardware", "REAL")}
    for group in payload["groups"]:
        assert group["sample_count"] == 1
        assert group["r2"] is None
    assert payload["groups"][0]["sample_count"] + payload["groups"][1]["sample_count"] == 2


def test_offline_validation_is_separate_from_operational_metrics(db, tmp_path):
    service = _capture_farm_a(db, tmp_path)
    offline = offline_validation_for(service, farm_id="farm_a", horizon_s=1800)
    assert len(offline) == 1
    assert offline[0]["farm_id"] == "farm_a"
    assert offline[0]["horizon_s"] == 1800
    assert offline[0]["sample_count"] > 0
    assert offline[0]["mae"] is not None
    assert offline[0]["evaluation_source"] in (
        "offline_synthetic_validation",
        "offline_validation",
    )
    payload = build_evaluation_payload(
        db, farm_id="farm_a", horizon_s=1800, now=epoch(T0) + 4000, match=True
    )
    assert payload["offline_validation"] == []
    assert payload["groups"] == []
    # Offline numbers are returned only through the separate offline_validation field.
    assert all("sample_count" not in group for group in payload["groups"])


# =====================================
# API AND PNG EXPORT
# =====================================


def _build_api(tmp_path, *, seed: bool = True):
    tmp_path.mkdir(parents=True, exist_ok=True)
    database = Database(tmp_path / "api.db")
    database.initialize()
    if seed:
        _seed_readings(database, node_id="farm_a", now=T0)
    from backend.app.config import Settings

    settings = Settings(
        app_env="test",
        mqtt_host="127.0.0.1",
        mqtt_port=1883,
        mqtt_user="core",
        mqtt_password="test-password",
        mqtt_keepalive=30,
        mqtt_heartbeat_interval_s=5,
        mqtt_protocol="3.1.1",
        db_path=tmp_path / "api.db",
        log_level="INFO",
    )
    app = create_app(
        settings=settings,
        database=database,
        bridge_factory=lambda s, i: FakeBridge(),
        alert_monitor_enabled=False,
    )
    return database, app


def _prepare_forecast(client, tmp_path) -> None:
    service = client.app.state.forecast
    service.artifact_dir = tmp_path / "api_models"
    service.store = ArtifactStore(service.artifact_dir)
    service.manifest_path = tmp_path / "api_manifest.json"
    service.hardware = "sim"
    attempt = service.retrain(now=epoch(T0))
    assert attempt["status"] == "success", attempt


def test_api_snapshots_evaluation_validation_and_separation(tmp_path):
    database, app = _build_api(tmp_path)
    with TestClient(app) as client:
        _prepare_forecast(client, tmp_path)
        result = client.app.state.forecast.capture_snapshots(now=epoch(T0), force=True)
        assert result["captured"] == 2

        response = client.get("/api/forecast/snapshots?farm_id=farm_a")
        assert response.status_code == 200
        body = response.json()
        assert body["count"] == 2
        assert body["counts"]["total"] == 2
        assert body["counts"]["awaiting_actual"] == 2
        assert [item["horizon_minutes"] for item in body["snapshots"]] == [30.0, 60.0]
        assert all(item["farm_id"] == "farm_a" for item in body["snapshots"])

        assert client.get("/api/forecast/snapshots?farm_id=nope").status_code in (404, 422)
        assert (
            client.get("/api/forecast/snapshots?farm_id=farm_a&horizon_minutes=45").status_code
            == 422
        )
        assert (
            client.get("/api/forecast/snapshots?farm_id=farm_a&start=100&end=50").status_code == 422
        )

        # No actual observations yet: an honest unavailable evaluation.
        empty = client.get(
            "/api/forecast/evaluation?farm_id=farm_a&horizon_minutes=30"
            f"&as_of={int(epoch(T0) + 4000)}"
        )
        assert empty.status_code == 200
        empty_body = empty.json()
        assert empty_body["status"] == "unavailable"
        assert empty_body["reason"] == "NO_MATCHED_OBSERVATIONS"
        assert empty_body["groups"] == []
        assert empty_body["matches"] == []

        row30_target = datetime.fromtimestamp(int(epoch(T0)) + 1800, UTC).replace(tzinfo=None)
        _add_soil(database, ts=row30_target + timedelta(seconds=30), value=30.8)
        evaluated = client.get(
            "/api/forecast/evaluation?farm_id=farm_a&horizon_minutes=30"
            f"&as_of={int(epoch(T0) + 4000)}"
        )
        assert evaluated.status_code == 200
        evaluation = evaluated.json()
        assert evaluation["status"] == "available"
        assert evaluation["counts"]["matched"] == 1
        assert len(evaluation["groups"]) == 1
        group = evaluation["groups"][0]
        assert group["horizon_minutes"] == 30
        assert group["sample_count"] == 1
        assert group["mae"] is not None and group["mae"] >= 0
        assert group["r2"] is None
        assert group["model_name"] in ("ridge", "exponential_decay")
        assert group["training_provenance"] == "SIMULATED"
        assert len(evaluation["offline_validation"]) == 1
        assert evaluation["offline_validation"][0]["horizon_s"] == 1800
        assert evaluation["offline_validation"][0]["model_name"] == "ridge"

        sixty = client.get(
            "/api/forecast/evaluation?farm_id=farm_a&horizon_minutes=60"
            f"&as_of={int(epoch(T0) + 4000)}"
        )
        assert sixty.status_code == 200
        sixty_body = sixty.json()
        assert sixty_body["status"] == "unavailable"
        assert sixty_body["groups"] == []
        assert all(item["horizon_s"] == 3600 for item in sixty_body["offline_validation"])
        assert (
            client.get("/api/forecast/evaluation?farm_id=farm_a&horizon_minutes=45").status_code
            == 422
        )
        assert client.get("/api/forecast/evaluation?tolerance_s=99999").status_code == 422


def test_png_exports_are_valid_poster_resolution_and_refuse_empty(tmp_path):
    database, app = _build_api(tmp_path, seed=True)
    with TestClient(app) as client:
        _prepare_forecast(client, tmp_path)
        client.app.state.forecast.capture_snapshots(now=epoch(T0), force=True)
        overlay = client.get(
            f"/api/forecast/export?kind=overlay&farm_id=farm_a&as_of={int(epoch(T0))}"
        )
        assert overlay.status_code == 200, overlay.text
        assert overlay.headers["content-type"] == "image/png"
        assert "attachment" in overlay.headers["content-disposition"]
        overlay_png = overlay.content
        assert overlay_png[:8] == b"\x89PNG\r\n\x1a\n"
        assert struct.unpack(">II", overlay_png[16:24]) == (2100, 1200)

        row30_target = datetime.fromtimestamp(int(epoch(T0)) + 1800, UTC).replace(tzinfo=None)
        _add_soil(database, ts=row30_target, value=31.0)
        evaluation = client.get(
            "/api/forecast/evaluation?farm_id=farm_a&horizon_minutes=30"
            f"&as_of={int(epoch(T0) + 4000)}"
        )
        assert evaluation.json()["status"] == "available"
        for kind, expected_size in (
            ("accuracy", (1800, 1350)),
            ("summary", (1800, 1200)),
        ):
            response = client.get(
                f"/api/forecast/export?kind={kind}&farm_id=farm_a"
                f"&horizon_minutes=30&as_of={int(epoch(T0) + 4000)}"
            )
            assert response.status_code == 200, response.text
            png = response.content
            assert png[:8] == b"\x89PNG\r\n\x1a\n"
            assert struct.unpack(">II", png[16:24]) == expected_size
            assert export_filename(kind, "farm_a", 30).startswith("s18_")
            assert "farm_a" in response.headers["content-disposition"]

        # Invalid or empty exports are refused with explicit API errors.
        bad_farm = client.get("/api/forecast/export?kind=overlay&farm_id=missing")
        assert bad_farm.status_code == 404
        bad_horizon = client.get(
            "/api/forecast/export?kind=accuracy&farm_id=farm_a&horizon_minutes=45"
        )
        assert bad_horizon.status_code == 422
        missing_horizon = client.get("/api/forecast/export?kind=summary&farm_id=farm_a")
        assert missing_horizon.status_code == 422
        assert bad_farm.json()["code"] in ("UNKNOWN_FARM", "INVALID_QUERY")
        assert "Traceback" not in bad_farm.text

        empty_db, empty_app = _build_api(tmp_path / "empty", seed=False)
        with TestClient(empty_app) as empty_client:
            refused = empty_client.get(
                f"/api/forecast/export?kind=summary&farm_id=farm_a"
                f"&horizon_minutes=30&as_of={int(epoch(T0) + 4000)}"
            )
            assert refused.status_code == 409
            assert refused.json()["code"] == "NO_MATCHED_OBSERVATIONS"
            refused_overlay = empty_client.get("/api/forecast/export?kind=overlay&farm_id=farm_a")
            assert refused_overlay.status_code == 409


def test_export_functions_refuse_unavailable_overlay(db, tmp_path):
    _seed_readings(db, node_id="farm_a", now=T0)
    from backend.app.config import Settings

    del Settings
    service = _service(db, tmp_path)
    # No trained model, but the baseline exponential forecast is still evaluated.
    from backend.app.forecast.export import ExportError, build_overlay_data

    data = build_overlay_data(db, service, "farm_a", now=epoch(T0) + 600)
    assert data["status"] == "unavailable"
    with pytest.raises(ExportError):
        render_export(
            "overlay",
            database=db,
            forecast_service=service,
            farm_id="farm_a",
            now=epoch(T0) + 600,
        )


def test_snapshot_store_rejects_negative_tolerance(db):
    with pytest.raises(ValueError):
        match_snapshots(db, tolerance_s=-1)
    with pytest.raises(ValueError):
        build_snapshots_payload(db, limit=0)


def test_eligible_readings_filters_future_timestamps(db):
    current = datetime.fromtimestamp(epoch(T0), UTC).replace(tzinfo=None)
    target = current + timedelta(minutes=30)
    _add_soil(db, ts=target, value=30.0)
    _add_soil(db, ts=target + timedelta(seconds=60), value=31.0)
    with db.session() as session:
        eligible = _eligible_readings(
            session,
            farm_id="farm_a",
            target=float(epoch(target)),
            tolerance_s=300,
            used_timestamps=set(),
            current=float(epoch(target) + 30),
        )
        assert len(eligible) == 1
        assert abs(float(eligible[0].calibrated_value) - 30.0) < 1e-9
