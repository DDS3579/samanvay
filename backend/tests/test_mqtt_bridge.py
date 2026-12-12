"""MQTT bridge tests with a fake Paho client. No broker is required."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from backend.app.config import REPO_ROOT, ConfigurationError, Settings
from backend.app.ingest import IngestService
from backend.app.mqtt_bridge import (
    ACK_TOPIC,
    CLIENT_ID,
    HEARTBEAT_TOPIC,
    STATUS_TOPIC,
    TELEMETRY_TOPIC,
    MqttBridge,
)
from backend.tests.conftest import FixedClock, encode, farm_telemetry, topic


class FakeMqttClient:
    def __init__(self, client_id: str, *, fail_connect: bool = False) -> None:
        self.client_id = client_id
        self.fail_connect = fail_connect
        self.published: list[dict] = []
        self.subscriptions: list[tuple[str, int]] = []
        self.connected = False
        self.loop_running = False
        self.disconnect_count = 0
        self.reconnect_delay: tuple[int, int] | None = None
        self.on_connect = None
        self.on_disconnect = None
        self.on_message = None

    def connect(self, host, port, keepalive=60):
        if self.fail_connect:
            raise OSError("connection refused")
        self.connected = True
        self.on_connect(self, None, {}, 0, None)

    def loop_start(self):
        self.loop_running = True

    def loop_stop(self):
        self.loop_running = False

    def disconnect(self):
        self.connected = False
        self.disconnect_count += 1

    def is_connected(self):
        return self.connected

    def subscribe(self, topic, qos=0):
        self.subscriptions.append((topic, qos))

    def publish(self, topic, payload=None, qos=0, retain=False):
        if isinstance(payload, (bytes, bytearray)):
            payload = payload.decode()
        self.published.append(
            {
                "topic": topic,
                "payload": json.loads(payload) if payload else None,
                "qos": qos,
                "retain": retain,
            }
        )

    def reconnect_delay_set(self, min_delay=1, max_delay=120):
        self.reconnect_delay = (min_delay, max_delay)

    def messages(self, topic):
        return [item for item in self.published if item["topic"] == topic]


@pytest.fixture
def fake_client() -> FakeMqttClient:
    return FakeMqttClient(CLIENT_ID)


@pytest.fixture
def bridge(settings, db, fake_client):
    ingest = IngestService(db)
    created: dict = {}

    def factory(client_id):
        created["client_id"] = client_id
        return fake_client

    instance = MqttBridge(settings, ingest, client_factory=factory, clock=FixedClock())
    instance._factory_ids = created
    return instance


def start_bridge(instance: MqttBridge) -> None:
    instance.start(background=False, start_heartbeat=False)


# =====================================
# CONFIGURATION
# =====================================


def test_core_account_configuration_is_loaded():
    settings = Settings.from_env(
        {
            "MQTT_HOST": "127.0.0.1",
            "MQTT_PORT": "1883",
            "MQTT_USER": "core",
            "MQTT_PASSWORD": "secret-value",
            "MQTT_KEEPALIVE": "30",
            "MQTT_HEARTBEAT_INTERVAL_S": "5",
            "MQTT_PROTOCOL": "3.1.1",
            "DB_PATH": "data/samanvay.db",
        },
        load_env_file=False,
    )
    assert settings.mqtt_user == "core"
    assert settings.mqtt_password == "secret-value"
    assert settings.mqtt_keepalive == 30
    assert settings.mqtt_heartbeat_interval_s == 5
    assert settings.db_path == REPO_ROOT / "data" / "samanvay.db"


def test_password_is_not_in_settings_repr():
    settings = Settings(mqtt_password="top-secret")
    assert "top-secret" not in repr(settings)


def test_missing_core_password_is_actionable():
    with pytest.raises(ConfigurationError) as excinfo:
        Settings.from_env({"MQTT_USER": "core"}, load_env_file=False)
    message = str(excinfo.value)
    assert "MQTT_PASSWORD" in message
    assert "simulator" in message.lower()


# =====================================
# SUBSCRIPTIONS AND STATUS
# =====================================


def test_backend_uses_core_client_id(bridge):
    assert bridge._factory_ids["client_id"] == CLIENT_ID == "samanvay-core"


def test_required_subscriptions_are_requested(bridge, fake_client):
    start_bridge(bridge)
    try:
        assert fake_client.subscriptions == [
            (TELEMETRY_TOPIC, 0),
            (STATUS_TOPIC, 1),
            (ACK_TOPIC, 1),
        ]
    finally:
        bridge.stop()


def test_reconnection_resubscribes(bridge, fake_client):
    start_bridge(bridge)
    try:
        fake_client.on_connect(fake_client, None, {}, 0, None)
        assert len(fake_client.subscriptions) == 6
        assert fake_client.subscriptions.count((TELEMETRY_TOPIC, 0)) == 2
    finally:
        bridge.stop()


def test_connection_status_is_accurate(bridge, fake_client):
    assert bridge.connected is False
    start_bridge(bridge)
    try:
        assert bridge.connected is True
        fake_client.connected = False
        fake_client.on_disconnect(fake_client, None, None, 7, None)
        assert bridge.connected is False
    finally:
        bridge.stop()


# =====================================
# HEARTBEAT
# =====================================


def test_heartbeat_publishes_every_five_seconds(bridge, fake_client):
    clock: FixedClock = bridge.clock  # type: ignore[assignment]
    start_bridge(bridge)
    try:
        clock.advance(4)
        assert bridge.tick_heartbeat() is False
        assert fake_client.messages(HEARTBEAT_TOPIC) == []

        clock.advance(1)
        assert bridge.tick_heartbeat() is True
        clock.advance(5)
        assert bridge.tick_heartbeat() is True

        messages = fake_client.messages(HEARTBEAT_TOPIC)
        assert [item["payload"]["seq"] for item in messages] == [0, 1]
        assert all(item["payload"]["v"] == 1 for item in messages)
        assert all(item["qos"] == 0 for item in messages)
    finally:
        bridge.stop()


def test_heartbeat_is_not_published_when_disconnected(bridge, fake_client):
    start_bridge(bridge)
    fake_client.on_disconnect(fake_client, None, None, 7, None)
    clock: FixedClock = bridge.clock  # type: ignore[assignment]
    clock.advance(10)
    try:
        assert bridge.tick_heartbeat() is False
        assert fake_client.messages(HEARTBEAT_TOPIC) == []
    finally:
        bridge.stop()


def test_heartbeat_stops_during_shutdown(bridge, fake_client):
    clock: FixedClock = bridge.clock  # type: ignore[assignment]
    start_bridge(bridge)
    clock.advance(5)
    assert bridge.tick_heartbeat() is True
    bridge.stop()

    clock.advance(30)
    assert bridge.tick_heartbeat() is False
    assert len(fake_client.messages(HEARTBEAT_TOPIC)) == 1
    assert bridge.connected is False
    assert fake_client.disconnect_count == 1
    assert fake_client.loop_running is False


# =====================================
# MESSAGE CALLBACKS
# =====================================


def test_callback_routes_messages_to_ingest(bridge, db):
    start_bridge(bridge)
    try:
        payload = encode(farm_telemetry(seq=0))
        message = SimpleNamespace(topic=topic("farm_a", "telemetry"), payload=payload)
        bridge._on_message(bridge.client, None, message)
        from sqlalchemy import select

        from backend.app.models import Reading

        with db.session() as session:
            rows = session.scalars(select(Reading)).all()
        assert len(rows) == 4
    finally:
        bridge.stop()


def test_callbacks_do_not_crash_on_malformed_messages(bridge):
    start_bridge(bridge)
    try:
        for payload in (b"{bad", b"null", b"[]"):
            message = SimpleNamespace(topic=topic("farm_a", "telemetry"), payload=payload)
            bridge._on_message(bridge.client, None, message)
        bridge._on_message(bridge.client, None, SimpleNamespace(topic="", payload=b""))
    finally:
        bridge.stop()


# =====================================
# DEGRADED START
# =====================================


def test_broker_unavailability_does_not_crash_the_bridge(settings, db):
    failing = FakeMqttClient(CLIENT_ID, fail_connect=True)
    ingest = IngestService(db)
    bridge = MqttBridge(
        settings, ingest, client_factory=lambda cid: failing, clock=FixedClock()
    )
    bridge.start(background=False, start_heartbeat=False)
    try:
        assert bridge.connected is False
        assert bridge.error is not None
        fake_factory = bridge.client
        assert fake_factory is failing
    finally:
        bridge.stop()
