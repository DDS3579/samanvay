"""S-13 sandbox: fault injection, MQTT topology/isolation and watchdog."""

from __future__ import annotations

import json

import pytest
import yaml

from backend.app.actuation_transport import (
    LiveDispatchDisabledError,
    RealMqttCommandTransport,
    SimMqttCommandTransport,
)
from backend.app.config import ConfigurationError, Settings
from backend.app.schemas import FarmTelemetry, ReservoirTelemetry
from sim.mqtt.live_transport import SimBrokerTransport
from sim.mqtt.sim_broker import SimBrokerConfig, SimBrokerError, validate_sim_broker
from sim.runtime import LoopbackTransport, SimulationRuntime
from sim.scenarios import SCENARIO_DIR, Scenario, ScenarioSettings

HEATWAVE = yaml.safe_load(
    (SCENARIO_DIR / "heatwave.yaml").read_text(encoding="utf-8")
)


def make_scenario(**overrides) -> Scenario:
    data = json.loads(json.dumps(HEATWAVE))
    data.update(overrides)
    return Scenario(ScenarioSettings.model_validate(data))


class FakeClient:
    def __init__(self, client_id: str) -> None:
        self.client_id = client_id
        self.published: list[dict] = []
        self.subscriptions: list[tuple[str, int]] = []
        self.will: tuple[str, str, int, bool] | None = None
        self.connected_to: tuple[str, int] | None = None
        self.loop_running = False
        self.on_connect = None
        self.on_message = None

    def will_set(self, topic, payload=None, qos=0, retain=False):
        if isinstance(payload, (bytes, bytearray)):
            payload = payload.decode()
        self.will = (topic, payload, qos, retain)

    def reconnect_delay_set(self, min_delay=1, max_delay=120):
        return None

    def connect(self, host, port, keepalive=60):
        self.connected_to = (host, port)
        if self.on_connect is not None:
            self.on_connect(self, None, {}, 0, None)

    def loop_start(self):
        self.loop_running = True

    def loop_stop(self):
        self.loop_running = False

    def disconnect(self):
        return None

    def subscribe(self, topic, qos=0):
        self.subscriptions.append((topic, qos))

    def publish(self, topic, payload=None, qos=0, retain=False):
        if isinstance(payload, (bytes, bytearray)):
            payload = payload.decode()
        self.published.append(
            {"topic": topic, "payload": payload, "qos": qos, "retain": retain}
        )


# =====================================
# FAULT INJECTION
# =====================================


def test_dropped_node_and_wifi_flapping_transitions_and_gaps():
    scenario = make_scenario(
        duration_s=600.0,
        faults=[
            {
                "id": "drop",
                "type": "DROPPED_NODE",
                "node_id": "farm_a",
                "start_s": 100.0,
                "duration_s": 100.0,
            },
            {
                "id": "flap",
                "type": "WIFI_FLAPPING",
                "node_id": "farm_b",
                "start_s": 300.0,
                "duration_s": 200.0,
                "params": {
                    "windows": [
                        {"start_s": 300.0, "duration_s": 50.0},
                        {"start_s": 420.0, "duration_s": 40.0},
                    ]
                },
            },
        ],
    )
    events: list[dict] = []
    rt = SimulationRuntime(scenario, speed=1, on_status=events.append)
    rt.start()
    rt.advance_virtual(600)

    farm_a_status = [
        (m["elapsed_s"], json.loads(m["payload"])["state"])
        for m in rt.published
        if m["topic"] == "samanvay/irrigation/farm_a/status"
    ]
    states = [state for _, state in farm_a_status]
    assert states[0] == "online"
    assert "offline" in states and states[-1] == "online"
    offline_at = next(t for t, state in farm_a_status if state == "offline")
    online_again = next(
        t for t, state in farm_a_status if state == "online" and t > offline_at
    )
    assert 100 <= offline_at <= 110
    assert 195 <= online_again <= 210

    farm_a_telemetry = [
        m["elapsed_s"]
        for m in rt.published
        if m["topic"] == "samanvay/irrigation/farm_a/telemetry"
    ]
    assert not any(offline_at + 1 < t < offline_at + 95 for t in farm_a_telemetry)

    farm_b_status = [
        (m["elapsed_s"], json.loads(m["payload"])["state"])
        for m in rt.published
        if m["topic"] == "samanvay/irrigation/farm_b/status"
    ]
    assert sum(1 for _, state in farm_b_status if state == "offline") >= 2
    assert farm_b_status[-1][1] == "online"
    farm_b_telemetry = [
        m["elapsed_s"]
        for m in rt.published
        if m["topic"] == "samanvay/irrigation/farm_b/telemetry"
    ]
    assert not any(302 < t < 348 for t in farm_b_telemetry)
    assert any(t > 500 for t in farm_b_telemetry)

    fault_events = [e for e in events if e.get("event") == "sim_fault"]
    assert any(e.get("transition") == "injected" for e in fault_events)
    assert any(e.get("transition") == "recovered" for e in fault_events)


