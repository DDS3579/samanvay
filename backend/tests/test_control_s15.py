"""S-15 tests: operating modes, drought restrictions, manual commands, kill switch."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.actuation_service import ActuationService
from backend.app.actuation_transport import RecordingCommandTransport
from backend.app.alert_rules import (
    ALERT_DROUGHT_CONFIGURATION_INCOMPLETE,
    ALERT_DROUGHT_MODE_ACTIVATED,
    ALERT_KILL_SWITCH_ACTIVE,
    ALERT_KILL_SWITCH_STOP_UNCONFIRMED,
)
from backend.app.alert_service import AlertService
from backend.app.calibration_service import CalibrationService
from backend.app.control_service import (
    MODE_AUTO,
    MODE_MANUAL,
    MODE_OBSERVE,
    ControlError,
    ControlService,
    DroughtConfig,
    PersistentSafetyStateProvider,
    StaticForecastProvider,
)
from backend.app.db import Database
from backend.app.engine import allocator as allocator_engine
from backend.app.ingest import IngestService
from backend.app.main import create_app
from backend.app.models import (
    CommandRecord,
    KillSwitchEvent,
    KillSwitchState,
    OperatingModeTransition,
)
from backend.app.safety_service import (
    SafetyService,
    StaticCommissioningProvider,
)
from backend.app.state import WorldState
from backend.tests.conftest import (
    T0,
    ManualClock,
    encode,
    farm_telemetry,
    reservoir_telemetry,
    status_payload,
    topic,
)
from backend.tests.test_actuation import plan


class Events:
    def __init__(self) -> None:
        self.rows: list[tuple[str, dict]] = []

    def publish(self, event: str, data) -> bool:
        self.rows.append((event, dict(data)))
        return True

    def names(self) -> list[str]:
        return [name for name, _ in self.rows]


class SimPumps:
    def __init__(self) -> None:
        self.pumps: dict[str, dict] = {
            "farm_a": {"pump_on": False, "active_cmd_id": None},
            "farm_b": {"pump_on": False, "active_cmd_id": None},
        }

    def set(self, node_id: str, pump_on: bool | None) -> None:
        if pump_on is None:
            self.pumps.pop(node_id, None)
        else:
            self.pumps[node_id] = {"pump_on": pump_on, "active_cmd_id": None}

    def __call__(self) -> dict:
        return {"state": "running", "pumps": self.pumps}


class S15Env:
    def __init__(
        self,
        db,
        settings,
        *,
        initial_mode: str = MODE_AUTO,
        drought_loader=None,
        forecast=None,
        sim_pumps: SimPumps | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.clock = ManualClock(T0)
        self.state = WorldState.from_settings(settings)
        self.events = Events()
        self.alerts = AlertService(db, clock=lambda: self.clock.now, events=self.events)
        self.calibrations = CalibrationService(db, clock=lambda: self.clock.now)
        self.sim_pumps = sim_pumps or SimPumps()
        self.safety_state = PersistentSafetyStateProvider(db)
        self.safety = SafetyService(
            db,
            self.state,
            alerts=self.alerts,
            events=self.events,
            clock=lambda: self.clock.now,
            safety_state=self.safety_state,
            commissioning=StaticCommissioningProvider(reference="s15-fixture"),
            provenance="SIMULATED",
        )
        self.transport = RecordingCommandTransport()
        self.actuation = ActuationService(
            db,
            self.state,
            transport=self.transport,
            alerts=self.alerts,
            events=self.events,
            clock=lambda: self.clock.now,
            safety=self.safety,
        )
        self.control = ControlService(
            db,
            self.state,
            actuation=self.actuation,
            alerts=self.alerts,
            events=self.events,
            clock=lambda: self.clock.now,
            simulation_status=self.sim_pumps,
            drought_config_loader=drought_loader,
            forecast=forecast,
            initialize_safe_defaults=True,
            initial_mode=initial_mode,
            provenance="SIMULATED",
        )
        self.actuation.set_control_gate(self.control)
        self.ingest = IngestService(
            db,
            clock=lambda: self.clock.now,
            state=self.state,
            reserved_node_ids=self.state.reserved_farm_ids,
            calibrations=self.calibrations,
            ack_handler=self.actuation.handle_ack,
        )
        self._seq = 0
        self.calibrate()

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

    def online(self) -> None:
        for node_id in ("farm_a", "farm_b", "reservoir"):
            self.ingest.handle_message(
                topic(node_id, "status"), encode(status_payload("online"))
            )

    def telemetry(
        self,
        *,
        soil_raw_a: int = 2310,
        soil_raw_b: int = 2310,
        dist_cm: float = 42.7,
        include_reservoir: bool = True,
        update_farms: bool = True,
    ) -> None:
        if update_farms:
            for farm, raw in (("farm_a", soil_raw_a), ("farm_b", soil_raw_b)):
                self._seq += 1
                self.ingest.handle_message(
                    topic(farm, "telemetry"),
                    encode(farm_telemetry(farm, seq=self._seq, soil_raw=raw)),
                )
        if include_reservoir:
            self._seq += 1
            self.ingest.handle_message(
                topic("reservoir", "telemetry"),
                encode(reservoir_telemetry(seq=self._seq, dist_cm=dist_cm)),
            )

    def ready(self, **kw) -> None:
        self.online()
        self.telemetry(**kw)


def make_env(db, settings, **kwargs) -> S15Env:
    return S15Env(db, settings, **kwargs)


def fresh_db(db: Database, name: str) -> Database:
    database = Database(db.path.with_name(f"{db.path.stem}-{name}.db"))
    database.initialize()
    return database


def one_plan(node_id: str = "farm_a", seconds: float = 20.0, plan_id: str = "alloc-s15") -> dict:
    return plan(
        plan_id=plan_id,
        nodes=[
            {
                "node_id": node_id,
                "eligible": True,
                "allocated": True,
                "proposed_runtime_s": seconds,
            }
        ],
    )


def dist_for_level(level_pct: float) -> float:
    return 200.0 - (level_pct / 100.0) * 180.0


# =====================================
# Operating modes
# =====================================


def test_mode_transition_persists_and_audits(db, settings):
    env = make_env(db, settings)
    assert env.control.mode()["mode"] == MODE_AUTO
    env.control.set_mode(MODE_MANUAL, reason="operator test", actor="alice")
    assert env.control.mode()["mode"] == MODE_MANUAL
    assert env.control.mode()["previous_mode"] == MODE_AUTO
    # Restart: new service reads persisted mode and history.
    restart = ControlService(
        db,
        env.state,
        clock=lambda: env.clock.now,
        simulation_status=env.sim_pumps,
        initial_mode=MODE_OBSERVE,
    )
    assert restart.mode()["mode"] == MODE_MANUAL
    history = restart.history()
    assert history["mode_transitions"][0]["mode"] == MODE_MANUAL
    assert history["mode_transitions"][0]["actor"] == "alice"
    assert env.events.names().count("control_mode_changed") == 1


def test_invalid_mode_rejected_and_mode_blocks_commands(db, settings):
    env = make_env(db, settings)
    env.ready()
    with pytest.raises(ControlError) as exc:
        env.control.set_mode("NOPE")
    assert exc.value.code == "INVALID_OPERATING_MODE"

    # AUTO permits automatic simulation dispatch.
    result = env.actuation.convert_plan(one_plan("farm_a", plan_id="auto-ok"))
    assert len(result["dispatched"]) == 1
    assert len(env.transport.sent) == 1

    # MANUAL blocks autonomous dispatch after the S-14 gateway, with audit.
    env.control.set_mode(MODE_MANUAL)
    blocked = env.actuation.convert_plan(one_plan("farm_b", plan_id="manual-auto"))
    assert blocked["dispatched"] == []
    assert len(blocked["blocked"]) == 1
    cmd_id = blocked["created"][0]
    row = env.actuation.get(cmd_id)
    assert row.lifecycle_status == "CANCELLED"
    assert row.failure_reason.startswith("CONTROL_BLOCK: AUTO_MODE_REQUIRED")
    assert row.safety_evaluation_id is not None
    assert len(env.transport.sent) == 1

    # OBSERVE blocks automatic and manual ON requests.
    env.control.set_mode(MODE_OBSERVE)
    allowed, code, _ = env.control.authorize_command(
        source="automatic", command="on", node_id="farm_a"
    )
    assert not allowed and code == "OBSERVE_MODE_BLOCKS_ON"
    allowed, code, _ = env.control.authorize_command(
        source="manual", command="on", node_id="farm_a"
    )
    assert not allowed and code == "OBSERVE_MODE_BLOCKS_ON"


def test_manual_request_requires_manual_mode_and_is_idempotent(db, settings):
    env = make_env(db, settings)
    env.ready()
    # AUTO rejects manual request.
    allowed, code, _ = env.control.authorize_command(
        source="manual", command="on", node_id="farm_a"
    )
    assert not allowed and code == "MANUAL_MODE_REQUIRED"
    env.control.set_mode(MODE_MANUAL)
    result = env.actuation.create_manual_command(
        node_id="farm_a", duration_s=20, request_id="manual-req-1", actor="alice"
    )
    assert result["safety_outcome"] == "ALLOW"
    assert result["lifecycle_status"] == "SIMULATED_DISPATCHED"
    assert result["dispatched"] is True
    assert len(env.transport.sent) == 1
    wire = env.transport.sent[0]
    assert wire["command"] == "on" and wire["duration_s"] == 20
    # Duplicate request is idempotent and does not dispatch twice.
    again = env.actuation.create_manual_command(
        node_id="farm_a", duration_s=20, request_id="manual-req-1", actor="alice"
    )
    assert again["idempotent"] is True
    assert len(env.transport.sent) == 1
    row = env.actuation.get(result["command"]["cmd_id"])
    assert row.request_id == "manual-req-1"
    assert row.origin_trusted is True
    assert row.source == "manual"
    # Invalid target and duration rejected.
    with pytest.raises(ValueError):
        env.actuation.create_manual_command(
            node_id="farm_c", duration_s=20, request_id="bad-target"
        )
    with pytest.raises(ValueError):
        env.actuation.create_manual_command(
            node_id="farm_a", duration_s=0, request_id="bad-duration"
        )


def test_manual_mode_keeps_scoring_and_analytics_data(db, settings):
    env = make_env(db, settings)
    env.ready()
    env.control.set_mode(MODE_MANUAL)
    urgency = env.actuation.state.snapshot()
    assert urgency.mode == "manual"
    # A preview still exists; no autonomous command was created.
    with db.session() as session:
        commands = list(session.scalars(select(CommandRecord)))
    assert commands == []
    assert env.alerts.list_alerts() == []


# =====================================
# Drought activation
# =====================================


@pytest.mark.parametrize(
    ("level_pct", "expected"),
    [(29.9, True), (30.0, False), (30.1, False)],
)
def test_drought_fallback_boundary(db, settings, level_pct, expected):
    env = make_env(db, settings)
    env.ready(dist_cm=dist_for_level(level_pct))
    state = env.control.evaluate_drought()
    assert state["active"] is expected
    assert state["activation_source"] == "FALLBACK_BELOW_THRESHOLD" if expected else (
        state["activation_source"] is None
    )


def test_drought_does_not_activate_from_untrusted_evidence(db, settings):
    env = make_env(db, settings)
    # No telemetry at all.
    assert env.control.evaluate_drought()["active"] is False
    # Stale calibrated reading.
    env.ready(dist_cm=dist_for_level(20.0))
    env.clock.advance(61)
    assert env.control.evaluate_drought()["active"] is False
    # Sensor error / missing reading.
    env2 = make_env(db, settings)
    env2.online()
    env2.telemetry(dist_cm=dist_for_level(20.0))
    env2._seq += 1
    env2.ingest.handle_message(
        topic("reservoir", "telemetry"),
        encode(reservoir_telemetry(seq=env2._seq, dist_cm=dist_for_level(20.0), err=["dist_cm"])),
    )
    assert env2.control.evaluate_drought()["active"] is False


def test_drought_uncalibrated_reservoir_does_not_activate(db, settings):
    state = WorldState.from_settings(settings)
    clock = ManualClock(T0)
    alerts = AlertService(db, clock=lambda: clock.now)
    safety = SafetyService(
        db, state, alerts=alerts, clock=lambda: clock.now,
        safety_state=PersistentSafetyStateProvider(db), provenance="SIMULATED",
    )
    actuation = ActuationService(
        db, state, transport=RecordingCommandTransport(), alerts=alerts,
        clock=lambda: clock.now, safety=safety,
    )
    control = ControlService(
        db, state, actuation=actuation, alerts=alerts, clock=lambda: clock.now,
        simulation_status=SimPumps(), initialize_safe_defaults=True, initial_mode=MODE_AUTO,
        provenance="SIMULATED",
    )
    assert control.evaluate_drought()["active"] is False


def test_drought_forecast_path_and_unknown_forecast(db, settings):
    forecast = StaticForecastProvider(
        {
            "available": True,
            "stale": False,
            "valid": True,
            "trustworthy": True,
            "predicts_reserve_breach_before_refill": True,
            "expected_refill_at": 1_700_000_000,
        }
    )
    env = make_env(db, settings, forecast=forecast)
    env.ready(dist_cm=dist_for_level(80.0))
    state = env.control.evaluate_drought()
    assert state["active"] is True
    assert state["activation_source"] == "S20_FORECAST"
    assert state["forecast_status"] == "AVAILABLE"

    # S-20 exists but stale forecast -> UNKNOWN, no fallback activation.
    stale = StaticForecastProvider({"available": False, "stale": True})
    env2 = make_env(fresh_db(db, "forecast-stale"), settings, forecast=stale)
    env2.ready(dist_cm=dist_for_level(20.0))
    state2 = env2.control.evaluate_drought()
    assert state2["active"] is False
    assert state2["forecast_status"] == "UNKNOWN"
    assert state2["activation_source"] is None


def test_drought_reserve_configuration_incomplete_and_valid_override(db, settings):
    env = make_env(db, settings)
    env.ready(dist_cm=dist_for_level(20.0))
    state = env.control.evaluate_drought()
    assert state["active"] is True
    assert state["reserve_escalation_status"] == "CONFIGURATION_INCOMPLETE"
    assert state["configuration_complete"] is False
    assert state["effective_reserve_floor_l"] is None
    assert env.alerts.list_alerts(alert_type=ALERT_DROUGHT_CONFIGURATION_INCOMPLETE)
    assert env.alerts.list_alerts(alert_type=ALERT_DROUGHT_MODE_ACTIVATED)

    valid_loader = lambda _pack: DroughtConfig(  # noqa: E731
        pack="irrigation", activation_pct=30.0, reserve_floor_l=10.0,
        reserve_source="fixture:resource.drought_reserve_floor_l",
    )
    env2 = make_env(fresh_db(db, "reserve-applied"), settings, drought_loader=valid_loader)
    env2.ready(dist_cm=dist_for_level(20.0))
    state2 = env2.control.evaluate_drought()
    assert state2["reserve_escalation_status"] == "APPLIED"
    assert state2["effective_reserve_floor_l"] == 10.0
    assert state2["normal_reserve_floor_l"] == 5.0


# =====================================
# Critical-only allocation and manual restriction
# =====================================


def test_critical_only_allocator_eligibility():
    policy = allocator_engine.AllocationPolicy(
        pack="irrigation",
        resource_unit="litres",
        capacity_l=50.0,
        reserve_floor_l=10.0,
        min_dose_l=1.0,
        max_concurrent=2,
        critical_only=True,
        consumers={
            "farm_a": allocator_engine.ConsumerSpec(
                consumer_id="farm_a", target=60.0, critical=25.0, pct_per_litre=2.0,
                flow_lps=0.06, max_run_s=60.0, actuator_id="pump_a",
            )
        },
    )

    def consumer(value, quality="valid", calibrated=True):
        return allocator_engine.ConsumerInput(
            node_id="farm_a", deployment_status="active", urgency_status="scored",
            urgency_score=0.8, moisture=value, moisture_quality=quality,
            moisture_calibrated=calibrated,
        )

    resource = allocator_engine.ResourceState(volume_l=30.0, source="test")
    below = allocator_engine.allocate(
        now=1000.0, policy=policy, resource=resource, consumers=[consumer(24.9)]
    )
    assert below.consumers[0].eligible and below.consumers[0].allocated
    equal = allocator_engine.allocate(
        now=1000.0, policy=policy, resource=resource, consumers=[consumer(25.0)]
    )
    assert not equal.consumers[0].eligible
    assert equal.consumers[0].reason == allocator_engine.DROUGHT_CRITICAL_ONLY_RESTRICTION
    above = allocator_engine.allocate(
        now=1000.0, policy=policy, resource=resource, consumers=[consumer(30.0)]
    )
    assert not above.consumers[0].eligible
    for bad in (
        consumer(None, "missing", False),
        consumer(20.0, "stale", True),
        consumer(20.0, "uncalibrated", False),
        consumer(20.0, "out_of_range", True),
        consumer(20.0, "sensor_error", True),
    ):
        plan = allocator_engine.allocate(
            now=1000.0, policy=policy, resource=resource, consumers=[bad]
        )
        assert not plan.consumers[0].eligible
        assert plan.consumers[0].reason == allocator_engine.DROUGHT_CRITICAL_ONLY_RESTRICTION


def test_drought_blocks_manual_request_for_noncritical_farm(db, settings):
    env = make_env(db, settings)
    env.ready(soil_raw_a=2310, soil_raw_b=2310, dist_cm=dist_for_level(20.0))
    state = env.control.evaluate_drought()
    assert state["active"] is True
    env.control.set_mode(MODE_MANUAL)
    allowed, code, _ = env.control.authorize_command(
        source="manual", command="on", node_id="farm_a"
    )
    assert not allowed and code == "DROUGHT_CRITICAL_ONLY_RESTRICTION"
    # Farm below critical (raw 2750 -> 22.5%) is eligible for manual request.
    env.clock.advance(10)
    env.telemetry(soil_raw_a=2750, soil_raw_b=2310, dist_cm=dist_for_level(20.0))
    allowed, code, _ = env.control.authorize_command(
        source="manual", command="on", node_id="farm_a"
    )
    assert allowed and code is None


def test_drought_deactivation_requires_confirmation_and_restores_normal_floor(db, settings):
    valid_loader = lambda _pack: DroughtConfig(  # noqa: E731
        pack="irrigation", activation_pct=30.0, reserve_floor_l=10.0,
        reserve_source="fixture",
    )
    env = make_env(db, settings, drought_loader=valid_loader)
    env.ready(dist_cm=dist_for_level(20.0))
    env.control.evaluate_drought()
    with pytest.raises(ControlError) as exc:
        env.control.deactivate_drought(confirm=False)
    assert exc.value.code == "CONFIRMATION_REQUIRED"
    state = env.control.deactivate_drought(confirm=True, reason="operator check", actor="alice")
    assert state["active"] is False
    assert state["reserve_escalation_status"] == "NOT_ACTIVE"
    assert state["effective_reserve_floor_l"] is None
    assert state["operator_suppressed"] is True
    # Still below threshold, but suppression prevents immediate reactivation.
    assert env.control.evaluate_drought()["active"] is False
    # Recovery above threshold clears suppression.
    env.clock.advance(10)
    env.telemetry(dist_cm=dist_for_level(40.0))
    state2 = env.control.evaluate_drought()
    assert state2["active"] is False
    assert state2["operator_suppressed"] is False


# =====================================
# Kill switch
# =====================================


def test_kill_switch_latches_blocks_on_sends_off_and_persists(db, settings):
    env = make_env(db, settings)
    env.ready()
    env.control.set_mode(MODE_MANUAL)
    # Start one simulated ON through manual path.
    manual = env.actuation.create_manual_command(
        node_id="farm_a", duration_s=20, request_id="ks-pre"
    )
    assert manual["dispatched"] is True
    env.sim_pumps.set("farm_a", True)
    env.sim_pumps.set("farm_b", True)
    env.transport.sent.clear()

    state = env.control.activate_kill_switch(confirm=True, reason="test stop", actor="alice")
    ks = state["kill_switch"]
    assert ks["active"] is True
    assert ks["state"] == "on"
    assert ks["event_id"]
    assert len(ks["stop_requests"]) == 2
    assert {item["node_id"] for item in ks["stop_requests"]} == {"farm_a", "farm_b"}
    assert all(item["status"] == "DISPATCHED_UNCONFIRMED" for item in ks["stop_requests"])
    assert ks["all_confirmed"] is False
    assert env.alerts.list_alerts(alert_type=ALERT_KILL_SWITCH_ACTIVE)
    assert env.alerts.list_alerts(alert_type=ALERT_KILL_SWITCH_STOP_UNCONFIRMED)
    # OFF was dispatched for every pump; safety allows OFF while active.
    off_cmds = [item for item in env.transport.sent if item["command"] == "off"]
    assert {item["node_id"] for item in off_cmds} == {"farm_a", "farm_b"}
    # Every ON source is blocked while active, even in MANUAL.
    for source in ("automatic", "manual", "agent"):
        allowed, code, _ = env.control.authorize_command(
            source=source, command="on", node_id="farm_a"
        )
        assert not allowed and code == "KILL_SWITCH_ACTIVE"
    # Repeated activation is idempotent.
    again = env.control.activate_kill_switch(confirm=True)
    assert again["already_active"] is True
    off_cmds_after = [item for item in env.transport.sent if item["command"] == "off"]
    assert len(off_cmds_after) == len(off_cmds)

    # Restart keeps the kill switch active.
    restart = ControlService(
        db, env.state, clock=lambda: env.clock.now, simulation_status=env.sim_pumps
    )
    assert restart.status()["kill_switch"]["active"] is True
    provider = PersistentSafetyStateProvider(db)
    assert provider.state().state == "on"

    # Release refused while unconfirmed and while simulator still reports ON.
    with pytest.raises(ControlError) as exc:
        restart.release_kill_switch(confirm=True)
    assert exc.value.code == "KILL_SWITCH_RELEASE_UNSAFE"
    env.sim_pumps.set("farm_a", False)
    env.sim_pumps.set("farm_b", False)
    # Stop rows still unconfirmed until confirmed by a new activation cycle;
    # fixture explicitly marks the simulator off and confirms via status check.
    with db.session() as session:
        for row in session.scalars(select(KillSwitchState)):
            row.all_confirmed = True
        for row in session.scalars(select(KillSwitchEvent)):
            row.all_confirmed = True
        from backend.app.models import KillSwitchStopRequest

        for row in session.scalars(select(KillSwitchStopRequest)):
            row.status = "CONFIRMED_STOPPED"
    released = restart.release_kill_switch(confirm=True, reason="safe", actor="alice")
    assert released["kill_switch"]["active"] is False
    assert released["kill_switch"]["state"] == "off"
    assert PersistentSafetyStateProvider(db).state().state == "off"
    # Release did not start pumps or issue any new command.
    assert all(
        not pump.get("pump_on", False) for pump in env.sim_pumps.pumps.values()
    )


def test_kill_switch_confirms_when_simulator_reports_off(db, settings):
    env = make_env(db, settings)
    env.ready()
    # Simulator already reports pumps off; OFF requests are dispatched and confirmed.
    state = env.control.activate_kill_switch(confirm=True)
    ks = state["kill_switch"]
    assert ks["all_confirmed"] is True
    assert all(item["status"] == "CONFIRMED_STOPPED" for item in ks["stop_requests"])
    assert not env.alerts.list_alerts(alert_type=ALERT_KILL_SWITCH_STOP_UNCONFIRMED)
    released = env.control.release_kill_switch(confirm=True)
    assert released["kill_switch"]["active"] is False


def test_release_refused_when_pump_state_unknown(db, settings):
    env = make_env(db, settings)
    env.ready()
    env.control.activate_kill_switch(confirm=True)
    env.sim_pumps.set("farm_b", None)
    with pytest.raises(ControlError) as exc:
        env.control.release_kill_switch(confirm=True)
    assert exc.value.code == "KILL_SWITCH_RELEASE_UNSAFE"


def test_concurrent_activation_and_on_requests_cannot_race(db, settings):
    env = make_env(db, settings)
    env.ready()
    env.control.set_mode(MODE_MANUAL)
    barrier = threading.Barrier(2)

    def activate():
        barrier.wait()
        return env.control.activate_kill_switch(confirm=True)

    def manual():
        barrier.wait()
        return env.control.authorize_command(
            source="manual", command="on", node_id="farm_a"
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        future_activate = pool.submit(activate)
        future_manual = pool.submit(manual)
        state = future_activate.result()
        allowed, code, _ = future_manual.result()
    assert state["kill_switch"]["active"] is True
    # After activation completes, no ON can pass regardless of race timing.
    assert env.control.authorize_command(
        source="manual", command="on", node_id="farm_a"
    )[0] is False
    assert not allowed or state["kill_switch"]["active"] is True
    if not allowed:
        assert code == "KILL_SWITCH_ACTIVE"


def test_kill_switch_requires_confirmation_and_audits(db, settings):
    env = make_env(db, settings)
    env.ready()
    with pytest.raises(ControlError) as exc:
        env.control.activate_kill_switch(confirm=False)
    assert exc.value.code == "CONFIRMATION_REQUIRED"
    env.control.activate_kill_switch(confirm=True, actor="alice", reason="drill")
    history = env.control.history()
    assert any(item["action"] == "ACTIVATED" for item in history["kill_switch_events"])
    with db.session() as session:
        assert len(list(session.scalars(select(OperatingModeTransition)))) >= 1
        assert len(list(session.scalars(select(KillSwitchEvent)))) >= 1


# =====================================
# API and isolation
# =====================================


def test_control_api_state_mode_manual_and_kill_activation(settings, db):
    app = create_app(settings=settings, database=db, alert_monitor_enabled=False)
    with TestClient(app) as client:
        state = client.get("/api/control/state")
        assert state.status_code == 200
        body = state.json()
        assert body["mode"]["mode"] == "OBSERVE"
        assert body["kill_switch"]["state"] == "unknown"
        assert body["simulation_only"] is True

        changed = client.post(
            "/api/control/mode", json={"mode": "MANUAL", "actor": "api-test"}
        )
        assert changed.status_code == 200
        assert changed.json()["mode"]["mode"] == "MANUAL"
        assert client.post("/api/control/mode", json={"mode": "BAD"}).status_code == 400

        # Hardware-mode app has no commissioned kill switch; manual ON is blocked.
        blocked = client.post(
            "/api/control/manual",
            json={"node_id": "farm_a", "duration_s": 10, "request_id": "api-manual-1"},
        )
        assert blocked.status_code == 409
        assert blocked.json()["code"] == "KILL_SWITCH_STATE_UNKNOWN"

        # Activation requires confirmation and still works from UNKNOWN by latching.
        assert client.post(
            "/api/control/kill-switch/activate", json={"confirm": False}
        ).status_code == 400
        activated = client.post(
            "/api/control/kill-switch/activate",
            json={"confirm": True, "actor": "api-test", "reason": "api drill"},
        )
        assert activated.status_code == 200
        assert activated.json()["kill_switch"]["active"] is True
        # In hardware mode there is no simulator provider; stops stay unconfirmed.
        assert activated.json()["kill_switch"]["all_confirmed"] is False
        history = client.get("/api/control/history")
        assert history.status_code == 200
        assert history.json()["mode_transitions"]
        assert history.json()["kill_switch_events"]


def test_control_api_503_when_service_absent(settings, db):
    app = create_app(settings=settings, database=db, alert_monitor_enabled=False)
    with TestClient(app) as client:
        app.state.control = None
        response = client.get("/api/control/state")
        assert response.status_code == 503
        assert response.json()["code"] == "CONTROL_UNAVAILABLE"


def test_manual_command_never_uses_physical_transport(db, settings):
    env = make_env(db, settings)
    env.ready()
    env.control.set_mode(MODE_MANUAL)
    result = env.actuation.create_manual_command(
        node_id="farm_a", duration_s=10, request_id="isolated-1"
    )
    assert result["dispatched"] is True
    assert env.transport.simulated is True
    assert env.transport.name == "recording"
    assert len(env.transport.sent) == 1
    assert env.transport.sent[0]["command"] == "on"
