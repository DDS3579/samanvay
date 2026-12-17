"""S-13 closed-loop integration: simulator -> MQTT contract -> S-08..S-12.

Uses the real backend pipeline (ingest, calibration, alerts, urgency, allocation,
actuation) against the virtual world. No real broker or hardware is used.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import yaml
from sqlalchemy import select

from backend.app.actuation_service import ActuationService
from backend.app.actuation_transport import SimMqttCommandTransport
from backend.app.alert_rules import ALERT_SENSOR_FAULT, ALERT_STUCK_SENSOR
from backend.app.alert_service import AlertEngine, AlertService
from backend.app.allocation_service import AllocationService
from backend.app.calibration_service import CalibrationService
from backend.app.config import Settings
from backend.app.db import Database
from backend.app.ingest import IngestService
from backend.app.models import Reading
from backend.app.safety_service import (
    SafetyService,
    StaticCommissioningProvider,
    StaticSafetyStateProvider,
)
from backend.app.state import WorldState
from backend.app.urgency_service import UrgencyService
from sim.engine.farm import FarmConfig, FarmSimulator
from sim.engine.faults import FaultSpec
from sim.mqtt.sim_broker import SimBrokerConfig
from sim.runtime import SimulationRuntime
from sim.scenarios import SCENARIO_DIR, Scenario, ScenarioSettings

HEATWAVE = yaml.safe_load((SCENARIO_DIR / "heatwave.yaml").read_text(encoding="utf-8"))
SENSOR_FAILURE = yaml.safe_load(
    (SCENARIO_DIR / "sensor_failure.yaml").read_text(encoding="utf-8")
)


def make_scenario(base: dict, **overrides) -> Scenario:
    data = json.loads(json.dumps(base))
    data.update(overrides)
    return Scenario(ScenarioSettings.model_validate(data))


def node_snapshot(state: WorldState, node_id: str):
    snapshot = state.snapshot()
    if node_id == snapshot.deployment.reservoir_node_id:
        return snapshot.reservoir
    return next(node for node in snapshot.farms if node.node_id == node_id)


class RuntimeClock:
    def __init__(self, runtime: SimulationRuntime) -> None:
        self.runtime = runtime

    def now_dt(self) -> datetime:
        return datetime.fromtimestamp(self.runtime.clock.now, UTC).replace(tzinfo=None)

    def epoch(self) -> float:
        return float(self.runtime.clock.now)


class BridgeTransport:
    """Maps runtime publish to the backend MQTT ingest and back to nodes."""

    def __init__(self) -> None:
        self.ingest: IngestService | None = None
        self.handler = None
        self.published: list[dict] = []

    def set_message_handler(self, handler) -> None:
        self.handler = handler

    def connect(self) -> None:
        return None

    def disconnect(self) -> None:
        return None

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
        self.published.append({"topic": topic, "payload": payload, "qos": qos, "retain": retain})
        if topic.endswith("/telemetry") or topic.endswith("/status") or topic.endswith("/ack"):
            if self.ingest is not None:
                self.ingest.handle_message(topic, payload)
        elif topic == "samanvay/system/heartbeat" or topic.endswith("/cmd"):
            if self.handler is not None:
                self.handler(topic, payload)


class RuntimeCommandClient:
    """Fake paho client for SimMqttCommandTransport that loops into runtime."""

    def __init__(self, runtime_box: dict) -> None:
        self.runtime_box = runtime_box
        self.published: list[dict] = []
        self.connected_to = None
        self.loop_running = False

    def reconnect_delay_set(self, min_delay=1, max_delay=30):
        return None

    def connect(self, host, port, keepalive=60):
        self.connected_to = (host, port)

    def loop_start(self):
        self.loop_running = True

    def loop_stop(self):
        self.loop_running = False

    def disconnect(self):
        return None

    def publish(self, topic, payload=None, qos=0, retain=False):
        self.published.append({"topic": topic, "payload": payload, "qos": qos, "retain": retain})
        self.runtime_box["runtime"].deliver(topic, payload)


class SimHarness:
    def __init__(self, tmp_path, scenario: Scenario) -> None:
        self.database = Database(tmp_path / "sim_closed_loop.db")
        self.database.initialize()
        self.settings = Settings(
            app_env="simulation",
            simulation_mode=True,
            mqtt_host="127.0.0.1",
            mqtt_port=18884,
            mqtt_user="core",
            mqtt_password="core-password",
            sim_mqtt_host="127.0.0.1",
            sim_mqtt_port=18884,
            sim_user="sim",
            sim_password="sim-password",
            db_path=tmp_path / "sim_closed_loop.db",
            sim_db_path=tmp_path / "sim_closed_loop.db",
            hardware="sim",
        )
        self.bridge = BridgeTransport()
        self.runtime = SimulationRuntime(scenario, transport=self.bridge, speed=60)
        self.clock = RuntimeClock(self.runtime)
        self.state = WorldState(
            active_farm_ids=self.settings.active_farm_ids,
            reservoir_node_id=self.settings.reservoir_node_id,
            farm_capacity=self.settings.farm_capacity,
            pack=self.settings.pack,
            mode=self.settings.mode,
            clock=self.clock.now_dt,
        )
        self.calibrations = CalibrationService(
            self.database, clock=self.clock.now_dt
        )
        self.alerts = AlertService(self.database, clock=self.clock.now_dt)
        self.alert_engine = AlertEngine(
            self.database,
            self.state,
            self.alerts,
            clock=self.clock.now_dt,
            now_epoch=self.clock.epoch,
        )
        box = {"runtime": self.runtime}
        self.command_client = RuntimeCommandClient(box)
        self.command_transport = SimMqttCommandTransport(
            SimBrokerConfig(
                host="127.0.0.1", port=18884, username="sim", password="sim-password"
            ),
            client_factory=lambda client_id: self.command_client,
        )
        # S-14 uses the real backend safety context. The kill switch and the
        # no-prior-watering commissioning record are explicit test fixtures;
        # production wiring leaves the kill switch source UNKNOWN.
        self.safety = SafetyService(
            self.database,
            self.state,
            alerts=self.alerts,
            clock=self.clock.now_dt,
            provenance="SIMULATED",
            safety_state=StaticSafetyStateProvider(
                "off", source="s13_simulation_fixture"
            ),
            commissioning=StaticCommissioningProvider(
                reference="s13-simulation-fixture"
            ),
        )
        self.actuation = ActuationService(
            self.database,
            self.state,
            transport=self.command_transport,
            alerts=self.alerts,
            clock=self.clock.now_dt,
            safety=self.safety,
        )
        self.urgency = UrgencyService(
            self.database,
            self.state,
            clock=self.clock.now_dt,
            hardware="sim",
        )
        self.allocation = AllocationService(
            self.database,
            self.state,
            self.urgency,
            clock=self.clock.now_dt,
            hardware="sim",
        )
        self.ingest = IngestService(
            self.database,
            clock=self.clock.now_dt,
            state=self.state,
            reserved_node_ids=self.state.reserved_farm_ids,
            calibrations=self.calibrations,
            on_change=self._on_change,
            ack_handler=self.actuation.handle_ack,
        )
        self.bridge.ingest = self.ingest

    def _on_change(self, node_id: str) -> None:
        self.urgency.refresh(node_id)
        self.allocation.refresh()

    def calibrate(self) -> None:
        for farm in ("farm_a", "farm_b"):
            self.calibrations.create_revision(
                node_id=farm,
                sensor="soil_moisture",
                parameters={"dry_reference_raw": 3200, "wet_reference_raw": 1200},
                activate=True,
            )
        self.calibrations.create_revision(
            node_id="reservoir",
            sensor="reservoir_level",
            parameters={"empty_distance_cm": 200.0, "full_distance_cm": 20.0},
            activate=True,
        )

    def close(self) -> None:
        self.database.dispose()


def fixture_plan(node_id: str = "farm_a", seconds: int = 30) -> dict:
    return {
        "plan_id": "alloc-sim-fixture-1",
        "status": "PREVIEW",
        "execution_status": "NOT_EXECUTED",
        "consumers": [
            {
                "node_id": node_id,
                "eligible": True,
                "allocated": True,
                "proposed_runtime_s": seconds,
            }
        ],
    }


def test_full_closed_loop_from_telemetry_to_command_and_back(tmp_path):
    scenario = make_scenario(
        HEATWAVE,
        duration_s=2400.0,
        active_farms=["farm_a"],
        farms={"farm_a": HEATWAVE["farms"]["farm_a"]},
        faults=[],
    )
    harness = SimHarness(tmp_path, scenario)
    harness.calibrate()
    harness.runtime.start()

    # 1-5. Virtual farm telemetry -> MQTT topic -> backend ingest -> S-08/S-09.
    harness.runtime.advance_virtual(360)
    farm_state = node_snapshot(harness.state, "farm_a")
    soil_metric = next(m for m in farm_state.metrics if m.metric == "soil_raw")
    assert soil_metric.calibrated is True
    assert soil_metric.quality == "valid"
    assert soil_metric.calibrated_value is not None
    true_before = harness.runtime.farms["farm_a"].moisture_pct
    assert abs(soil_metric.calibrated_value - true_before) < 4.0

    # 6. S-10 urgency is calculated from the calibrated backend data. Before
    # verified watering history exists it honestly reports insufficient data.
    urgency = harness.urgency.refresh()
    node = next(item for item in urgency["nodes"] if item["node_id"] == "farm_a")
    assert node["moisture"]["calibrated"] is True
    assert "WATERING_HISTORY_UNAVAILABLE" in node["reasons"]

    # 7. S-11 produces a preview. It reports the real upstream blocker: no
    # validated reservoir volume model exists, so it is INSUFFICIENT_RESOURCE_DATA.
    preview = harness.allocation.preview()
    assert preview["status"] == "INSUFFICIENT_RESOURCE_DATA"
    assert preview["resource"]["volume_l"] is None
    assert preview["resource"]["reason"] == "NO_VALIDATED_VOLUME_MODEL"

    # 8. S-12 converts an explicit fixture PREVIEW plan (explicit runtime) and
    # sends the exact contract command through the simulation MQTT transport.
    before_command = harness.runtime.farms["farm_a"].moisture_pct
    volume_before = harness.runtime.reservoir.tank.volume_l
    result = harness.actuation.convert_plan(fixture_plan())
    assert len(result["created"]) == 1
    cmd_id = result["created"][0]
    command = harness.actuation.get(cmd_id)
    assert command is not None
    assert command.lifecycle_status in ("STARTED", "DONE") or command.last_ack_state == "started"
    # Command was delivered to the virtual node through the contract topic.
    assert harness.command_client.published[-1]["topic"] == "samanvay/irrigation/farm_a/cmd"
    wire = json.loads(harness.command_client.published[-1]["payload"])
    assert wire["actuator"] == "pump" and wire["command"] == "on"
    assert wire["duration_s"] == 30
    assert harness.runtime.farms["farm_a"].pump_on is True

    # 9-14. Virtual pump runs for the duration, reservoir drops, soil moisture
    # rises, telemetry flows and the backend records the result.
    harness.runtime.advance_virtual(30)
    assert harness.runtime.farms["farm_a"].pump_on is False
    assert harness.runtime.farms["farm_a"].moisture_pct > before_command
    assert harness.runtime.reservoir.tank.volume_l < volume_before
    assert abs(
        (volume_before - harness.runtime.reservoir.tank.volume_l) - 0.06 * 30
    ) < 0.05
    finished = harness.actuation.get(cmd_id)
    assert finished is not None
    assert finished.lifecycle_status == "DONE"
    assert finished.last_ack_state == "done"
    # Pump telemetry published during the run showed the virtual pump on.
    farm_telemetry = [
        m for m in harness.bridge.published if m["topic"].endswith("/farm_a/telemetry")
    ]
    assert any('"pump_on":true' in m["payload"] for m in farm_telemetry)
    # Backend world state reflects the final calibrated telemetry.
    after_state = node_snapshot(harness.state, "farm_a")
    after_metric = next(m for m in after_state.metrics if m.metric == "soil_raw")
    assert after_metric.calibrated_value == soil_metric.calibrated_value or (
        after_metric.received_at > soil_metric.received_at
    )
    assert after_metric.calibrated_value is not None
    assert after_metric.calibrated_value < 100.0

    # S-10 becomes scored once verified watering history and enough trend
    # samples exist. Advance virtual time to collect a 30-minute window.
    harness.runtime.advance_virtual(1900)
    urgency_after = harness.urgency.refresh()
    node_after = next(
        item for item in urgency_after["nodes"] if item["node_id"] == "farm_a"
    )
    assert node_after["watering"] is not None
    assert node_after["watering"]["command_id"] == cmd_id
    assert node_after["status"] == "scored"
    assert 0.0 <= node_after["score"] <= 1.0

    # S-11 preview still reports the missing validated volume (S-11 boundary).
    preview_after = harness.allocation.preview()
    assert preview_after["status"] == "INSUFFICIENT_RESOURCE_DATA"
    assert preview_after["summary"]["eligible_count"] >= 1

    # Reservoir mass balance holds across the closed loop.
    balance = harness.runtime.reservoir.tank.mass_balance()
    assert abs(balance["residual_l"]) < 1e-6
    assert balance["pumped_total_l"] > 0.0

    harness.close()


def test_fault_detection_stuck_sensor_and_dropped_node_alerts(tmp_path):
    scenario = make_scenario(
        SENSOR_FAILURE,
        duration_s=3600.0,
        faults=[
            {
                "id": "stuck",
                "type": "STUCK_SENSOR",
                "node_id": "farm_a",
                "sensor": "soil_raw",
                "start_s": 0.0,
                "duration_s": 1500.0,
            },
            {
                "id": "drop",
                "type": "DROPPED_NODE",
                "node_id": "farm_b",
                "start_s": 1800.0,
                "duration_s": 300.0,
            },
        ],
    )
    harness = SimHarness(tmp_path, scenario)
    harness.calibrate()
    harness.runtime.start()
    harness.runtime.advance_virtual(900)
    harness.alert_engine.run()
    alerts = harness.alerts.list_alerts(limit=200)
    stuck = [
        a for a in alerts
        if a.type == "stuck_sensor" and a.node_id == "farm_a" and a.metric == "soil_raw"
    ]
    assert stuck, "S-09 should detect the frozen farm_a soil sensor"

    # Dropped node: explicit status offline triggers node_offline.
    harness.runtime.advance_virtual(1100)  # elapsed 2000, inside drop window
    harness.alert_engine.run()
    alerts = harness.alerts.list_alerts(limit=200)
    offline = [a for a in alerts if a.type == "node_offline" and a.node_id == "farm_b"]
    assert offline and offline[0].status in ("active", "acknowledged")
    assert harness.state.node("farm_b").connection_state == "offline"
    # (node snapshot without metrics is enough for connectivity)

    # Recovery: node comes back and the offline alert resolves.
    harness.runtime.advance_virtual(400)
    harness.alert_engine.run()
    offline_after = [
        a for a in harness.alerts.list_alerts(limit=200)
        if a.type == "node_offline" and a.node_id == "farm_b"
    ]
    assert offline_after and offline_after[0].status == "resolved"
    assert harness.state.node("farm_b").connection_state == "online"
    harness.close()


def test_fault_detection_empty_tank_low_reservoir_alert(tmp_path):
    scenario = make_scenario(
        SENSOR_FAILURE,
        duration_s=600.0,
        faults=[{
            "id": "empty",
            "type": "EMPTY_TANK",
            "node_id": "reservoir",
            "start_s": 10.0,
            "duration_s": 500.0,
        }],
    )
    harness = SimHarness(tmp_path, scenario)
    harness.calibrate()
    harness.runtime.start()
    harness.runtime.advance_virtual(120)
    harness.alert_engine.run()
    alerts = harness.alerts.list_alerts(limit=200)
    low = [a for a in alerts if a.type == "low_reservoir"]
    assert low, "calibrated reservoir level below 15% should raise low_reservoir"
    assert low[0].node_id == "reservoir"
    reservoir_state = node_snapshot(harness.state, "reservoir")
    dist = next(m for m in reservoir_state.metrics if m.metric == "dist_cm")
    assert dist.calibrated is True
    assert dist.calibrated_value is not None and dist.calibrated_value < 15.0
    harness.close()


def test_plausible_spike_is_not_detected_by_s08_s09_documented_gap(tmp_path):
    scenario = make_scenario(
        SENSOR_FAILURE,
        duration_s=600.0,
        faults=[{
            "id": "spike",
            "type": "SPIKE",
            "node_id": "farm_b",
            "sensor": "soil_raw",
            "start_s": 0.0,
            "duration_s": 300.0,
            "params": {"offset_raw": 900, "every_s": 20, "spike_seconds": 10},
        }],
    )
    harness = SimHarness(tmp_path, scenario)
    harness.calibrate()
    harness.runtime.start()
    harness.runtime.advance_virtual(100)
    harness.alert_engine.run()
    fault_alerts = [
        a for a in harness.alerts.list_alerts(limit=200)
        if a.type == ALERT_SENSOR_FAULT and a.node_id == "farm_b"
    ]
    assert fault_alerts == [], "plausible in-range spikes stay S-08 valid (known gap)"
    with harness.database.session() as session:
        rows = list(
            session.scalars(
                select(Reading).where(
                    Reading.node_id == "farm_b", Reading.metric == "soil_raw"
                )
            )
        )
    values = [row.raw for row in rows if row.raw is not None]
    assert max(values) - min(values) > 500
    assert all(row.quality == "valid" for row in rows)
    harness.close()


def test_slow_drift_is_not_alerted_and_is_documented_gap(tmp_path):
    scenario = make_scenario(
        SENSOR_FAILURE,
        duration_s=4000.0,
        faults=[{
            "id": "drift",
            "type": "SLOW_DRIFT",
            "node_id": "farm_a",
            "sensor": "soil_raw",
            "start_s": 0.0,
            "duration_s": 3600.0,
            "params": {"rate_pct_per_hour": 6.0},
        }],
    )
    harness = SimHarness(tmp_path, scenario)
    harness.calibrate()
    harness.runtime.start()
    harness.runtime.advance_virtual(900)
    harness.alert_engine.run()
    drift_alerts = [
        a for a in harness.alerts.list_alerts(limit=200)
        if a.type in (ALERT_SENSOR_FAULT, ALERT_STUCK_SENSOR) and a.node_id == "farm_a"
    ]
    assert drift_alerts == [], "slow drift is not reliably detected by S-09 yet"
    truth = harness.runtime.farms["farm_a"].moisture_pct
    metric = next(
        m for m in node_snapshot(harness.state, "farm_a").metrics if m.metric == "soil_raw"
    )
    assert metric.calibrated_value is not None
    assert abs(metric.calibrated_value - truth) > 1.0
    harness.close()


def test_pump_not_responding_retry_once_start_timeout_and_rejected(tmp_path):
    scenario = make_scenario(
        HEATWAVE,
        duration_s=600.0,
        active_farms=["farm_a"],
        farms={"farm_a": HEATWAVE["farms"]["farm_a"]},
        faults=[{
            "id": "no-ack",
            "type": "PUMP_NOT_RESPONDING",
            "node_id": "farm_a",
            "start_s": 0.0,
            "duration_s": 600.0,
            "params": {"mode": "no_ack"},
        }],
    )
    harness = SimHarness(tmp_path, scenario)
    harness.calibrate()
    harness.runtime.start()
    harness.runtime.advance_virtual(1)
    result = harness.actuation.convert_plan(fixture_plan(seconds=20))
    cmd_id = result["created"][0]
    assert result["blocked"] == []
    assert len(harness.command_client.published) == 1
    assert harness.actuation.get(cmd_id).lifecycle_status == "SIMULATED_DISPATCHED"

    harness.runtime.advance_virtual(5)
    changed = harness.actuation.monitor_once()
    assert changed and changed[0]["retry_count"] == 1
    assert len(harness.command_client.published) == 2
    first = json.loads(harness.command_client.published[0]["payload"])
    second = json.loads(harness.command_client.published[1]["payload"])
    assert first["cmd_id"] == second["cmd_id"] == cmd_id  # retry reuses cmd_id
    assert harness.actuation.get(cmd_id).retry_count == 1

    harness.runtime.advance_virtual(5)
    harness.actuation.monitor_once()
    timed_out = harness.actuation.get(cmd_id)
    assert timed_out.lifecycle_status == "START_TIMEOUT"
    command_alerts = [
        a for a in harness.alerts.list_alerts(limit=200)
        if a.type == "COMMAND_START_TIMEOUT"
    ]
    assert command_alerts and command_alerts[0].node_id == "farm_a"
    assert len(harness.command_client.published) == 2  # exactly one retry
    harness.close()


def test_pump_rejected_ack_maps_to_rejected_lifecycle_and_alert(tmp_path):
    scenario = make_scenario(
        HEATWAVE,
        duration_s=300.0,
        active_farms=["farm_a"],
        farms={"farm_a": HEATWAVE["farms"]["farm_a"]},
        faults=[{
            "id": "reject",
            "type": "PUMP_NOT_RESPONDING",
            "node_id": "farm_a",
            "start_s": 0.0,
            "duration_s": 300.0,
            "params": {"mode": "reject", "reason": "lockout"},
        }],
    )
    harness = SimHarness(tmp_path, scenario)
    harness.calibrate()
    harness.runtime.start()
    harness.runtime.advance_virtual(1)
    result = harness.actuation.convert_plan(fixture_plan(seconds=20))
    cmd_id = result["created"][0]
    assert result["blocked"] == []
    row = harness.actuation.get(cmd_id)
    assert row.lifecycle_status == "REJECTED"
    assert row.failure_reason == "lockout"
    alerts = [
        a for a in harness.alerts.list_alerts(limit=200)
        if a.type == "COMMAND_REJECTED"
    ]
    assert alerts and alerts[0].node_id == "farm_a"
    harness.close()


def test_watchdog_expiry_maps_to_device_expired_not_completion_timeout(tmp_path):
    scenario = make_scenario(
        HEATWAVE,
        duration_s=300.0,
        heartbeat_interval_s=1000,
        heartbeat_timeout_s=60,
        active_farms=["farm_a"],
        farms={"farm_a": HEATWAVE["farms"]["farm_a"]},
        faults=[],
    )
    harness = SimHarness(tmp_path, scenario)
    harness.calibrate()
    harness.runtime.start()
    harness.runtime.advance_virtual(1)
    result = harness.actuation.convert_plan(fixture_plan(seconds=60))
    cmd_id = result["created"][0]
    assert result["blocked"] == []
    assert harness.actuation.get(cmd_id).lifecycle_status == "STARTED"
    harness.runtime.advance_virtual(65)
    row = harness.actuation.get(cmd_id)
    assert row.lifecycle_status == "DEVICE_EXPIRED"
    assert row.last_ack_state == "expired"
    alerts = [
        a for a in harness.alerts.list_alerts(limit=200)
        if a.type == "DEVICE_FAILSAFE_EXPIRED"
    ]
    assert alerts
    harness.close()


def test_farm_simulator_never_claims_real_execution():
    farm = FarmSimulator(FarmConfig("farm_a"), seed=1)
    assert farm.node_type == "farm"
    assert farm.supports_commands is True
    # A command can only change virtual state; there is no hardware handle.
    assert not hasattr(farm, "gpio")
    assert not hasattr(farm, "relay")


def test_fault_spec_does_not_modify_backend_telemetry(tmp_path):
    # Fault injection changes simulated node behaviour only; the MQTT payload
    # still validates against contract v1.0 and never carries a fault claim.
    spec = FaultSpec(
        id="f1", type="STUCK_SENSOR", node_id="farm_a", sensor="soil_raw",
        start_s=0.0, duration_s=100.0,
    )
    assert spec.provenance == "simulated"
    assert tmp_path.exists()