def test_dropped_node_reboot_resets_sequence_number():
    scenario = make_scenario(
        duration_s=300.0,
        faults=[{
            "id": "drop",
            "type": "DROPPED_NODE",
            "node_id": "farm_a",
            "start_s": 100.0,
            "duration_s": 50.0,
            "params": {"reboot": True},
        }],
    )
    rt = SimulationRuntime(scenario, speed=1)
    rt.start()
    rt.advance_virtual(250)
    seqs = [
        json.loads(m["payload"])["seq"]
        for m in rt.published
        if m["topic"].endswith("/farm_a/telemetry")
    ]
    assert seqs[0] == 0
    assert any(seq == 0 for seq in seqs[1:])  # reboot resets sequence


def test_empty_tank_fault_zeroes_volume_and_reports_empty_distance():
    scenario = make_scenario(
        duration_s=120.0,
        faults=[{
            "id": "empty",
            "type": "EMPTY_TANK",
            "node_id": "reservoir",
            "start_s": 20.0,
            "duration_s": 60.0,
        }],
    )
    rt = SimulationRuntime(scenario, speed=1)
    rt.start()
    rt.advance_virtual(60)
    assert rt.reservoir.tank.volume_l == 0.0
    assert rt.reservoir.tank.level_pct == 0.0
    payloads = [
        ReservoirTelemetry.model_validate_json(m["payload"])
        for m in rt.published
        if m["topic"].endswith("/reservoir/telemetry") and m["elapsed_s"] >= 30
    ]
    assert payloads
    assert all(item.dist_cm is not None and 190 <= item.dist_cm <= 210 for item in payloads)
    assert any(f["type"] == "EMPTY_TANK" for f in rt.status_payload()["fault_timeline"])


def test_pump_not_responding_no_ack_stops_at_start_timeout_only_in_backend():
    scenario = make_scenario(
        duration_s=200.0,
        farms={"farm_a": HEATWAVE["farms"]["farm_a"]},
        active_farms=["farm_a"],
        faults=[{
            "id": "pump",
            "type": "PUMP_NOT_RESPONDING",
            "node_id": "farm_a",
            "start_s": 0.0,
            "duration_s": 100.0,
            "params": {"mode": "no_ack"},
        }],
    )
    rt = SimulationRuntime(scenario, speed=1)
    rt.start()
    rt.advance_virtual(5)
    rt.deliver(
        "samanvay/irrigation/farm_a/cmd",
        '{"v":1,"cmd_id":"c-noack","node_id":"farm_a","actuator":"pump",'
        '"command":"on","duration_s":30}',
    )
    rt.advance_virtual(40)
    acks = [m for m in rt.published if m["topic"].endswith("/farm_a/ack")]
    assert acks == []
    assert rt.farms["farm_a"].pump_on is False
    assert rt.farms["farm_a"].irrigated_litres == 0.0


