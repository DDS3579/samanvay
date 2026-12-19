"""REST API tests with a fake bridge and a temporary SQLite database."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app.db import Database
from backend.app.main import create_app
from backend.tests.conftest import (
    encode,
    farm_telemetry,
    reservoir_telemetry,
    status_payload,
    topic,
)


class FakeBridge:
    def __init__(self, *, fail_start: bool = False, connect: bool = True) -> None:
        self.fail_start = fail_start
        self.connect = connect
        self.started = False
        self.stopped = False
        self.connected = False

    def start(self):
        if self.fail_start:
            raise OSError("broker unavailable")
        self.started = True
        self.connected = self.connect

    def stop(self):
        self.stopped = True
        self.connected = False


def make_app(settings, db, bridge):
    return create_app(settings=settings, database=db, bridge_factory=lambda s, i: bridge)


def send(client: TestClient, node_id: str, kind: str, payload) -> None:
    client.app.state.ingest.handle_message(topic(node_id, kind), encode(payload))


# =====================================
# LIFECYCLE
# =====================================


def test_database_initializes_on_startup(settings, tmp_path):
    path = tmp_path / "app-start.db"
    database = Database(path)
    bridge = FakeBridge()
    app = make_app(settings, database, bridge)
    with TestClient(app):
        pass

    from sqlalchemy import create_engine, inspect

    engine = create_engine(f"sqlite:///{path.as_posix()}")
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    assert {"readings", "node_status", "commands"} <= tables


def test_bridge_starts_and_stops_with_the_app(settings, db):
    bridge = FakeBridge()
    app = make_app(settings, db, bridge)
    with TestClient(app):
        assert bridge.started is True
        assert bridge.stopped is False
    assert bridge.stopped is True


def test_world_state_is_available_and_hydrated(settings, db):
    bridge = FakeBridge()
    app = make_app(settings, db, bridge)
    with TestClient(app) as client:
        assert client.app.state.world_state is not None
        assert client.get("/api/state").json()["deployment"]["farm_capacity"] == 4


def test_routers_are_registered_once(settings, db):
    app = make_app(settings, db, FakeBridge())
    paths = list(app.openapi()["paths"])
    assert paths == [
        "/api/health",
        "/api/state",
        "/api/nodes/status",
        "/api/nodes",
        "/api/readings",
        "/api/calibrations",
        "/api/calibrations/sensors",
        "/api/calibrations/{node_id}",
        "/api/calibrations/{node_id}/{sensor}",
        "/api/calibrations/{calibration_id}/activate",
        "/api/measurements/quality",
        "/api/alerts",
        "/api/alerts/counts",
        "/api/alerts/sources",
        "/api/alerts/{alert_id}",
        "/api/alerts/{alert_id}/acknowledge",
        "/api/analytics/series",
        "/api/analytics/events",
        "/api/urgency",
        "/api/urgency/{node_id}",
        "/api/allocation/preview",
        "/api/commands",
        "/api/commands/{cmd_id}",
        "/api/actuation/status",
        "/api/safety/status",
        "/api/safety/evaluations",
        "/api/safety/evaluations/{evaluation_id}",
        "/api/control/state",
        "/api/control/mode",
        "/api/control/manual",
        "/api/control/kill-switch/activate",
        "/api/control/kill-switch/release",
        "/api/control/drought/deactivate",
        "/api/control/history",
        "/api/forecast/reservoir",
        "/api/forecast",
        "/api/forecast/provenance",
        "/api/forecast/snapshots",
        "/api/forecast/evaluation",
        "/api/forecast/export",
        "/api/weather",
        "/api/bench/run",
        "/api/bench/results",
        "/api/agents/status",
        "/api/agents/decisions",
        "/api/agents/decisions/{cycle_id}",
        "/api/agents/run",
        "/api/sim/status",
        "/api/sim/scenarios",
        "/api/sim/start",
        "/api/sim/pause",
        "/api/sim/resume",
        "/api/sim/stop",
        "/api/sim/reset",
        "/api/sim/speed",
        "/api/sim/report",
    ]


# =====================================
# HEALTH
# =====================================


def test_health_keeps_existing_fields(settings, db):
    bridge = FakeBridge()
    app = make_app(settings, db, bridge)
    with TestClient(app) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["project"] == "Samanvay"
        assert body["stage"] == "foundation"
        assert body["mqtt"]["connected"] is True
        assert body["mqtt"]["host"] == "127.0.0.1"
        assert body["mqtt"]["port"] == 1883
        assert body["mqtt"]["error"] is None


def test_health_reports_database_and_metadata(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        body = client.get("/api/health").json()
        assert body["database"]["connected"] is True
        assert body["version"] == "0.1.0"
        assert body["active_pack"] == "irrigation"
        assert body["mode"] == "observe"
        assert isinstance(body["timestamp"], int)


def test_health_reports_degraded_when_mqtt_is_down(settings, db):
    bridge = FakeBridge(connect=False)
    app = make_app(settings, db, bridge)
    with TestClient(app) as client:
        body = client.get("/api/health").json()
        assert body["status"] == "degraded"
        assert body["mqtt"]["connected"] is False
        assert body["database"]["connected"] is True


def test_broker_failure_keeps_the_app_available(settings, db):
    bridge = FakeBridge(fail_start=True)
    app = make_app(settings, db, bridge)
    with TestClient(app) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "degraded"
        assert body["mqtt"]["connected"] is False
        assert body["mqtt"]["error"] == "broker unavailable"
    assert bridge.stopped is False


def test_health_never_returns_credentials(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        text = client.get("/api/health").text
    assert "test-password" not in text
    assert "mqtt_password" not in text
    assert "C:" not in text


def test_ingest_service_is_attached_to_app_state(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        assert client.app.state.ingest is not None
        assert client.app.state.database is db


# =====================================
# STATE
# =====================================


def test_state_returns_the_full_snapshot(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        response = client.get("/api/state")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/json")
        body = response.json()

    assert body["project"] == "Samanvay"
    assert body["mode"] == "observe"
    assert body["active_pack"] == "irrigation"
    assert body["deployment"] == {
        "farm_capacity": 4,
        "active_farm_ids": ["farm_a", "farm_b"],
        "reserved_farm_ids": ["farm_c", "farm_d"],
        "reservoir_node_id": "reservoir",
    }
    assert [farm["node_id"] for farm in body["farms"]] == [
        "farm_a",
        "farm_b",
        "farm_c",
        "farm_d",
    ]
    assert body["reservoir"]["node_id"] == "reservoir"
    assert body["mqtt"]["connected"] is True
    assert body["database"]["connected"] is True


def test_state_marks_reserved_nodes_as_reserved(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        body = client.get("/api/state").json()

    farms = {farm["node_id"]: farm for farm in body["farms"]}
    assert farms["farm_c"]["deployment_status"] == "reserved"
    assert farms["farm_d"]["deployment_status"] == "reserved"
    assert farms["farm_c"]["connection_state"] == "unknown"
    assert farms["farm_c"]["metrics"] == []


def test_state_shows_accepted_telemetry(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        send(client, "farm_a", "telemetry", farm_telemetry(seq=0, soil_raw=2345))
        send(client, "reservoir", "telemetry", reservoir_telemetry())
        body = client.get("/api/state").json()

    farms = {farm["node_id"]: farm for farm in body["farms"]}
    farm_a = farms["farm_a"]
    assert farm_a["connection_state"] == "online"
    assert farm_a["firmware_version"] == "1.0.0"
    stored = {item["metric"]: item for item in farm_a["metrics"]}
    assert stored["soil_raw"]["value"] == 2345
    assert stored["soil_raw"]["calibrated"] is False
    assert stored["soil_raw"]["quality"] == "uncalibrated"
    assert stored["soil_raw"]["calibrated"] is False
    assert all(
        item["quality"] == "valid"
        for metric, item in stored.items()
        if metric != "soil_raw"
    )

    reservoir = {item["metric"]: item for item in body["reservoir"]["metrics"]}
    assert set(reservoir) == {"dist_cm", "lux", "rain_raw"}


def test_state_reports_unimplemented_intelligence(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        body = client.get("/api/state").json()

    unavailable = {"available": False, "reason": "not_implemented"}
    # S-10 and S-17 added the urgency engine and forecaster.
    assert body["intelligence"]["urgency"] == {"available": True, "reason": None}
    assert body["intelligence"]["forecast"] == {"available": True, "reason": None}
    assert body["intelligence"]["decision"] == unavailable
    assert body["intelligence"]["alerts"] == unavailable


def test_state_is_updated_only_after_accepted_transactions(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        send(client, "farm_a", "telemetry", farm_telemetry(v=2))
        body = client.get("/api/state").json()
        farms = {farm["node_id"]: farm for farm in body["farms"]}
        assert farms["farm_a"]["connection_state"] == "unknown"
        assert farms["farm_a"]["metrics"] == []

        send(client, "farm_a", "telemetry", farm_telemetry(seq=0))
        body = client.get("/api/state").json()
        farms = {farm["node_id"]: farm for farm in body["farms"]}
        assert farms["farm_a"]["connection_state"] == "online"


# =====================================
# NODES
# =====================================


def test_nodes_returns_all_slots_and_the_reservoir(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        body = client.get("/api/nodes").json()

    assert body["count"] == 5
    assert [node["node_id"] for node in body["nodes"]] == [
        "farm_a",
        "farm_b",
        "farm_c",
        "farm_d",
        "reservoir",
    ]


def test_nodes_distinguish_reserved_from_offline(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        send(client, "farm_b", "status", status_payload("offline"))
        nodes = {node["node_id"]: node for node in client.get("/api/nodes").json()["nodes"]}

    assert nodes["farm_c"]["deployment_status"] == "reserved"
    assert nodes["farm_c"]["connection_state"] == "unknown"
    assert nodes["farm_c"]["firmware_version"] is None
    assert nodes["farm_c"]["last_seen"] is None
    assert nodes["farm_c"]["metric_count"] == 0

    assert nodes["farm_b"]["deployment_status"] == "active"
    assert nodes["farm_b"]["connection_state"] == "offline"


def test_nodes_report_online_state_metadata(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        send(client, "farm_a", "telemetry", farm_telemetry(seq=11))
        nodes = {node["node_id"]: node for node in client.get("/api/nodes").json()["nodes"]}

    farm_a = nodes["farm_a"]
    assert farm_a["connection_state"] == "online"
    assert farm_a["firmware_version"] == "1.0.0"
    assert farm_a["last_seq"] == 11
    assert farm_a["metric_count"] == 4
    assert isinstance(farm_a["last_seen"], int)
    assert farm_a["seconds_since_last_seen"] >= 0


# =====================================
# READINGS
# =====================================


def test_readings_return_stored_history(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        send(client, "farm_a", "telemetry", farm_telemetry(seq=0))
        response = client.get("/api/readings")

    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == 4
    assert set(rows[0]) == {
        "id",
        "ts",
        "node_id",
        "metric",
        "raw",
        "value",
        "unit",
        "quality",
        "raw_unit",
        "calibrated",
        "calibrated_value",
        "calibrated_unit",
        "calibration_id",
        "calibration_version",
        "quality_reason",
    }
    assert "pump_on" not in {row["metric"] for row in rows}


def test_readings_filter_by_node_and_metric(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        send(client, "farm_a", "telemetry", farm_telemetry(seq=0))
        send(client, "reservoir", "telemetry", reservoir_telemetry())
        by_node = client.get("/api/readings", params={"node_id": "reservoir"}).json()
        by_metric = client.get("/api/readings", params={"metric": "soil_raw"}).json()

    assert {row["node_id"] for row in by_node} == {"reservoir"}
    assert len(by_node) == 3
    assert [row["metric"] for row in by_metric] == ["soil_raw"]


def test_readings_since_filter(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        send(client, "farm_a", "telemetry", farm_telemetry(seq=0))
        assert len(client.get("/api/readings", params={"since": 0}).json()) == 4
        assert client.get("/api/readings", params={"since": 2_000_000_000}).json() == []


def test_readings_limit_is_enforced(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        send(client, "farm_a", "telemetry", farm_telemetry(seq=0))
        send(client, "farm_a", "telemetry", farm_telemetry(seq=1))
        limited = client.get("/api/readings", params={"limit": 3}).json()
        too_large = client.get("/api/readings", params={"limit": 1001})

    assert len(limited) == 3
    assert too_large.status_code == 422
    assert too_large.json()["code"] == "VALIDATION_ERROR"


def test_readings_are_chronological(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        send(client, "farm_a", "telemetry", farm_telemetry(seq=0))
        send(client, "farm_a", "telemetry", farm_telemetry(seq=1))
        rows = client.get("/api/readings", params={"node_id": "farm_a"}).json()

    stamps = [row["ts"] for row in rows]
    assert stamps == sorted(stamps)
    assert len(rows) == 8


def test_readings_unknown_node_is_404(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        response = client.get("/api/readings", params={"node_id": "farm_z"})

    assert response.status_code == 404
    assert response.json()["code"] == "UNKNOWN_NODE"
    assert "error" in response.json()


def test_readings_unknown_metric_is_400(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        response = client.get(
            "/api/readings", params={"node_id": "reservoir", "metric": "soil_raw"}
        )

    assert response.status_code == 400
    assert response.json()["code"] == "UNKNOWN_METRIC"


def test_readings_empty_history_returns_empty_array(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        response = client.get("/api/readings", params={"node_id": "farm_b"})

    assert response.status_code == 200
    assert response.json() == []


def test_readings_negative_since_is_rejected(settings, db):
    app = make_app(settings, db, FakeBridge())
    with TestClient(app) as client:
        response = client.get("/api/readings", params={"since": -1})

    assert response.status_code == 422
