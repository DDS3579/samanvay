"""Unit tests for the S-03 MQTT simulator skeleton.

No live Mosquitto broker is required: a fake MQTT client records traffic and
a fake clock makes every timer deterministic.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from backend.app.schemas import (
    AcknowledgementMessage,
    FarmTelemetry,
    ReservoirTelemetry,
)
from sim.simulator import (
    Simulator,
    SimulatorConfig,
    SimulatorConfigError,
)


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeClient:
    """Small stand-in for paho.mqtt.client.Client."""

    def __init__(self, client_id: str) -> None:
        self.client_id = client_id
        self.published: list[dict] = []
        self.subscriptions: list[tuple[str, int]] = []
        self.will: tuple[str, str, int, bool] | None = None
        self.connected = False
        self.loop_running = False
        self.disconnect_count = 0
        self.reconnect_delay: tuple[int, int] | None = None

        self.on_connect = None
        self.on_disconnect = None
        self.on_message = None

    # ------------------------------------------------------------------
    def will_set(self, topic, payload=None, qos=0, retain=False):
        if isinstance(payload, (bytes, bytearray)):
            payload = payload.decode()
        self.will = (topic, payload, qos, retain)

    def reconnect_delay_set(self, min_delay=1, max_delay=120):
        self.reconnect_delay = (min_delay, max_delay)

    def connect(self, host, port, keepalive=60):
        self.connected = True
        if self.on_connect is not None:
            self.on_connect(self, None, {}, 0, None)

    def loop_start(self):
        self.loop_running = True

    def loop_stop(self):
        self.loop_running = False

    def disconnect(self):
        self.connected = False
        self.disconnect_count += 1

    def subscribe(self, topic, qos=0):
        self.subscriptions.append((topic, qos))

    def publish(self, topic, payload=None, qos=0, retain=False):
        if isinstance(payload, (bytes, bytearray)):
            payload = payload.decode()
        data = json.loads(payload) if isinstance(payload, str) and payload else payload
        self.published.append(
            {"topic": topic, "payload": data, "qos": qos, "retain": retain}
        )

    # ------------------------------------------------------------------
    def deliver(self, topic: str, payload) -> None:
        if isinstance(payload, str):
            payload = payload.encode()
        message = SimpleNamespace(topic=topic, payload=payload)
        self.on_message(self, None, message)

    def send_command(self, payload, node_id: str = "farm_a") -> None:
        if not isinstance(payload, (str, bytes)):
            payload = json.dumps(payload)
        self.deliver(f"samanvay/irrigation/{node_id}/cmd", payload)

    def messages(self, topic: str) -> list[dict]:
        return [item for item in self.published if item["topic"] == topic]

    def telemetry(self, node_id: str) -> list[dict]:
        return self.messages(f"samanvay/irrigation/{node_id}/telemetry")

    def acks(self, node_id: str) -> list[dict]:
        return [item["payload"] for item in self.messages(f"samanvay/irrigation/{node_id}/ack")]

    def statuses(self, node_id: str) -> list[dict]:
        return [item["payload"] for item in self.messages(f"samanvay/irrigation/{node_id}/status")]


def make_config(**overrides) -> SimulatorConfig:
    values = {
        "host": "127.0.0.1",
        "port": 1883,
        "sim_user": "sim",
        "sim_password": "test-password",
        "active_farm_ids": ("farm_a", "farm_b"),
    }
    values.update(overrides)
    return SimulatorConfig(**values)


def make_simulator(clock: FakeClock, config: SimulatorConfig | None = None):
    clients: dict[str, FakeClient] = {}

    def factory(client_id: str) -> FakeClient:
        client = FakeClient(client_id)
        clients[client_id] = client
        return client

    simulator = Simulator(
        config or make_config(),
        client_factory=factory,
        clock=clock,
        ip_address="10.0.0.5",
    )
    simulator.start()
    return simulator, clients


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def sim(clock):
    simulator, clients = make_simulator(clock)
    yield simulator
    simulator.stop()


def on_command(**overrides) -> dict:
    payload = {
        "v": 1,
        "cmd_id": "c-001",
        "node_id": "farm_a",
        "actuator": "pump",
        "command": "on",
        "duration_s": 30,
    }
    payload.update(overrides)
    return payload


# =====================================
# REGISTRY
# =====================================


def test_default_registry_has_farm_a_farm_b_and_reservoir(sim):
    assert set(sim.nodes) == {"farm_a", "farm_b", "reservoir"}
    assert sim.nodes["farm_a"].interval_s == 10
    assert sim.nodes["farm_b"].interval_s == 10
    assert sim.nodes["reservoir"].interval_s == 5
    assert sim.nodes["farm_a"].supports_commands is True
    assert sim.nodes["reservoir"].supports_commands is False


def test_farm_c_and_farm_d_never_publish(sim, clock):
    clock.advance(30)
    sim.tick()
    for client in sim.clients.values():
        for item in client.published:
            assert "/farm_c/" not in item["topic"]
            assert "/farm_d/" not in item["topic"]


def test_unknown_active_farm_id_is_refused():
    with pytest.raises(SimulatorConfigError):
        SimulatorConfig.from_env(
            {
                "MQTT_SIM_USER": "sim",
                "MQTT_SIM_PASSWORD": "secret",
                "ACTIVE_FARM_IDS": "farm_a,farm_z",
            },
            load_env_file=False,
        )


def test_reserved_farm_cannot_be_activated_with_capacity_two():
    with pytest.raises(SimulatorConfigError):
        SimulatorConfig.from_env(
            {
                "MQTT_SIM_USER": "sim",
                "MQTT_SIM_PASSWORD": "secret",
                "FARM_CAPACITY": "2",
                "ACTIVE_FARM_IDS": "farm_c",
            },
            load_env_file=False,
        )


# =====================================
# TELEMETRY
# =====================================


def test_farm_telemetry_validates(sim, clock):
    sim.tick()
    payload = sim.clients["samanvay-sim-farm-a"].telemetry("farm_a")[0]["payload"]
    model = FarmTelemetry.model_validate(payload)
    assert model.node_id == "farm_a"
    assert model.v == 1
    assert model.err == []


def test_reservoir_telemetry_validates(sim):
    sim.tick()
    payload = sim.clients["samanvay-sim-reservoir"].telemetry("reservoir")[0]["payload"]
    model = ReservoirTelemetry.model_validate(payload)
    assert model.node_id == "reservoir"
    assert model.v == 1


def test_sequence_numbers_increment_independently(sim, clock):
    sim.tick()
    clock.advance(10)
    sim.tick()
    clock.advance(10)
    sim.tick()

    farm_a = [
        item["payload"]["seq"]
        for item in sim.clients["samanvay-sim-farm-a"].telemetry("farm_a")
    ]
    farm_b = [
        item["payload"]["seq"]
        for item in sim.clients["samanvay-sim-farm-b"].telemetry("farm_b")
    ]
    reservoir = [
        item["payload"]["seq"]
        for item in sim.clients["samanvay-sim-reservoir"].telemetry("reservoir")
    ]

    assert farm_a == [0, 1, 2]
    assert farm_b == [0, 1, 2]
    assert reservoir == list(range(len(reservoir)))
    assert len(reservoir) >= 3


def test_invalid_payload_is_not_published(sim, monkeypatch):
    node = sim.nodes["farm_a"]
    monkeypatch.setattr(
        node,
        "build_telemetry",
        lambda: {
            "v": 1,
            "node_id": "farm_a",
            "seq": 0,
            "uptime_s": 0,
            "soil_raw": 99999,
            "soil_temp_c": None,
            "air_temp_c": None,
            "humidity_pct": None,
            "pump_on": False,
            "rssi": -60,
            "fw": "1.0.0",
            "err": [],
        },
    )
    sim.tick()
    assert sim.clients["samanvay-sim-farm-a"].telemetry("farm_a") == []
    assert node.seq == 0


def test_unavailable_sensor_is_null_and_named_in_err(sim):
    node = sim.nodes["farm_a"]
    node.faults.add("soil_raw")
    node.publish_telemetry()
    payload = sim.clients["samanvay-sim-farm-a"].telemetry("farm_a")[0]["payload"]
    assert payload["soil_raw"] is None
    assert "soil_raw" in payload["err"]
    FarmTelemetry.model_validate(payload)


def test_telemetry_is_reproducible_with_the_same_seed():
    clock_a = FakeClock()
    sim_a, clients_a = make_simulator(clock_a, make_config(seed=7))
    sim_a.tick()
    payload_a = clients_a["samanvay-sim-farm-a"].telemetry("farm_a")[0]["payload"]
    sim_a.stop()

    clock_b = FakeClock()
    sim_b, clients_b = make_simulator(clock_b, make_config(seed=7))
    sim_b.tick()
    payload_b = clients_b["samanvay-sim-farm-a"].telemetry("farm_a")[0]["payload"]
    sim_b.stop()

    assert payload_a == payload_b


# =====================================
# SUBSCRIPTIONS AND STATUS
# =====================================


def test_farm_subscribes_only_to_its_own_command_topic(sim):
    client = sim.clients["samanvay-sim-farm-a"]
    topics = [topic for topic, _ in client.subscriptions]
    assert "samanvay/system/heartbeat" in topics
    assert "samanvay/irrigation/farm_a/cmd" in topics
    assert "samanvay/irrigation/farm_b/cmd" not in topics
    assert "samanvay/irrigation/reservoir/cmd" not in topics
    assert client.subscriptions.count(("samanvay/irrigation/farm_a/cmd", 1)) == 1


def test_reservoir_never_subscribes_to_pump_commands(sim):
    topics = [topic for topic, _ in sim.clients["samanvay-sim-reservoir"].subscriptions]
    assert topics == ["samanvay/system/heartbeat"]


def test_last_will_is_offline_status(sim):
    will = sim.clients["samanvay-sim-farm-a"].will
    assert will is not None
    topic, payload, qos, retain = will
    assert topic == "samanvay/irrigation/farm_a/status"
    assert json.loads(payload) == {"v": 1, "state": "offline"}
    assert qos == 1
    assert retain is True

    reservoir_will = sim.clients["samanvay-sim-reservoir"].will
    assert reservoir_will[0] == "samanvay/irrigation/reservoir/status"


def test_online_status_is_published_on_connect(sim):
    status = sim.clients["samanvay-sim-farm-a"].statuses("farm_a")[0]
    assert status == {"v": 1, "state": "online", "fw": "1.0.0", "ip": "10.0.0.5"}


# =====================================
# COMMANDS
# =====================================


def test_valid_on_command_starts_pump(sim):
    sim.clients["samanvay-sim-farm-a"].send_command(on_command())
    node = sim.nodes["farm_a"]
    assert node.pump_on is True
    ack = sim.clients["samanvay-sim-farm-a"].acks("farm_a")[-1]
    AcknowledgementMessage.model_validate(ack)
    assert ack == {
        "v": 1,
        "cmd_id": "c-001",
        "node_id": "farm_a",
        "state": "started",
        "pump_on": True,
        "reason": None,
    }


def test_pump_stops_after_duration(sim, clock):
    client = sim.clients["samanvay-sim-farm-a"]
    client.send_command(on_command(duration_s=10))
    clock.advance(10)
    sim.tick()
    assert sim.nodes["farm_a"].pump_on is False
    assert client.acks("farm_a")[-1]["state"] == "done"
    assert client.acks("farm_a")[-1]["cmd_id"] == "c-001"


def test_off_command_stops_immediately(sim):
    client = sim.clients["samanvay-sim-farm-a"]
    client.send_command(on_command(cmd_id="c-on", duration_s=60))
    client.send_command(on_command(cmd_id="c-off", command="off", duration_s=None))
    assert sim.nodes["farm_a"].pump_on is False
    assert client.acks("farm_a")[-1]["state"] == "done"
    assert client.acks("farm_a")[-1]["cmd_id"] == "c-off"


def test_replacement_on_replaces_deadline(sim, clock):
    client = sim.clients["samanvay-sim-farm-a"]
    client.send_command(on_command(cmd_id="c-1", duration_s=10))
    clock.advance(5)
    client.send_command(on_command(cmd_id="c-2", duration_s=30))
    node = sim.nodes["farm_a"]
    assert node.pump_on is True
    assert node.pump_deadline == clock.now + 30

    clock.advance(6)  # past the first deadline, before the replacement one
    sim.tick()
    assert node.pump_on is True

    clock.advance(24)
    sim.tick()
    assert node.pump_on is False
    assert client.acks("farm_a")[-1]["state"] == "done"
    assert client.acks("farm_a")[-1]["cmd_id"] == "c-2"


def test_duplicate_command_is_not_executed_twice(sim, clock):
    client = sim.clients["samanvay-sim-farm-a"]
    client.send_command(on_command(cmd_id="c-dup", duration_s=10))
    node = sim.nodes["farm_a"]
    deadline = node.pump_deadline

    clock.advance(3)
    client.send_command(on_command(cmd_id="c-dup", duration_s=60))

    assert node.pump_deadline == deadline
    started = [ack for ack in client.acks("farm_a") if ack["state"] == "started"]
    assert len(started) == 2  # original plus republished acknowledgement
    assert all(ack["cmd_id"] == "c-dup" for ack in started)


def test_same_cmd_id_on_another_node_does_not_interfere(sim):
    farm_a = sim.clients["samanvay-sim-farm-a"]
    farm_b = sim.clients["samanvay-sim-farm-b"]
    farm_a.send_command(on_command(cmd_id="c-shared", duration_s=30))
    farm_b.send_command(
        on_command(cmd_id="c-shared", node_id="farm_b", duration_s=30), node_id="farm_b"
    )
    assert sim.nodes["farm_a"].pump_on is True
    assert sim.nodes["farm_b"].pump_on is True
    assert farm_b.acks("farm_b")[-1]["state"] == "started"


@pytest.mark.parametrize(
    "payload,reason",
    [
        (on_command(duration_s=120), "max_duration"),
        (on_command(actuator="valve"), "unknown_actuator"),
        (on_command(duration_s=None), "bad_format"),
        (on_command(duration_s=0), "bad_format"),
        (on_command(v=2), "bad_format"),
    ],
)
def test_invalid_commands_are_rejected(sim, payload, reason):
    client = sim.clients["samanvay-sim-farm-a"]
    client.send_command(payload)
    assert sim.nodes["farm_a"].pump_on is False
    ack = client.acks("farm_a")[-1]
    AcknowledgementMessage.model_validate(ack)
    assert ack["state"] == "rejected"
    assert ack["reason"] == reason


def test_malformed_command_does_not_activate_pump(sim):
    client = sim.clients["samanvay-sim-farm-a"]
    client.send_command("{not json")
    assert sim.nodes["farm_a"].pump_on is False
    assert client.acks("farm_a") == []


# =====================================
# HEARTBEAT WATCHDOG
# =====================================


def test_heartbeat_timeout_stops_pump_and_publishes_expired(sim, clock):
    client = sim.clients["samanvay-sim-farm-a"]
    client.send_command(on_command(cmd_id="c-hb", duration_s=60))
    client.deliver("samanvay/system/heartbeat", json.dumps({"v": 1, "seq": 1}))

    clock.advance(61)
    sim.tick()

    assert sim.nodes["farm_a"].pump_on is False
    ack = client.acks("farm_a")[-1]
    assert ack["state"] == "expired"
    assert ack["cmd_id"] == "c-hb"
    assert ack["pump_on"] is False

    # Telemetry keeps flowing after the timeout.
    before = len(sim.clients["samanvay-sim-reservoir"].telemetry("reservoir"))
    clock.advance(10)
    sim.tick()
    after = len(sim.clients["samanvay-sim-reservoir"].telemetry("reservoir"))
    assert after > before


def test_valid_heartbeat_resets_watchdog(sim, clock):
    client = sim.clients["samanvay-sim-farm-a"]
    node = sim.nodes["farm_a"]
    clock.advance(55)
    client.deliver("samanvay/system/heartbeat", json.dumps({"v": 1, "seq": 2}))
    clock.advance(55)
    sim.tick()
    assert node.heartbeat_expired is False


def test_malformed_heartbeat_does_not_reset_watchdog(sim, clock):
    node = sim.nodes["farm_a"]
    clock.advance(59)
    sim.clients["samanvay-sim-farm-a"].deliver(
        "samanvay/system/heartbeat", json.dumps({"v": 1, "seq": "not-a-number"})
    )
    clock.advance(2)
    sim.tick()
    assert node.heartbeat_expired is True


# =====================================
# SHUTDOWN
# =====================================


def test_graceful_shutdown_publishes_offline_and_stops_pump(sim):
    client = sim.clients["samanvay-sim-farm-a"]
    client.send_command(on_command(cmd_id="c-stop", duration_s=60))
    sim.stop()

    assert sim.nodes["farm_a"].pump_on is False
    offline = client.statuses("farm_a")[-1]
    assert offline == {"v": 1, "state": "offline", "fw": None, "ip": None}
    assert client.messages("samanvay/irrigation/farm_a/status")[-1]["retain"] is True
    assert client.connected is False
    assert client.loop_running is False
    assert sim.clients["samanvay-sim-reservoir"].connected is False


# =====================================
# CONFIGURATION
# =====================================


def test_missing_simulator_password_is_actionable():
    with pytest.raises(SimulatorConfigError) as excinfo:
        SimulatorConfig.from_env({"MQTT_SIM_USER": "sim"}, load_env_file=False)
    message = str(excinfo.value)
    assert "MQTT_SIM_PASSWORD" in message
    assert "core" in message


def test_password_is_not_in_config_repr():
    config = make_config(sim_password="super-secret")
    assert "super-secret" not in repr(config)


def test_farm_node_only_accepts_pump_actuator(sim):
    payload = on_command(actuator="valve")
    sim.clients["samanvay-sim-farm-a"].send_command(payload)
    with pytest.raises(ValidationError):
        AcknowledgementMessage(
            v=1,
            cmd_id="c-x",
            node_id="farm_a",
            state="rejected",
            pump_on=False,
        )