def test_pump_not_responding_reject_and_no_flow_modes():
    base = {
        "duration_s": 200.0,
        "farms": {"farm_a": HEATWAVE["farms"]["farm_a"]},
        "active_farms": ["farm_a"],
    }
    reject_scenario = make_scenario(
        **base,
        faults=[{
            "id": "pump-reject",
            "type": "PUMP_NOT_RESPONDING",
            "node_id": "farm_a",
            "start_s": 0.0,
            "duration_s": 100.0,
            "params": {"mode": "reject", "reason": "lockout"},
        }],
    )
    rt = SimulationRuntime(reject_scenario, speed=1)
    rt.start()
    rt.deliver(
        "samanvay/irrigation/farm_a/cmd",
        '{"v":1,"cmd_id":"c-rej","node_id":"farm_a","actuator":"pump",'
        '"command":"on","duration_s":30}',
    )
    ack = json.loads([m for m in rt.published if m["topic"].endswith("/ack")][-1]["payload"])
    assert ack["state"] == "rejected"
    assert ack["reason"] == "lockout"
    assert rt.farms["farm_a"].pump_on is False

    no_flow_scenario = make_scenario(
        **base,
        faults=[{
            "id": "pump-noflow",
            "type": "PUMP_NOT_RESPONDING",
            "node_id": "farm_a",
            "start_s": 0.0,
            "duration_s": 100.0,
            "params": {"mode": "no_flow"},
        }],
    )
    rt2 = SimulationRuntime(no_flow_scenario, speed=1)
    rt2.start()
    rt2.deliver(
        "samanvay/irrigation/farm_a/cmd",
        '{"v":1,"cmd_id":"c-noflow","node_id":"farm_a","actuator":"pump",'
        '"command":"on","duration_s":30}',
    )
    ack2 = json.loads([m for m in rt2.published if m["topic"].endswith("/ack")][-1]["payload"])
    assert ack2["state"] == "started"
    before_volume = rt2.reservoir.tank.volume_l
    rt2.advance_virtual(30)
    assert rt2.farms["farm_a"].irrigated_litres == 0.0
    assert rt2.reservoir.tank.pumped_total_l == 0.0
    assert rt2.reservoir.tank.volume_l == before_volume


def test_slow_drift_diverges_from_truth_and_recovers_bias():
    scenario = make_scenario(
        duration_s=500.0,
        farms={"farm_a": HEATWAVE["farms"]["farm_a"]},
        active_farms=["farm_a"],
        faults=[{
            "id": "drift",
            "type": "SLOW_DRIFT",
            "node_id": "farm_a",
            "sensor": "soil_raw",
            "start_s": 0.0,
            "duration_s": 300.0,
            "params": {"rate_pct_per_hour": 12.0},
        }],
    )
    rt = SimulationRuntime(scenario, speed=1)
    rt.start()
    rt.advance_virtual(250)
    farm = rt.farms["farm_a"]
    true_pct = farm.moisture_pct
    drifted_pct = farm.config.sensor.raw_to_moisture(
        farm.sensor.read(true_pct, elapsed_s=250.0, sample_index=0)
    )
    assert drifted_pct - true_pct > 0.5
    assert farm._fault(250.0, "SLOW_DRIFT") is not None
    rt.advance_virtual(100)
    assert farm._fault(400.0, "SLOW_DRIFT") is None


# =====================================
# COMMAND / WATCHDOG / DUPLICATE / CONTRACT
# =====================================


def test_duplicate_command_id_is_idempotent_and_timer_uses_virtual_time():
    scenario = make_scenario(
        duration_s=200.0,
        farms={"farm_a": HEATWAVE["farms"]["farm_a"]},
        active_farms=["farm_a"],
    )
    rt = SimulationRuntime(scenario, speed=60)
    rt.start()
    rt.advance_virtual(5)
    command = (
        '{"v":1,"cmd_id":"c-dup","node_id":"farm_a","actuator":"pump",'
        '"command":"on","duration_s":20}'
    )
    rt.deliver("samanvay/irrigation/farm_a/cmd", command)
    deadline = rt.farms["farm_a"].pump_deadline
    rt.advance_virtual(5)
    rt.deliver("samanvay/irrigation/farm_a/cmd", command)
    assert rt.farms["farm_a"].pump_deadline == deadline
    started = [
        json.loads(m["payload"])
        for m in rt.published
        if m["topic"].endswith("/farm_a/ack")
        and json.loads(m["payload"])["state"] == "started"
    ]
    assert len(started) == 2
    rt.advance_virtual(15)
    assert rt.farms["farm_a"].pump_on is False
    done = [
        json.loads(m["payload"])
        for m in rt.published
        if m["topic"].endswith("/farm_a/ack")
        and json.loads(m["payload"])["state"] == "done"
    ]
    assert len(done) == 1


