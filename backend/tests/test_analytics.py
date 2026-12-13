"""Historical analytics, chart events, node health and their REST endpoints."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.alert_rules import ALERT_LOW_RESERVOIR, SEVERITY_CRITICAL
from backend.app.alert_service import AlertCandidate, AlertService
from backend.app.analytics import (
    AnalyticsError,
    build_events,
    build_series,
)
from backend.app.calibration_service import CalibrationService
from backend.app.config import RESERVOIR_NODE_ID
from backend.app.ingest import (
    IngestService,
    MetricValue,
    StatusUpdate,
    TelemetryUpdate,
)
from backend.app.main import create_app
from backend.app.models import CommandRecord, Reading
from backend.app.node_health import build_node_health
from backend.app.state import WorldState
from backend.tests.conftest import (
    T0,
    ManualClock,
    encode,
    farm_telemetry,
    status_payload,
    topic,
)

SOIL = {"dry_reference_raw": 3200, "wet_reference_raw": 1300}
LEVEL = {"empty_distance_cm": 38.0, "full_distance_cm": 22.0}


def epoch(value: datetime) -> int:
    return int(value.replace(tzinfo=UTC).timestamp())


def send(ingest: IngestService, node_id: str, kind: str, payload):
    return ingest.handle_message(topic(node_id, kind), encode(payload))


class FakeBridge:
    def start(self):
        self.connected = True

    def stop(self):
        self.connected = False


def make_client(settings, db) -> TestClient:
    app = create_app(
        settings=settings,
        database=db,
        bridge_factory=lambda s, i: FakeBridge(),
        alert_monitor_enabled=False,
    )
    return TestClient(app)


@pytest.fixture
def seeded(db):
    clock = ManualClock(T0)
    state = WorldState(clock=clock)
    state.hydrate(db)
    ingest = IngestService(db, clock=clock, state=state)
    for step in range(4):
        send(
            ingest,
            "farm_a",
            "telemetry",
            farm_telemetry(
                seq=step,
                uptime_s=step * 10,
                soil_raw=2000 + step * 100,
                soil_temp_c=24.0 + step,
            ),
        )
        clock.advance(10)
    return db, clock, state, ingest


def health_views(state: WorldState, now: datetime = T0) -> dict:
    return {
        item.node_id: item
        for item in build_node_health(state.snapshot(), now_epoch=epoch(now))
    }


def rows_for(db, node_id: str, metric: str) -> list[Reading]:
    with db.session() as session:
        return list(
            session.scalars(
                select(Reading)
                .where(Reading.node_id == node_id, Reading.metric == metric)
                .order_by(Reading.id)
            )
        )


# =====================================
# SERIES RETRIEVAL AND RANGES
# =====================================


@pytest.mark.parametrize("range_s", [15 * 60, 60 * 60, 6 * 3600, 24 * 3600])
def test_all_supported_ranges_return_the_stored_points(seeded, range_s):
    db, clock, _state, _ingest = seeded
    end = epoch(clock.now) + 60
    payload = build_series(
        db,
        node_id="farm_a",
        metric="soil_temp_c",
        start=end - range_s,
        end=end,
    )
    assert payload["node_id"] == "farm_a"
    assert payload["metric"] == "soil_temp_c"
    assert payload["sample_count"] == 4
    assert payload["series"][0]["unit"] == "C"
    assert [point["value"] for point in payload["series"][0]["points"]] == [
        24.0,
        25.0,
        26.0,
        27.0,
    ]


def test_filtering_by_node_and_metric_is_exact(seeded):
    db, clock, _state, ingest = seeded
    send(ingest, "farm_b", "telemetry", farm_telemetry(node_id="farm_b", seq=0))
    end = epoch(clock.now) + 60
    start = end - 3600

    farm_a = build_series(db, node_id="farm_a", metric="soil_raw", start=start, end=end)
    farm_b = build_series(db, node_id="farm_b", metric="soil_raw", start=start, end=end)
    temp = build_series(db, node_id="farm_a", metric="air_temp_c", start=start, end=end)

    assert farm_a["sample_count"] == 4
    assert farm_b["sample_count"] == 1
    assert temp["sample_count"] == 4
    assert farm_a["series"][0]["points"][0]["value"] != temp["series"][0]["points"][0]["value"]


def test_invalid_ranges_are_rejected(seeded):
    db, clock, _state, _ingest = seeded
    now = epoch(clock.now)
    with pytest.raises(AnalyticsError) as info:
        build_series(db, node_id="farm_a", metric="soil_raw", start=now, end=now)
    assert info.value.code == "invalid_range"

    with pytest.raises(AnalyticsError):
        build_series(
            db, node_id="farm_a", metric="soil_raw", start=now - 8 * 86400, end=now
        )
    with pytest.raises(AnalyticsError) as info:
        build_series(
            db, node_id="farm_a", metric="soil_raw", start=now - 60, end=now, limit=0
        )
    assert info.value.code == "invalid_limit"


# =====================================
# GAPS AND INVALID VALUES
# =====================================


def test_missing_interval_stays_a_gap_not_a_line(db):
    clock = ManualClock(T0)
    state = WorldState(clock=clock)
    ingest = IngestService(db, clock=clock, state=state)
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=0))
    clock.advance(10)
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=1))
    clock.advance(600)
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=2))

    payload = build_series(
        db,
        node_id="farm_a",
        metric="soil_raw",
        start=epoch(T0) - 1,
        end=epoch(clock.now) + 1,
    )
    group = payload["series"][0]
    assert group["point_count"] == 3
    assert len(group["gaps"]) == 1
    gap = group["gaps"][0]
    assert gap["end"] - gap["start"] > 60


def test_invalid_readings_are_excluded_and_counted(db):
    clock = ManualClock(T0)
    state = WorldState(clock=clock)
    ingest = IngestService(db, clock=clock, state=state)
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=0, soil_temp_c=None))
    clock.advance(10)
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=1, soil_temp_c=None))
    clock.advance(10)
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=2))

    payload = build_series(
        db,
        node_id="farm_a",
        metric="soil_temp_c",
        start=epoch(T0) - 1,
        end=epoch(clock.now) + 1,
    )
    assert payload["invalid_count"] == 2
    assert payload["sample_count"] == 1
    assert [point["value"] for point in payload["series"][0]["points"]] == [24.1]


def test_raw_and_calibrated_series_are_separate(db):
    clock = ManualClock(T0)
    state = WorldState(clock=clock)
    calibrations = CalibrationService(db, clock=clock)
    ingest = IngestService(db, clock=clock, state=state, calibrations=calibrations)

    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=0, soil_raw=2310))
    clock.advance(10)
    calibrations.create_revision(
        node_id="farm_a", sensor="soil_moisture", parameters=SOIL, activate=True
    )
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=1, soil_raw=2310))

    payload = build_series(
        db,
        node_id="farm_a",
        metric="soil_raw",
        start=epoch(T0) - 1,
        end=epoch(clock.now) + 1,
    )
    groups = {group["unit"]: group for group in payload["series"]}
    assert set(groups) == {"adc", "%"}
    assert groups["adc"]["calibrated"] is False
    assert groups["adc"]["points"][0]["value"] == 2310
    assert groups["%"]["calibrated"] is True
    assert groups["%"]["points"][0]["value"] == 46.84
    assert groups["%"]["calibration_version"] == 1


def test_historical_rows_are_not_modified(seeded):
    db, clock, _state, _ingest = seeded
    before = [
        (row.id, row.value, row.quality, row.calibration_id)
        for row in rows_for(db, "farm_a", "soil_raw")
    ]
    build_series(
        db,
        node_id="farm_a",
        metric="soil_raw",
        start=epoch(T0) - 1,
        end=epoch(clock.now) + 60,
        bucket_seconds=300,
    )
    after = [
        (row.id, row.value, row.quality, row.calibration_id)
        for row in rows_for(db, "farm_a", "soil_raw")
    ]
    assert before == after


# =====================================
# AGGREGATION
# =====================================


def test_bucket_aggregation_returns_min_max_average_and_count(seeded):
    db, clock, _state, _ingest = seeded
    payload = build_series(
        db,
        node_id="farm_a",
        metric="soil_temp_c",
        start=epoch(T0) - 1,
        end=epoch(clock.now) + 60,
        bucket_seconds=30,
    )
    points = payload["series"][0]["points"]
    assert payload["bucket_seconds"] == 30
    assert all(point["kind"] == "bucket" for point in points)
    assert sum(point["samples"] for point in points) == 4
    assert all(point["min"] <= point["avg"] <= point["max"] for point in points)


def test_raw_points_have_sample_metadata(seeded):
    db, clock, _state, _ingest = seeded
    payload = build_series(
        db,
        node_id="farm_a",
        metric="soil_temp_c",
        start=epoch(T0) - 1,
        end=epoch(clock.now) + 60,
    )
    assert payload["bucket_seconds"] == 0
    assert all(point["kind"] == "sample" for point in payload["series"][0]["points"])
    assert all(point["samples"] == 1 for point in payload["series"][0]["points"])


def test_large_series_is_bucketed_automatically(seeded):
    db, clock, _state, _ingest = seeded
    payload = build_series(
        db,
        node_id="farm_a",
        metric="soil_temp_c",
        start=epoch(T0) - 1,
        end=epoch(clock.now) + 60,
        limit=2,
    )
    assert payload["bucket_seconds"] > 0
    assert payload["point_count"] <= 2


def test_provenance_label_is_passed_through(seeded):
    db, clock, _state, _ingest = seeded
    payload = build_series(
        db,
        node_id="farm_a",
        metric="soil_temp_c",
        start=epoch(T0) - 1,
        end=epoch(clock.now) + 60,
        provenance="sim",
    )
    assert payload["provenance"] == "sim"


# =====================================
# EVENTS
# =====================================


def test_events_include_only_persisted_records(seeded):
    db, clock, _state, ingest = seeded
    send(ingest, "farm_a", "status", status_payload("offline"))
    send(ingest, "farm_a", "status", status_payload("online"))
    with db.session() as session:
        session.add(
            CommandRecord(
                cmd_id="c-1",
                ts=T0 + timedelta(seconds=5),
                node_id="farm_a",
                actuator="pump",
                command="on",
                duration_s=30,
                source="manual",
                state="done",
            )
        )

    events = build_events(
        db, start=epoch(T0) - 1, end=epoch(clock.now) + 60, node_id="farm_a"
    )
    kinds = [event["kind"] for event in events]
    # First telemetry set the node online, then the offline and online statuses.
    assert kinds.count("node_status") == 3
    assert "command" in kinds
    command = next(event for event in events if event["kind"] == "command")
    assert command["details"]["cmd_id"] == "c-1"
    assert command["title"] == "pump on on farm_a"


def test_events_include_alert_creation_and_resolution(seeded):
    db, clock, _state, _ingest = seeded
    service = AlertService(db, clock=clock)
    service.evaluate(
        [
            AlertCandidate(
                type=ALERT_LOW_RESERVOIR,
                severity=SEVERITY_CRITICAL,
                dedupe_key="low_reservoir:reservoir",
                title="Reservoir low",
                description="Test",
                suggested_action="Check the tank.",
                source="rule.low_reservoir.v1",
                node_id="reservoir",
            )
        ]
    )
    clock.advance(10)
    service.evaluate([])

    events = build_events(
        db, start=epoch(T0) - 1, end=epoch(clock.now) + 60, node_id="reservoir"
    )
    kinds = {event["kind"] for event in events}
    assert {"alert", "alert_resolved"} <= kinds


# =====================================
# NODE HEALTH
# =====================================


def _apply(state: WorldState, node_id: str, *, age_s: int, metrics) -> None:
    state.apply_telemetry(
        TelemetryUpdate(
            node_id=node_id,
            received_at=state.clock() - timedelta(seconds=age_s),
            seq=1,
            uptime_s=1,
            fw="1.0.0",
            rssi=-60,
            metrics=tuple(metrics),
        )
    )


def test_node_health_distinguishes_offline_stale_reserved_and_faults(db):
    clock = ManualClock(T0)
    state = WorldState(clock=clock)
    healthy = [
        MetricValue("soil_raw", 2000, "adc", "uncalibrated"),
        MetricValue("soil_temp_c", 24.0, "C", "valid"),
    ]
    _apply(state, "farm_a", age_s=5, metrics=healthy)
    _apply(state, "farm_b", age_s=120, metrics=healthy)
    state.apply_status(StatusUpdate("farm_b", T0 - timedelta(seconds=120), "online"))
    faulty = [
        MetricValue("dist_cm", None, "cm", "missing"),
        MetricValue("lux", 120.0, "lux", "valid"),
    ]
    _apply(state, RESERVOIR_NODE_ID, age_s=2, metrics=faulty)

    views = health_views(state)
    assert views["farm_a"].health == "healthy"
    assert views["farm_a"].telemetry_freshness == "fresh"
    assert views["farm_b"].health == "stale"
    assert views["farm_b"].connection_state == "online"
    assert views["farm_c"].health == "reserved"
    assert views["reservoir"].health == "attention"
    assert views["reservoir"].metric_quality["missing"] == 1
    assert "sensor_fault:missing" in views["reservoir"].reasons


def test_node_health_reports_offline_and_recovers(db):
    clock = ManualClock(T0)
    state = WorldState(clock=clock)
    _apply(state, "farm_a", age_s=5, metrics=[MetricValue("soil_raw", 2000, "adc", "uncalibrated")])
    state.apply_status(StatusUpdate("farm_a", T0, "offline"))
    view = health_views(state)["farm_a"]
    assert view.health == "offline"

    clock.advance(10)
    state.apply_status(StatusUpdate("farm_a", clock.now, "online"))
    _apply(state, "farm_a", age_s=0, metrics=[MetricValue("soil_raw", 2010, "adc", "uncalibrated")])
    view = health_views(state, clock.now)["farm_a"]
    assert view.health == "healthy"
    assert view.last_status_at is not None


def test_node_health_hydrates_after_restart(seeded):
    db, clock, _state, _ingest = seeded
    fresh = WorldState(clock=clock)
    fresh.hydrate(db)
    view = health_views(fresh, clock.now)["farm_a"]
    assert view.last_telemetry_at is not None
    assert view.telemetry_age_seconds is not None


def test_open_alert_marks_a_node_as_attention(db):
    clock = ManualClock(T0)
    state = WorldState(clock=clock)
    _apply(state, "farm_a", age_s=1, metrics=[MetricValue("soil_raw", 2000, "adc", "uncalibrated")])
    views = build_node_health(
        state.snapshot(), now_epoch=epoch(T0), open_alerts={"farm_a": "stale_data"}
    )
    view = next(item for item in views if item.node_id == "farm_a")
    assert view.health == "attention"
    assert view.open_alert == "stale_data"


# =====================================
# REST ENDPOINTS
# =====================================


def test_series_endpoint(settings, db):
    clock = ManualClock(T0)
    state = WorldState(clock=clock)
    ingest = IngestService(db, clock=clock, state=state)
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=0))

    now = epoch(T0)
    with make_client(settings, db) as client:
        response = client.get(
            "/api/analytics/series",
            params={
                "node_id": "farm_a",
                "metric": "soil_raw",
                "start": now - 3600,
                "end": now + 3600,
                "bucket_seconds": 0,
            },
        )
        bad_metric = client.get(
            "/api/analytics/series",
            params={
                "node_id": "reservoir",
                "metric": "soil_raw",
                "start": now - 60,
                "end": now,
            },
        )
        unknown_node = client.get(
            "/api/analytics/series",
            params={
                "node_id": "farm_z",
                "metric": "soil_raw",
                "start": now - 60,
                "end": now,
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["node_id"] == "farm_a"
    assert body["series"][0]["unit"] == "adc"
    assert bad_metric.status_code == 400
    assert bad_metric.json()["code"] == "UNKNOWN_METRIC"
    assert unknown_node.status_code == 404


def test_events_endpoint(settings, db):
    clock = ManualClock(T0)
    state = WorldState(clock=clock)
    ingest = IngestService(db, clock=clock, state=state)
    send(ingest, "farm_a", "status", status_payload("offline"))

    now = epoch(T0)
    with make_client(settings, db) as client:
        response = client.get(
            "/api/analytics/events",
            params={"start": now - 3600, "end": now + 3600, "node_id": "farm_a"},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 1
    assert body["events"][0]["kind"] == "node_status"


def test_node_status_endpoint(settings, db):
    state = WorldState(clock=lambda: T0)
    ingest = IngestService(db, clock=lambda: T0, state=state)
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=0))
    # Seed the running app's world state directly; the app clock is real time.
    app = create_app(
        settings=settings,
        database=db,
        bridge_factory=lambda s, i: FakeBridge(),
        alert_monitor_enabled=False,
    )
    with TestClient(app) as client:
        app.state.world_state.apply_telemetry(
            TelemetryUpdate(
                node_id="farm_a",
                received_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=120),
                seq=1,
                uptime_s=1,
                fw="1.0.0",
                rssi=-60,
                metrics=(MetricValue("soil_raw", 2000, "adc", "uncalibrated"),),
            )
        )
        response = client.get("/api/nodes/status")

    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 5
    nodes = {node["node_id"]: node for node in body["nodes"]}
    assert nodes["farm_a"]["health"] == "stale"
    assert nodes["farm_a"]["connection_state"] == "online"
    assert nodes["farm_c"]["health"] == "reserved"
    assert nodes["farm_c"]["deployment_status"] == "reserved"
    assert body["freshness_threshold_s"] == 60.0


def test_analytics_endpoints_handle_database_errors(settings, db):
    with make_client(settings, db) as client:
        response = client.get(
            "/api/analytics/series",
            params={
                "node_id": "farm_a",
                "metric": "soil_raw",
                "start": 100,
                "end": 50,
            },
        )
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_RANGE"
