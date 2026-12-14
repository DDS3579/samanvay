"""S-10 service, REST API and event integration.

Fixtures use a temporary SQLite database and an in-memory world state. No live
broker or hardware is used.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from backend.app.db import Database
from backend.app.engine.urgency import STATUS_RESERVED, STATUS_SCORED
from backend.app.ingest import MetricValue, TelemetryUpdate
from backend.app.main import create_app
from backend.app.models import CommandRecord, Reading
from backend.app.state import WorldState
from backend.app.urgency_service import UrgencyService
from backend.tests.conftest import encode, farm_telemetry, topic

T0 = datetime(2026, 1, 1, 12, 0, 0)


def epoch(value: datetime) -> float:
    return float(value.replace(tzinfo=UTC).timestamp())


class FakeBridge:
    def start(self):
        self.connected = True

    def stop(self):
        self.connected = False


class FakeEvents:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def publish(self, event: str, data) -> bool:  # noqa: ANN001
        self.events.append((event, dict(data)))
        return True


def calibrated_soil(value: float, ts: datetime) -> TelemetryUpdate:
    return TelemetryUpdate(
        node_id="farm_a",
        received_at=ts,
        seq=1,
        uptime_s=100,
        fw="1.0.0",
        rssi=-60,
        metrics=(
            MetricValue(
                metric="soil_raw",
                value=value,
                unit="%",
                quality="valid",
                raw=2400.0,
                raw_unit="adc",
                calibrated=True,
                calibrated_value=value,
                calibrated_unit="%",
                calibration_id="cal-farm_a-soil_moisture-v1",
                calibration_version=1,
            ),
        ),
    )


def seed_history(db: Database) -> None:
    base = epoch(T0)
    with db.session() as session:
        for offset, value in ((1800, 45.5), (900, 44.0), (0, 42.5)):
            session.add(
                Reading(
                    ts=T0 - timedelta(seconds=offset),
                    node_id="farm_a",
                    metric="soil_raw",
                    raw=2400.0,
                    value=value,
                    unit="%",
                    quality="valid",
                    raw_unit="adc",
                    calibrated=True,
                    calibrated_value=value,
                    calibrated_unit="%",
                    calibration_id="cal-farm_a-soil_moisture-v1",
                    calibration_version=1,
                )
            )
        session.add(
            CommandRecord(
                cmd_id="c-done-1",
                ts=T0 - timedelta(hours=13),
                node_id="farm_a",
                actuator="pump",
                command="on",
                duration_s=30,
                state="done",
                updated=T0 - timedelta(hours=12),
            )
        )
        # A requested but never completed command must not count as watering.
        session.add(
            CommandRecord(
                cmd_id="c-pending-1",
                ts=T0 - timedelta(hours=1),
                node_id="farm_b",
                actuator="pump",
                command="on",
                duration_s=30,
                state="pending",
                updated=T0 - timedelta(hours=1),
            )
        )
    del base


def build_service(db: Database) -> tuple[UrgencyService, WorldState, FakeEvents]:
    state = WorldState(clock=lambda: T0)
    state.apply_telemetry(calibrated_soil(42.5, T0))
    events = FakeEvents()
    service = UrgencyService(db, state, clock=lambda: T0, events=events, hardware="sim")
    return service, state, events


# =====================================
# SERVICE
# =====================================


def test_service_scores_an_eligible_active_farm(db):
    seed_history(db)
    service, _, _ = build_service(db)
    payload = service.evaluate_all(now=epoch(T0))
    nodes = {node["node_id"]: node for node in payload["nodes"]}

    farm_a = nodes["farm_a"]
    assert farm_a["status"] == STATUS_SCORED
    assert farm_a["score"] is not None
    assert 0.0 <= farm_a["score"] <= 1.0
    assert farm_a["moisture"]["calibrated"] is True
    assert farm_a["moisture"]["quality"] == "valid"
    assert farm_a["watering"]["command_id"] == "c-done-1"
    assert farm_a["watering"]["evidence"] == "command_ack_done"
    assert farm_a["trend"]["method"] == "linear_30m_fallback"
    assert farm_a["trend"]["sample_count"] == 3
    assert farm_a["rain"]["available"] is False
    assert farm_a["rain"]["applied"] is False
    assert farm_a["provenance"] == "sim"


def test_farm_b_has_no_verified_watering_record(db):
    seed_history(db)
    service, _, _ = build_service(db)
    payload = service.evaluate_all(now=epoch(T0))
    farm_b = next(node for node in payload["nodes"] if node["node_id"] == "farm_b")
    # farm_b has no telemetry in this fixture, so it is not scored at all.
    assert farm_b["status"] != STATUS_SCORED
    assert farm_b["score"] is None
    assert "WATERING_HISTORY_UNAVAILABLE" in farm_b["reasons"]


def test_reserved_farms_are_never_scored(db):
    seed_history(db)
    service, _, _ = build_service(db)
    payload = service.evaluate_all(now=epoch(T0))
    for node in payload["nodes"]:
        if node["node_id"] in ("farm_c", "farm_d"):
            assert node["status"] == STATUS_RESERVED
            assert node["score"] is None
            assert node["deployment_status"] == "reserved"


def test_only_valid_calibrated_rows_enter_the_trend(db):
    seed_history(db)
    with db.session() as session:
        # Raw/uncalibrated, invalid and different-calibration rows must be ignored.
        session.add(
            Reading(
                ts=T0 - timedelta(seconds=600),
                node_id="farm_a",
                metric="soil_raw",
                raw=2300.0,
                value=20.0,
                unit="adc",
                quality="uncalibrated",
                calibrated=False,
            )
        )
        session.add(
            Reading(
                ts=T0 - timedelta(seconds=300),
                node_id="farm_a",
                metric="soil_raw",
                raw=2300.0,
                value=99.0,
                unit="%",
                quality="valid",
                calibrated=True,
                calibrated_value=99.0,
                calibrated_unit="%",
                calibration_id="cal-other",
                calibration_version=9,
            )
        )
    service, _, _ = build_service(db)
    payload = service.evaluate_all(now=epoch(T0))
    farm_a = next(node for node in payload["nodes"] if node["node_id"] == "farm_a")
    assert farm_a["status"] == STATUS_SCORED
    assert farm_a["trend"]["sample_count"] == 3


def test_urgency_event_is_published_only_when_the_result_changes(db):
    seed_history(db)
    service, _, events = build_service(db)
    service.refresh()
    first = [item for item in events.events if item[0] == "urgency_update"]
    assert len(first) == 1
    assert first[0][1]["count"] == 4
    assert first[0][1]["scored_count"] == 1

    service.refresh()
    assert len([item for item in events.events if item[0] == "urgency_update"]) == 1


# =====================================
# REST API
# =====================================


def make_client(settings, db) -> TestClient:
    app = create_app(
        settings=settings,
        database=db,
        bridge_factory=lambda s, i: FakeBridge(),
        alert_monitor_enabled=False,
    )
    return TestClient(app)


def test_urgency_endpoint_lists_every_slot_without_a_fake_zero(settings, db):
    with make_client(settings, db) as client:
        response = client.get("/api/urgency")

    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 4
    nodes = {node["node_id"]: node for node in body["nodes"]}
    assert nodes["farm_a"]["score"] is None
    assert nodes["farm_a"]["status"] == "insufficient_data"
    assert nodes["farm_a"]["moisture"] is not None
    assert "MOISTURE_MISSING" in nodes["farm_a"]["reasons"]
    assert nodes["farm_c"]["status"] == "reserved"
    assert nodes["farm_c"]["score"] is None
    assert body["policy"]["weights"] == {"gap": 0.4, "ttc": 0.3, "sens": 0.2, "wait": 0.1}
    assert body["scored_count"] == 0


def test_calibrated_telemetry_does_not_create_a_score_without_history(settings, db):
    with make_client(settings, db) as client:
        created = client.post(
            "/api/calibrations",
            json={
                "node_id": "farm_a",
                "sensor": "soil_moisture",
                "dry_reference_raw": 3200,
                "wet_reference_raw": 1300,
                "activate": True,
            },
        )
        assert created.status_code == 201
        client.app.state.ingest.handle_message(
            topic("farm_a", "telemetry"), encode(farm_telemetry(soil_raw=2310))
        )
        body = client.get("/api/urgency/farm_a").json()

    assert body["status"] == "insufficient_data"
    assert body["score"] is None
    assert body["moisture"]["calibrated"] is True
    assert body["moisture"]["quality"] == "valid"
    assert "INSUFFICIENT_TREND_HISTORY" in body["reasons"]
    assert "WATERING_HISTORY_UNAVAILABLE" in body["reasons"]


def test_individual_node_lookup(settings, db):
    with make_client(settings, db) as client:
        ok = client.get("/api/urgency/farm_c")
        unknown = client.get("/api/urgency/reservoir")

    assert ok.status_code == 200
    assert ok.json()["node_id"] == "farm_c"
    assert ok.json()["status"] == "reserved"
    assert unknown.status_code == 404
    assert unknown.json()["code"] == "UNKNOWN_NODE"


def test_urgency_does_not_emit_pump_commands(settings, db):
    with make_client(settings, db) as client:
        client.get("/api/urgency")
        with client.app.state.database.session() as session:
            commands = session.query(CommandRecord).count()
    assert commands == 0


def test_world_state_advertises_the_urgency_engine(settings, db):
    with make_client(settings, db) as client:
        body = client.get("/api/state").json()
    assert body["intelligence"]["urgency"] == {"available": True, "reason": None}
    assert body["intelligence"]["decision"]["available"] is False


def test_existing_analytics_endpoints_still_work(settings, db):
    with make_client(settings, db) as client:
        response = client.get("/api/analytics/series", params={
            "node_id": "farm_a",
            "metric": "soil_raw",
            "start": 0,
            "end": 60,
        })
    assert response.status_code == 200
    assert response.json()["sample_count"] == 0