def test_invalid_commands_are_rejected_by_virtual_node():
    scenario = make_scenario(
        duration_s=100.0,
        farms={"farm_a": HEATWAVE["farms"]["farm_a"]},
        active_farms=["farm_a"],
    )
    rt = SimulationRuntime(scenario, speed=1)
    rt.start()
    cases = [
        ({"duration_s": 120}, "max_duration"),
        ({"actuator": "valve"}, "unknown_actuator"),
        ({"duration_s": None}, "bad_format"),
        ({"duration_s": 0}, "bad_format"),
        ({"v": 2}, "bad_format"),
    ]
    for index, (override, reason) in enumerate(cases):
        payload = {
            "v": 1,
            "cmd_id": f"bad-{index}",
            "node_id": "farm_a",
            "actuator": "pump",
            "command": "on",
            "duration_s": 10,
        }
        payload.update(override)
        rt.deliver("samanvay/irrigation/farm_a/cmd", json.dumps(payload))
        ack = json.loads([m for m in rt.published if m["topic"].endswith("/ack")][-1]["payload"])
        assert ack["state"] == "rejected"
        assert ack["reason"] == reason
    assert rt.farms["farm_a"].pump_on is False
    # OFF stops immediately and acknowledges done.
    rt.deliver(
        "samanvay/irrigation/farm_a/cmd",
        '{"v":1,"cmd_id":"off-1","node_id":"farm_a","actuator":"pump","command":"off"}',
    )
    ack = json.loads([m for m in rt.published if m["topic"].endswith("/ack")][-1]["payload"])
    assert ack["state"] == "done"


def test_watchdog_expires_pump_after_sixty_virtual_seconds_without_heartbeat():
    scenario = make_scenario(
        duration_s=200.0,
        heartbeat_interval_s=1000,
        heartbeat_timeout_s=60,
        farms={"farm_a": HEATWAVE["farms"]["farm_a"]},
        active_farms=["farm_a"],
    )
    rt = SimulationRuntime(scenario, speed=1)
    rt.start()
    rt.deliver(
        "samanvay/irrigation/farm_a/cmd",
        '{"v":1,"cmd_id":"c-hb","node_id":"farm_a","actuator":"pump",'
        '"command":"on","duration_s":60}',
    )
    rt.advance_virtual(65)
    farm = rt.farms["farm_a"]
    assert farm.pump_on is False
    ack = json.loads([m for m in rt.published if m["topic"].endswith("/ack")][-1]["payload"])
    assert ack["state"] == "expired"
    assert ack["cmd_id"] == "c-hb"
    assert ack["pump_on"] is False
    # Sensing continues after the failsafe.
    before = len([m for m in rt.published if m["topic"].endswith("/farm_a/telemetry")])
    rt.advance_virtual(20)
    after = len([m for m in rt.published if m["topic"].endswith("/farm_a/telemetry")])
    assert after > before
    # A valid heartbeat restores normal watchdog monitoring.
    rt.deliver("samanvay/system/heartbeat", '{"v":1,"seq":1}')
    assert farm.heartbeat_expired is False


# =====================================
# MQTT TOPOLOGY AND ISOLATION
# =====================================


