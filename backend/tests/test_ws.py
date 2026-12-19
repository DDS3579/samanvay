"""WebSocket /ws tests with a fake bridge and a temporary database."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from backend.app.event_bus import EventManager
from backend.app.main import create_app
from backend.app.models import CommandRecord
from backend.app.state import WorldState
from backend.tests.conftest import (
    T0,
    ack_payload,
    encode,
    farm_telemetry,
    status_payload,
    topic,
)


class FakeBridge:
    def __init__(self, *, connect: bool = True) -> None:
        self.connect = connect
        self.started = False
        self.stopped = False
        self.connected = False

    def start(self):
        self.started = True
        self.connected = self.connect

    def stop(self):
        self.stopped = True
        self.connected = False


def build(settings, db, *, interval: float = 2.0, queue_size: int = 100):
    state = WorldState.from_settings(settings)
    manager = EventManager(state, state_interval_s=interval, queue_size=queue_size)
    bridge = FakeBridge()
    app = create_app(
        settings=settings,
        database=db,
        bridge_factory=lambda s, i: bridge,
        world_state=state,
        event_manager=manager,
    )
    return app, manager, bridge


def send(client: TestClient, node_id: str, kind: str, payload) -> None:
    client.app.state.ingest.handle_message(topic(node_id, kind), encode(payload))


def receive_until(ws, predicate, limit: int = 40) -> dict:
    for _ in range(limit):
        envelope = ws.receive_json()
        if predicate(envelope):
            return envelope
    raise AssertionError("expected event was not received")


def wait_until(predicate, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condition was not met in time")
        time.sleep(0.01)


# =====================================
# CONNECTION
# =====================================


def test_ws_accepts_client_and_sends_initial_snapshot(settings, db):
    app, manager, _ = build(settings, db)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            envelope = ws.receive_json()

    assert envelope["event"] == "state_update"
    assert envelope["event_id"] >= 1
    assert set(envelope) == {"event_id", "event", "timestamp", "data"}
    data = envelope["data"]
    assert data["project"] == "Samanvay"
    assert data["deployment"]["active_farm_ids"] == ["farm_a", "farm_b"]
    assert data["deployment"]["reserved_farm_ids"] == ["farm_c", "farm_d"]
    assert len(data["farms"]) == 4
    assert data["reservoir"]["node_id"] == "reservoir"


def test_two_clients_get_the_same_initial_snapshot(settings, db):
    app, _, _ = build(settings, db)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as first:
            with client.websocket_connect("/ws") as second:
                one = first.receive_json()
                two = second.receive_json()

    assert one["event"] == two["event"] == "state_update"
    assert one["data"] == two["data"]
    assert one["event_id"] != two["event_id"]


def test_two_clients_receive_the_same_broadcast(settings, db):
    app, _, _ = build(settings, db)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as first:
            with client.websocket_connect("/ws") as second:
                first.receive_json()
                second.receive_json()
                send(client, "farm_a", "telemetry", farm_telemetry(seq=0))

                one = receive_until(first, lambda item: item["event"] == "reading")
                two = receive_until(second, lambda item: item["event"] == "reading")

    assert one["event_id"] == two["event_id"]
    assert one["data"] == two["data"]


def test_client_can_reconnect(settings, db):
    app, manager, _ = build(settings, db)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            first = ws.receive_json()
        wait_until(lambda: manager.client_count == 0)
        with client.websocket_connect("/ws") as ws:
            second = ws.receive_json()

    assert second["event"] == "state_update"
    assert second["event_id"] > first["event_id"]


def test_client_disconnect_does_not_break_server(settings, db):
    app, manager, _ = build(settings, db)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
        wait_until(lambda: manager.client_count == 0)
        assert client.get("/api/health").status_code == 200
        assert manager.running is True


def test_invalid_client_input_is_ignored(settings, db):
    app, manager, _ = build(settings, db)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_text("not an event")
            ws.send_json({"command": "pump_on"})
            send(client, "farm_a", "telemetry", farm_telemetry(seq=0))
            envelope = receive_until(ws, lambda item: item["event"] == "reading")
            assert envelope["data"]["node_id"] == "farm_a"
        assert manager.running is True


def test_http_endpoints_work_while_ws_is_connected(settings, db):
    app, _, _ = build(settings, db)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            assert client.get("/api/health").status_code == 200
            assert client.get("/api/state").status_code == 200
            assert client.get("/api/nodes").status_code == 200
            assert client.get("/api/readings").status_code == 200


def test_ten_clients_receive_the_same_broadcast(settings, db):
    app, manager, _ = build(settings, db)
    with TestClient(app) as client:
        sessions = [client.websocket_connect("/ws") for _ in range(10)]
        sockets = [session.__enter__() for session in sessions]
        try:
            for ws in sockets:
                assert ws.receive_json()["event"] == "state_update"
            assert manager.client_count == 10
            send(client, "reservoir", "telemetry", reservoir_payload())
            for ws in sockets:
                envelope = receive_until(ws, lambda item: item["event"] == "reading")
                assert envelope["data"]["node_id"] == "reservoir"
        finally:
            for session in reversed(sessions):
                session.__exit__(None, None, None)


def reservoir_payload() -> dict:
    return {
        "v": 1,
        "node_id": "reservoir",
        "seq": 0,
        "uptime_s": 0,
        "dist_cm": 42.7,
        "lux": 18500,
        "rain_raw": 3980,
        "rssi": -58,
        "fw": "1.0.0",
        "err": [],
    }


# =====================================
# EVENTS
# =====================================


def test_accepted_telemetry_produces_reading_events(settings, db):
    app, _, _ = build(settings, db)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            send(client, "farm_a", "telemetry", farm_telemetry(seq=0, soil_raw=2310))
            readings = []
            while len(readings) < 4:
                envelope = ws.receive_json()
                if envelope["event"] == "reading":
                    readings.append(envelope)

    metrics = {item["data"]["metric"]: item["data"] for item in readings}
    assert set(metrics) == {"soil_raw", "soil_temp_c", "air_temp_c", "humidity_pct"}
    assert metrics["soil_raw"]["value"] == 2310
    assert metrics["soil_raw"]["unit"] == "adc"
    assert metrics["soil_raw"]["quality"] == "uncalibrated"
    assert metrics["soil_raw"]["calibrated"] is False
    ids = [item["event_id"] for item in readings]
    assert ids == sorted(ids)


def test_invalid_telemetry_produces_no_reading_event(settings, db):
    app, _, _ = build(settings, db, interval=0.05)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            send(client, "farm_a", "telemetry", farm_telemetry(v=2))
            send(client, "farm_a", "telemetry", farm_telemetry(soil_raw=99999))
            seen = [ws.receive_json() for _ in range(3)]

    assert all(item["event"] == "state_update" for item in seen)


def test_status_transition_produces_node_status(settings, db):
    app, _, _ = build(settings, db)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            send(client, "farm_a", "status", status_payload("online"))
            send(client, "farm_a", "status", status_payload("offline"))
            first = receive_until(ws, lambda item: item["event"] == "node_status")
            second = receive_until(ws, lambda item: item["event"] == "node_status")

    assert first["data"]["state"] == "online"
    assert second["data"]["node_id"] == "farm_a"
    assert second["data"]["state"] == "offline"
    assert isinstance(second["data"]["last_seen"], float)


def test_unchanged_status_produces_one_event(settings, db):
    app, _, _ = build(settings, db, interval=0.05)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            send(client, "farm_a", "status", status_payload("online"))
            send(client, "farm_a", "status", status_payload("online"))
            collected = [ws.receive_json() for _ in range(4)]

    statuses = [item for item in collected if item["event"] == "node_status"]
    assert len(statuses) == 1
    assert statuses[0]["data"]["state"] == "online"


def test_ack_produces_ack_event(settings, db):
    app, _, _ = build(settings, db)
    with db.session() as session:
        session.add(
            CommandRecord(
                cmd_id="c-ws",
                ts=T0,
                node_id="farm_a",
                actuator="pump",
                command="on",
                duration_s=10,
                state="pending",
                lifecycle_status="SIMULATED_DISPATCHED",
                dispatch_attempts=1,
                provenance="simulation",
                dispatch_mode="simulation",
            )
        )
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            send(client, "farm_a", "ack", ack_payload(cmd_id="c-ws", state="started"))
            envelope = receive_until(ws, lambda item: item["event"] == "ack")

    # A simulated ack never reports physical pump state.
    assert envelope["data"] == {
        "cmd_id": "c-ws",
        "node_id": "farm_a",
        "state": "started",
        "pump_on": False,
        "simulated": True,
        "reason": None,
    }


def test_state_updates_are_broadcast_periodically(settings, db):
    app, _, _ = build(settings, db, interval=0.05)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            first = ws.receive_json()
            second = ws.receive_json()
            third = ws.receive_json()

    assert first["event"] == second["event"] == third["event"] == "state_update"
    assert first["event_id"] < second["event_id"] < third["event_id"]
    assert second["timestamp"] >= first["timestamp"]
    assert second["data"]["deployment"]["farm_capacity"] == 4


def test_reserved_nodes_are_never_offline_events(settings, db):
    app, _, _ = build(settings, db, interval=0.05)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            send(client, "farm_c", "status", status_payload("offline"))
            send(client, "farm_c", "status", status_payload("offline"))
            collected = []
            for _ in range(60):
                envelope = ws.receive_json()
                collected.append(envelope)
                state_updates = [item for item in collected if item["event"] == "state_update"]
                if len(state_updates) >= 3:
                    break

    assert len([item for item in collected if item["event"] == "state_update"]) >= 3
    assert not [
        item
        for item in collected
        if item["event"] == "node_status" and item["data"].get("node_id") == "farm_c"
    ]


# =====================================
# SHUTDOWN
# =====================================


def test_shutdown_stops_broadcaster_and_clears_clients(settings, db):
    app, manager, bridge = build(settings, db, interval=0.05)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
        assert bridge.started is True

    assert bridge.stopped is True
    assert manager.client_count == 0
    assert manager._state_task is None
    assert manager.running is False


def test_ws_route_is_not_in_the_openapi_document(settings, db):
    app, _, _ = build(settings, db)
    paths = list(app.openapi()["paths"])
    assert "/ws" not in paths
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
