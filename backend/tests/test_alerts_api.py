"""Alert REST API, filters, lifecycle errors and WebSocket events."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app.alert_rules import ALERT_NODE_OFFLINE, SEVERITY_CRITICAL
from backend.app.alert_service import AlertCandidate
from backend.app.main import create_app
from backend.tests.conftest import encode, farm_telemetry, topic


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


def candidate(**overrides) -> AlertCandidate:
    values = dict(
        type=ALERT_NODE_OFFLINE,
        severity=SEVERITY_CRITICAL,
        dedupe_key="node_offline:farm_a",
        title="Node farm_a is offline",
        description="The node status system reports farm_a as offline.",
        suggested_action="Check the node power supply and network connectivity.",
        source="rule.node_offline.v1",
        node_id="farm_a",
    )
    values.update(overrides)
    return AlertCandidate(**values)


def seed_alert(client: TestClient, **overrides):
    return client.app.state.alerts.evaluate([candidate(**overrides)]).created[0]


# =====================================
# LIST, FILTER AND DETAIL
# =====================================


def test_empty_alert_list_and_counts(settings, db):
    with make_client(settings, db) as client:
        listing = client.get("/api/alerts").json()
        counts = client.get("/api/alerts/counts").json()
        sources = client.get("/api/alerts/sources").json()

    assert listing == {"count": 0, "alerts": []}
    assert counts == {
        "active": 0,
        "acknowledged": 0,
        "open": 0,
        "critical": 0,
        "warning": 0,
        "info": 0,
    }
    assert "low_reservoir" in sources["available"]
    # S-14 safety alert sources are available; none remain unavailable.
    assert sources["unavailable"] == {}
    assert "kill_switch_active" in sources["available"]
    assert "safety_rule_triggered" in sources["available"]


def test_alert_list_filters(settings, db):
    with make_client(settings, db) as client:
        client.app.state.alerts.evaluate(
            [
                candidate(),
                candidate(
                    type="stale_data",
                    severity="warning",
                    dedupe_key="stale_data:farm_b",
                    node_id="farm_b",
                    title="No fresh telemetry from farm_b",
                ),
            ]
        )
        all_alerts = client.get("/api/alerts").json()
        critical = client.get("/api/alerts", params={"severity": "critical"}).json()
        by_node = client.get("/api/alerts", params={"node_id": "farm_b"}).json()
        by_type = client.get("/api/alerts", params={"type": "stale_data"}).json()
        opened = client.get("/api/alerts", params={"status": "open"}).json()
        resolved = client.get("/api/alerts", params={"status": "resolved"}).json()

    assert all_alerts["count"] == 2
    assert [item["node_id"] for item in critical["alerts"]] == ["farm_a"]
    assert [item["node_id"] for item in by_node["alerts"]] == ["farm_b"]
    assert [item["type"] for item in by_type["alerts"]] == ["stale_data"]
    assert opened["count"] == 2
    assert resolved["count"] == 0


def test_invalid_filters_are_rejected(settings, db):
    with make_client(settings, db) as client:
        assert client.get("/api/alerts", params={"severity": "huge"}).status_code == 400
        assert client.get("/api/alerts", params={"status": "later"}).status_code == 400
        assert client.get("/api/alerts", params={"type": "unknown"}).status_code == 400
        assert client.get("/api/alerts", params={"limit": 501}).status_code == 422


def test_alert_detail_and_unknown_id(settings, db):
    with make_client(settings, db) as client:
        alert = seed_alert(client)
        detail = client.get(f"/api/alerts/{alert.id}")
        missing = client.get("/api/alerts/alert-missing")

    assert detail.status_code == 200
    body = detail.json()
    assert body["id"] == alert.id
    assert body["status"] == "active"
    assert body["source"] == "rule.node_offline.v1"
    assert body["suggested_action"]
    assert body["evidence"] == {}
    assert missing.status_code == 404
    assert missing.json()["code"] == "UNKNOWN_ALERT"


# =====================================
# ACKNOWLEDGE
# =====================================


def test_acknowledge_updates_the_alert_but_keeps_it_open(settings, db):
    with make_client(settings, db) as client:
        alert = seed_alert(client)
        response = client.post(
            f"/api/alerts/{alert.id}/acknowledge", json={"actor": "operator"}
        )
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "acknowledged"
        assert body["acknowledged_by"] == "operator"
        assert body["acknowledged_at"] is not None

        counts = client.get("/api/alerts/counts").json()
        assert counts["acknowledged"] == 1
        assert counts["open"] == 1

        # The condition is still true, so the alert stays and no new one appears.
        client.app.state.alerts.evaluate([candidate()])
        still = client.get(f"/api/alerts/{alert.id}").json()
        assert still["status"] == "acknowledged"
        assert client.get("/api/alerts", params={"status": "open"}).json()["count"] == 1


def test_acknowledge_is_idempotent(settings, db):
    with make_client(settings, db) as client:
        alert = seed_alert(client)
        first = client.post(f"/api/alerts/{alert.id}/acknowledge").json()
        second = client.post(f"/api/alerts/{alert.id}/acknowledge").json()
        assert second["status"] == "acknowledged"
        assert second["acknowledged_at"] == first["acknowledged_at"]


def test_resolved_alert_cannot_be_acknowledged(settings, db):
    with make_client(settings, db) as client:
        alert = seed_alert(client)
        client.app.state.alerts.evaluate([])
        response = client.post(f"/api/alerts/{alert.id}/acknowledge")

    assert response.status_code == 409
    assert response.json()["code"] == "ALERT_RESOLVED"


def test_acknowledge_unknown_alert_is_404(settings, db):
    with make_client(settings, db) as client:
        response = client.post("/api/alerts/alert-missing/acknowledge")
    assert response.status_code == 404
    assert response.json()["code"] == "UNKNOWN_ALERT"


def test_resolved_alerts_stay_listed(settings, db):
    with make_client(settings, db) as client:
        alert = seed_alert(client)
        client.app.state.alerts.evaluate([])
        all_alerts = client.get("/api/alerts").json()
        resolved = client.get("/api/alerts", params={"status": "resolved"}).json()
        open_alerts = client.get("/api/alerts", params={"status": "open"}).json()

    assert all_alerts["count"] == 1
    assert resolved["count"] == 1
    assert resolved["alerts"][0]["resolved_at"] is not None
    assert open_alerts["count"] == 0
    assert resolved["alerts"][0]["id"] == alert.id


# =====================================
# ENGINE VIA THE APP
# =====================================


def test_sensor_fault_alert_reaches_the_api(settings, db):
    with make_client(settings, db) as client:
        client.app.state.ingest.handle_message(
            topic("farm_a", "telemetry"),
            encode(farm_telemetry(seq=0, soil_temp_c=None)),
        )
        client.app.state.alert_engine.run()
        response = client.get("/api/alerts", params={"status": "open"})

    assert response.status_code == 200
    alerts = response.json()["alerts"]
    assert len(alerts) == 1
    assert alerts[0]["type"] == "sensor_fault"
    assert alerts[0]["metric"] == "soil_temp_c"
    assert alerts[0]["node_id"] == "farm_a"


# =====================================
# WEBSOCKET
# =====================================


def _receive_event(ws, name: str, limit: int = 8) -> dict:
    for _ in range(limit):
        envelope = ws.receive_json()
        if envelope["event"] == name:
            return envelope
    raise AssertionError(f"No {name} event received")


def test_websocket_alert_create_acknowledge_and_resolve(settings, db):
    with make_client(settings, db) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()  # initial snapshot
            alert = seed_alert(client)
            created = _receive_event(ws, "alert")
            assert created["data"]["id"] == alert.id
            assert created["data"]["status"] == "active"

            client.post(f"/api/alerts/{alert.id}/acknowledge")
            acknowledged = _receive_event(ws, "alert_update")
            assert acknowledged["data"]["status"] == "acknowledged"

            client.app.state.alerts.evaluate([])
            resolved = _receive_event(ws, "alert_update")
            assert resolved["data"]["status"] == "resolved"
            assert resolved["data"]["resolved_at"] is not None


def test_websocket_broadcasts_to_every_client(settings, db):
    with make_client(settings, db) as client:
        with client.websocket_connect("/ws") as first, client.websocket_connect("/ws") as second:
            first.receive_json()
            second.receive_json()
            alert = seed_alert(client)
            assert _receive_event(first, "alert")["data"]["id"] == alert.id
            assert _receive_event(second, "alert")["data"]["id"] == alert.id


def test_reconnect_recovers_alert_state_from_rest(settings, db):
    with make_client(settings, db) as client:
        alert = seed_alert(client)
        with client.websocket_connect("/ws") as ws:
            snapshot = ws.receive_json()
            assert snapshot["event"] == "state_update"
        listing = client.get("/api/alerts", params={"status": "open"}).json()

    assert listing["count"] == 1
    assert listing["alerts"][0]["id"] == alert.id