def test_sim_broker_transport_topology_last_will_and_subscriptions():
    config = SimBrokerConfig(
        host="127.0.0.1", port=18884, username="sim", password="secret"
    )
    created: dict[str, FakeClient] = {}

    def factory(client_id: str) -> FakeClient:
        client = FakeClient(client_id)
        created[client_id] = client
        return client

    transport = SimBrokerTransport(
        config, ["farm_a", "farm_b"], client_factory=factory
    )
    messages: list[tuple[str, str]] = []
    transport.set_message_handler(lambda topic, payload: messages.append((topic, payload)))
    transport.connect()

    farm_client = created["samanvay-sim-farm-a"]
    reservoir_client = created["samanvay-sim-reservoir"]
    assert farm_client.connected_to == ("127.0.0.1", 18884)
    assert farm_client.will == (
        "samanvay/irrigation/farm_a/status",
        '{"v":1,"state":"offline"}',
        1,
        True,
    )
    assert ("samanvay/system/heartbeat", 0) in farm_client.subscriptions
    assert ("samanvay/irrigation/farm_a/cmd", 1) in farm_client.subscriptions
    assert not any("farm_b/cmd" in topic for topic, _ in farm_client.subscriptions)
    assert reservoir_client.subscriptions == [("samanvay/system/heartbeat", 0)]

    transport.publish(
        "samanvay/irrigation/farm_a/telemetry", '{"v":1}', qos=0, retain=False
    )
    assert farm_client.published[-1]["topic"] == "samanvay/irrigation/farm_a/telemetry"
    # Simulator never publishes heartbeats; the core does.
    count = len(farm_client.published)
    transport.publish("samanvay/system/heartbeat", '{"v":1,"seq":0}')
    assert len(farm_client.published) == count
    with pytest.raises(SimBrokerError):
        transport.publish("other/topic", "{}")

    # Incoming broker messages are handed to the runtime handler.
    from types import SimpleNamespace

    farm_client.on_message(
        farm_client,
        None,
        SimpleNamespace(
            topic="samanvay/irrigation/farm_a/cmd",
            payload=b'{"v":1,"cmd_id":"c"}',
        ),
    )
    assert messages[-1][0] == "samanvay/irrigation/farm_a/cmd"


@pytest.mark.parametrize(
    "host,port",
    [
        ("0.0.0.0", 18884),
        ("192.168.1.20", 18884),
        ("127.0.0.1", 1883),
        ("127.0.0.1", 1885),
        ("localhost", 18884),
    ],
)
def test_sim_broker_validation_rejects_non_simulation_endpoints(host, port):
    with pytest.raises(SimBrokerError):
        validate_sim_broker(host, port)


def test_sim_broker_config_rejects_core_account():
    with pytest.raises(SimBrokerError):
        SimBrokerConfig(host="127.0.0.1", port=18884, username="core", password="x")
    with pytest.raises(SimBrokerError):
        SimBrokerConfig.from_env({"MQTT_SIM_USER": "sim"}, load_env_file=False)
    with pytest.raises(SimBrokerError):
        SimBrokerConfig.from_env(
            {"MQTT_SIM_USER": "sim", "MQTT_SIM_PASSWORD": "x", "MQTT_SIM_PORT": "1883"},
            load_env_file=False,
        )


def test_sim_command_transport_publishes_exact_contract_payload_only():
    config = SimBrokerConfig(
        host="127.0.0.1", port=18884, username="sim", password="secret"
    )
    created: dict[str, FakeClient] = {}

    def factory(client_id: str) -> FakeClient:
        client = FakeClient(client_id)
        created[client_id] = client
        return client

    transport = SimMqttCommandTransport(config, client_factory=factory)
    payload = {
        "v": 1,
        "cmd_id": "cmd-1",
        "node_id": "farm_a",
        "actuator": "pump",
        "command": "on",
        "duration_s": 15,
    }
    result = transport.dispatch(payload)
    assert result.simulated is True
    assert result.transport == "sim_mqtt"
    client = created["samanvay-sim-command"]
    assert client.connected_to == ("127.0.0.1", 18884)
    assert client.published[-1]["topic"] == "samanvay/irrigation/farm_a/cmd"
    assert json.loads(client.published[-1]["payload"]) == payload
    assert client.published[-1]["qos"] == 1
    assert client.published[-1]["retain"] is False
    # Retry uses the same command ID.
    transport.dispatch(payload)
    assert json.loads(client.published[-1]["payload"])["cmd_id"] == "cmd-1"


def test_sim_command_transport_fails_closed_on_production_or_core():
    from types import SimpleNamespace

    bad_host = SimpleNamespace(host="192.168.1.5", port=18884, username="sim")
    with pytest.raises(SimBrokerError):
        SimMqttCommandTransport(bad_host)
    prod_port = SimpleNamespace(host="127.0.0.1", port=1883, username="sim")
    with pytest.raises(SimBrokerError):
        SimMqttCommandTransport(prod_port)
    core_user = SimpleNamespace(host="127.0.0.1", port=18884, username="core")
    with pytest.raises(SimBrokerError):
        SimMqttCommandTransport(core_user)


def test_hardware_mode_transport_is_still_disabled():
    with pytest.raises(LiveDispatchDisabledError):
        RealMqttCommandTransport()


def test_simulation_mode_settings_isolate_database_and_broker():
    env = {
        "MQTT_USER": "core",
        "MQTT_PASSWORD": "core-password",
        "MQTT_SIM_USER": "sim",
        "MQTT_SIM_PASSWORD": "sim-password",
        "SIMULATION_MODE": "true",
        "HARDWARE": "sim",
    }
    settings = Settings.from_env(env, load_env_file=False)
    assert settings.simulation_mode is True
    assert settings.mqtt_host == "127.0.0.1"
    assert settings.mqtt_port == 18884
    assert settings.db_path.as_posix().endswith("data/simulation/samanvay_sim.db")
    assert settings.sim_db_path == settings.db_path
    assert settings.db_path.as_posix().endswith("samanvay.db") is False

    # Hardware deployment keeps its own database and does not enable simulation.
    hardware_env = {
        "MQTT_USER": "core",
        "MQTT_PASSWORD": "core-password",
        "MQTT_PORT": "1883",
        "MQTT_HOST": "127.0.0.1",
    }
    hardware = Settings.from_env(hardware_env, load_env_file=False)
    assert hardware.simulation_mode is False
    assert hardware.mqtt_port == 1883
    assert hardware.db_path.as_posix().endswith("data/samanvay.db")


def test_simulation_mode_refuses_production_database_and_real_hardware():
    base = {
        "MQTT_USER": "core",
        "MQTT_PASSWORD": "core-password",
        "MQTT_SIM_USER": "sim",
        "MQTT_SIM_PASSWORD": "sim-password",
        "SIMULATION_MODE": "true",
    }
    with pytest.raises(ConfigurationError):
        Settings.from_env(
            {**base, "SIM_DB_PATH": "data/samanvay.db"}, load_env_file=False
        )
    with pytest.raises(ConfigurationError):
        Settings.from_env(
            {**base, "DB_PATH": "data/samanvay.db"}, load_env_file=False
        )
    with pytest.raises(ConfigurationError):
        Settings.from_env({**base, "HARDWARE": "real"}, load_env_file=False)
    with pytest.raises(ConfigurationError):
        Settings.from_env(
            {**base, "MQTT_SIM_HOST": "0.0.0.0"}, load_env_file=False
        )
    with pytest.raises(ConfigurationError):
        Settings.from_env(
            {**base, "MQTT_SIM_PORT": "1883"}, load_env_file=False
        )


def test_loopback_runtime_never_publishes_real_hardware_labels():
    rt = SimulationRuntime(make_scenario(duration_s=30.0), speed=1)
    rt.start()
    rt.advance_virtual(15)
    assert all("REAL" not in m["payload"] for m in rt.published)
    assert rt.status_payload()["provenance"] == "SIMULATED"
    assert rt.status_payload()["simulation_only"] is True
    telemetry = [
        FarmTelemetry.model_validate_json(m["payload"])
        for m in rt.published
        if m["topic"].endswith("/farm_a/telemetry")
    ]
    assert telemetry and all(item.v == 1 for item in telemetry)
    assert isinstance(rt.transport, LoopbackTransport)
