"""S-14 integration tests: persistence, S-12 gate, alerts, API, WS, isolation."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.actuation_service import ActuationService
from backend.app.actuation_transport import RecordingCommandTransport
from backend.app.alert_rules import (
    ALERT_KILL_SWITCH_ACTIVE,
    ALERT_SAFETY_RESERVOIR_LOW,
    ALERT_SAFETY_RUNTIME_CLAMPED,
)
from backend.app.alert_service import AlertService
from backend.app.calibration_service import CalibrationService
from backend.app.engine import actuation as actuation_engine
from backend.app.engine import safety as safety_engine
from backend.app.ingest import IngestService
from backend.app.main import create_app
from backend.app.models import CommandRecord, SafetyEvaluation
from backend.app.safety_service import (
    SafetyService,
    StaticCommissioningProvider,
    StaticSafetyContextProvider,
    load_safety_config,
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


class ToggleSafetyState:
    def __init__(self, state: str = "off") -> None:
        self.state_value = state

    def state(self) -> safety_engine.KillSwitchContext:
        return safety_engine.KillSwitchContext(
            state=self.state_value, source="test_toggle_provider"
        )


def epoch(dt) -> float:
    return float(dt.replace(tzinfo=UTC).timestamp())


class Env:
    """Real backend context + real SafetyService + recording transport."""

    def __init__(self, db, settings, *, config_override=None) -> None:
        self.db = db
        self.settings = settings
        self.clock = ManualClock(T0)
        self.state = WorldState.from_settings(settings)
        self.events = Events()
        self.alerts = AlertService(db, clock=lambda: self.clock.now, events=self.events)
        self.calibrations = CalibrationService(db, clock=lambda: self.clock.now)
        self.state_provider = ToggleSafetyState("off")
        loader = (
            (lambda _pack: config_override(load_safety_config("irrigation")))
            if config_override
            else load_safety_config
        )
        self.safety = SafetyService(
            db,
            self.state,
            alerts=self.alerts,
            events=self.events,
            clock=lambda: self.clock.now,
            config_loader=loader,
            safety_state=self.state_provider,
            commissioning=StaticCommissioningProvider(reference="integration-fixture"),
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
        soil_raw: int = 2310,
        dist_cm: float = 42.7,
        farm_id: str = "farm_a",
        include_reservoir: bool = True,
    ) -> None:
        self._seq += 1
        self.ingest.handle_message(
            topic(farm_id, "telemetry"),
            encode(farm_telemetry(farm_id, seq=self._seq, soil_raw=soil_raw)),
        )
        if include_reservoir:
            self._seq += 1
            self.ingest.handle_message(
                topic("reservoir", "telemetry"),
                encode(reservoir_telemetry(seq=self._seq, dist_cm=dist_cm)),
            )

    def ready(self, **kw) -> None:
        self.online()
        farm_id = kw.pop("farm_id", "farm_a")
        self.telemetry(farm_id=farm_id, **kw)
        if farm_id == "farm_a":
            self.telemetry(farm_id="farm_b", include_reservoir=False, **kw)


def make_env(db, settings, **kwargs) -> Env:
    return Env(db, settings, **kwargs)


def one_plan(node_id: str = "farm_a", seconds: float = 30.0, plan_id: str = "alloc-s14") -> dict:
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


def eval_rows(db) -> list[SafetyEvaluation]:
    with db.session() as session:
        return list(
            session.scalars(
                select(SafetyEvaluation).order_by(
                    SafetyEvaluation.created_at, SafetyEvaluation.id
                )
            )
        )


# =====================================
# Gateway + S-12 + audit
# =====================================


def test_allocator_to_safety_gateway_to_s12_simulation_transport(db, settings):
    env = make_env(db, settings)
    env.ready()
    result = env.actuation.convert_plan(one_plan())
    assert len(result["created"]) == 1
    assert len(result["dispatched"]) == 1
    assert result["blocked"] == []
    cmd_id = result["created"][0]
    row = env.actuation.get(cmd_id)
    assert row is not None
    assert row.lifecycle_status == actuation_engine.SIMULATED_DISPATCHED
    assert row.safety_outcome == "ALLOW"
    assert row.safety_evaluation_id is not None
    # Contract-shaped payload reached only the recording simulation transport.
    assert len(env.transport.sent) == 1
    wire = env.transport.sent[0]
    assert wire["cmd_id"] == cmd_id
    assert wire["command"] == "on" and wire["node_id"] == "farm_a"
    assert env.transport.simulated is True
    # Evaluation audit is linked and complete.
    evaluations = eval_rows(db)
    assert len(evaluations) == 1
    ev = evaluations[0]
    assert ev.id == row.safety_evaluation_id
    assert ev.cmd_id == cmd_id
    assert ev.outcome == "ALLOW"
    assert ev.dispatch_outcome == "DISPATCHED_SIMULATED"
    assert ev.origin == "automatic"
    assert len(ev.rule_results) == 8
    assert ev.pack_id == "irrigation"
    assert ev.configuration_version.startswith("sha256:")
    assert ev.safety_engine_version == safety_engine.SAFETY_ENGINE_VERSION
    assert ev.provenance == "SIMULATED"
    assert "reservoir" in ev.evidence_snapshot["context"]
    assert "request" in ev.evidence_snapshot and "config" in ev.evidence_snapshot
    # Command payload API includes safety link fields.
    payload = ActuationService.record_payload(row)
    assert payload["safety_evaluation_id"] == ev.id
    assert payload["safety_outcome"] == "ALLOW"
    assert "safety_result" in env.events.names()


def test_blocked_command_remains_undispatched_and_audited(db, settings):
    env = make_env(db, settings)
    env.online()
    env.telemetry(dist_cm=195.0)  # calibrated reservoir level ~2.8%, below 15%
    result = env.actuation.convert_plan(one_plan())
    assert len(result["created"]) == 1
    assert result["dispatched"] == []
    assert len(result["blocked"]) == 1
    cmd_id = result["created"][0]
    row = env.actuation.get(cmd_id)
    assert row is not None
    assert row.lifecycle_status == actuation_engine.CANCELLED
    assert row.safety_outcome == "BLOCK"
    assert row.failure_reason.startswith("SAFETY_BLOCK:")
    assert row.dispatch_attempts == 0
    assert row.started_at is None and row.completed_at is None
    assert env.transport.sent == []
    evaluations = eval_rows(db)
    assert len(evaluations) == 1
    ev = evaluations[0]
    assert ev.outcome == "BLOCK"
    assert ev.dispatch_outcome == "BLOCKED"
    assert "S1" in ev.failed_rule_ids
    s1 = next(r for r in ev.rule_results if r["rule_id"] == "S1")
    assert s1["status"] == "BLOCK"
    assert "RESERVOIR_BELOW_MINIMUM" in s1["reason_codes"]
    assert ev.approved_duration_s is None


def test_clamped_duration_is_applied_to_payload_before_s12_transport(db, settings):
    def override(cfg):
        cfg.max_command_duration_s = 20.0
        return cfg

    env = make_env(db, settings, config_override=override)
    env.ready()
    result = env.actuation.convert_plan(one_plan(seconds=30.0))
    assert len(result["dispatched"]) == 1
    cmd_id = result["created"][0]
    row = env.actuation.get(cmd_id)
    assert row is not None
    assert row.safety_outcome == "CLAMP"
    assert row.duration_s == 20
    assert env.transport.sent[0]["duration_s"] == 20
    ev = eval_rows(db)[0]
    assert ev.outcome == "CLAMP"
    assert ev.requested_duration_s == 30.0
    assert ev.approved_duration_s == 20
    s2 = next(r for r in ev.rule_results if r["rule_id"] == "S2")
    assert s2["status"] == "CLAMP"
    clamp_alerts = [
        a for a in env.alerts.list_alerts() if a.type == ALERT_SAFETY_RUNTIME_CLAMPED
    ]
    assert len(clamp_alerts) == 1
    assert clamp_alerts[0].severity == "warning"
    assert clamp_alerts[0].dedupe_key == "safety:safety_runtime_clamped:farm_a"


def test_retry_is_reevaluated_and_blocks_when_kill_switch_becomes_active(db, settings):
    env = make_env(db, settings)
    env.ready()
    result = env.actuation.convert_plan(one_plan(seconds=20.0))
    cmd_id = result["created"][0]
    assert env.actuation.get(cmd_id).lifecycle_status == "SIMULATED_DISPATCHED"
    assert len(env.transport.sent) == 1
    first = eval_rows(db)[0]
    # No acknowledgement; before the retry window the kill switch turns ON.
    env.clock.advance(5.1)
    env.state_provider.state_value = "on"
    env.actuation.monitor_once()
    row = env.actuation.get(cmd_id)
    assert row.lifecycle_status == actuation_engine.CANCELLED
    assert row.failure_reason.startswith("SAFETY_BLOCK:")
    assert row.retry_count == 0
    assert len(env.transport.sent) == 1  # no retry transport call happened
    evaluations = eval_rows(db)
    assert len(evaluations) == 2
    latest = evaluations[-1]
    assert latest.cmd_id == cmd_id
    assert latest.outcome == "BLOCK"
    assert "S7" in latest.failed_rule_ids
    assert latest.previous_evaluation_id == first.id
    assert latest.dispatch_outcome == "BLOCKED"
    assert env.alerts.list_alerts(alert_type=ALERT_KILL_SWITCH_ACTIVE)


def test_retry_success_reuses_command_id_and_records_second_evaluation(db, settings):
    env = make_env(db, settings)
    env.ready()
    cmd_id = env.actuation.convert_plan(one_plan(seconds=20.0))["created"][0]
    env.clock.advance(5.1)
    env.actuation.monitor_once()
    row = env.actuation.get(cmd_id)
    assert row.retry_count == 1
    assert len(env.transport.sent) == 2
    assert env.transport.sent[0]["cmd_id"] == env.transport.sent[1]["cmd_id"] == cmd_id
    evaluations = eval_rows(db)
    assert len(evaluations) == 2
    assert all(ev.cmd_id == cmd_id for ev in evaluations)
    assert evaluations[-1].previous_evaluation_id == evaluations[0].id
    assert evaluations[-1].dispatch_outcome == "DISPATCHED_SIMULATED_RETRY"


def test_off_request_is_available_when_kill_switch_active_and_node_offline(db, settings):
    env = make_env(db, settings)
    env.online()
    env.telemetry()
    env.state_provider.state_value = "on"
    # Explicit offline status for farm_a.
    env.ingest.handle_message(topic("farm_a", "status"), encode(status_payload("offline")))
    payload = env.actuation.create_off_command("farm_a", "pump")
    assert payload is not None
    assert payload["command"] == "off"
    assert payload["provenance"] == "simulation"
    assert payload["safety_outcome"] == "ALLOW"
    # It was recorded by the simulation transport, not marked physically done.
    assert len(env.transport.sent) == 1
    assert env.transport.sent[0]["command"] == "off"
    cmd_id = payload["cmd_id"]
    row = env.actuation.get(cmd_id)
    assert row is not None
    assert row.lifecycle_status == actuation_engine.SIMULATED_DISPATCHED
    assert row.last_ack_state != "done"
    assert row.completed_at is None
    ev = eval_rows(db)[0]
    assert ev.command == "off"
    assert ev.outcome == "ALLOW"
    assert "OFF_IS_STOP_REQUEST_NOT_DELIVERY_CONFIRMATION" in ev.warnings
    assert "OFF_DELIVERY_UNCONFIRMED" in ev.warnings
    assert ev.dispatch_outcome == "DISPATCHED_SIMULATED"
    s7 = next(r for r in ev.rule_results if r["rule_id"] == "S7")
    assert s7["status"] == "NOT_APPLICABLE"
    s8 = next(r for r in ev.rule_results if r["rule_id"] == "S8")
    assert s8["evidence"]["delivery_confirmed"] is False


def test_off_request_works_with_concurrency_full(db, settings):
    def override(cfg):
        cfg.max_concurrent = 1
        return cfg

    env = make_env(db, settings, config_override=override)
    env.ready()
    first = env.actuation.convert_plan(one_plan("farm_a", 20.0, "alloc-a"))
    assert len(first["dispatched"]) == 1
    env.actuation.handle_ack(
        {"v": 1, "cmd_id": first["created"][0], "node_id": "farm_a", "state": "started",
         "pump_on": True}
    )
    blocked = env.actuation.convert_plan(one_plan("farm_b", 20.0, "alloc-b"))
    assert len(blocked["blocked"]) == 1
    off = env.actuation.create_off_command("farm_a", "pump")
    assert off is not None and off["safety_outcome"] == "ALLOW"
    assert off["command"] == "off"


# =====================================
# Atomic concurrency and reservation release
# =====================================


def test_two_simultaneous_requests_cannot_both_take_last_slot(db, settings):
    def override(cfg):
        cfg.max_concurrent = 1
        return cfg

    env = make_env(db, settings, config_override=override)
    env.ready()
    # Persist two CREATED commands before either has a safety decision.
    env.actuation.convert_plan(one_plan("farm_a", 20.0, "alloc-race-a"), dispatch=False)
    env.actuation.convert_plan(one_plan("farm_b", 20.0, "alloc-race-b"), dispatch=False)
    with db.session() as session:
        rows = list(session.scalars(select(CommandRecord).order_by(CommandRecord.node_id)))
    requests = [
        safety_engine.SafetyCommandRequest(
            command_id=row.cmd_id,
            node_id=row.node_id,
            actuator="pump",
            command="on",
            requested_duration_s=row.duration_s,
            origin="automatic",
        )
        for row in rows
    ]
    barrier = threading.Barrier(2)

    def run(req):
        barrier.wait()
        return env.safety.authorize(req)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, requests))
    outcomes = sorted(result.outcome for result in results)
    assert outcomes == ["ALLOW", "BLOCK"]
    blocked = next(result for result in results if result.outcome == "BLOCK")
    assert "S4" in blocked.failed_rule_ids

    # Dispatch both: only the authorised one can reach the transport.
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(env.actuation.dispatch_simulated, [row.cmd_id for row in rows]))
    with db.session() as session:
        linked = {
            row.node_id: row
            for row in session.scalars(select(CommandRecord))
        }
    dispatched = [row for row in linked.values() if row.lifecycle_status == "SIMULATED_DISPATCHED"]
    cancelled = [row for row in linked.values() if row.lifecycle_status == "CANCELLED"]
    assert len(dispatched) == 1 and len(cancelled) == 1
    assert len(env.transport.sent) == 1


def test_rejected_and_completed_commands_release_concurrency_slot(db, settings):
    def override(cfg):
        cfg.max_concurrent = 1
        return cfg

    env = make_env(db, settings, config_override=override)
    env.ready()
    first = env.actuation.convert_plan(one_plan("farm_a", 20.0, "alloc-r1"))
    cmd_id = first["created"][0]
    env.actuation.handle_ack(
        {"v": 1, "cmd_id": cmd_id, "node_id": "farm_a", "state": "rejected",
         "pump_on": False, "reason": "lockout"}
    )
    assert env.actuation.get(cmd_id).lifecycle_status == "REJECTED"
    second = env.actuation.convert_plan(one_plan("farm_b", 20.0, "alloc-r2"))
    assert len(second["dispatched"]) == 1
    cmd_b = second["created"][0]
    env.actuation.handle_ack(
        {"v": 1, "cmd_id": cmd_b, "node_id": "farm_b", "state": "done",
         "pump_on": False}
    )
    assert env.actuation.get(cmd_b).lifecycle_status == "DONE"
    third = env.actuation.convert_plan(one_plan("farm_a", 20.0, "alloc-r3"))
    assert len(third["dispatched"]) == 1


def test_reserved_created_command_counts_as_concurrency_reservation(db, settings):
    def override(cfg):
        cfg.max_concurrent = 1
        return cfg

    env = make_env(db, settings, config_override=override)
    env.ready()
    env.actuation.convert_plan(one_plan("farm_a", 20.0, "alloc-res"), dispatch=False)
    with db.session() as session:
        row = session.scalars(select(CommandRecord)).one()
    env.safety.authorize(
        safety_engine.SafetyCommandRequest(
            command_id=row.cmd_id, node_id="farm_a", actuator="pump",
            command="on", requested_duration_s=20.0, origin="automatic",
        )
    )
    # Authorised but not yet dispatched = reserved slot.
    second = env.safety.authorize(
        safety_engine.SafetyCommandRequest(
            node_id="farm_b", actuator="pump", command="on",
            requested_duration_s=20.0, origin="automatic",
        )
    )
    assert second.outcome == "BLOCK"
    s4 = engine_rule(second, "S4")
    assert s4.evidence["reserved_pump_count"] == 1
    assert "MAX_CONCURRENT_PUMPS_REACHED" in s4.reason_codes


def engine_rule(result, rule_id):
    return next(r for r in result.rule_results if r.rule_id == rule_id)


# =====================================
# Alerts, dedupe, resolution, WS
# =====================================


def test_repeated_safety_failure_dedupes_alert_and_resolves_when_cleared(db, settings):
    env = make_env(db, settings)
    env.ready(dist_cm=195.0)  # below reservoir minimum
    for _ in range(2):
        env.safety.authorize(
            safety_engine.SafetyCommandRequest(
                node_id="farm_a", actuator="pump", command="on",
                requested_duration_s=10.0, origin="automatic",
            )
        )
    alerts = [
        a for a in env.alerts.list_alerts()
        if a.type == ALERT_SAFETY_RESERVOIR_LOW
    ]
    assert len(alerts) == 1
    assert alerts[0].status == "active"
    assert alerts[0].dedupe_key == "safety:safety_reservoir_low:farm_a"
    assert alerts[0].evidence["rule_id"] == "S1"
    assert alerts[0].evidence["command_id"] is None
    assert alerts[0].provenance == "simulated"
    assert alerts[0].suggested_action
    safety_alert_events = [
        data for name, data in env.events.rows if name == "safety_alert"
    ]
    assert len(safety_alert_events) == 1  # no duplicate alert event

    # Condition clears: fresh calibrated reservoir level is safe.
    env.clock.advance(10)
    env.telemetry(dist_cm=42.7)
    result = env.safety.authorize(
        safety_engine.SafetyCommandRequest(
            node_id="farm_a", actuator="pump", command="on",
            requested_duration_s=10.0, origin="automatic",
        )
    )
    assert result.outcome == "ALLOW"
    alerts_after = [
        a for a in env.alerts.list_alerts()
        if a.type == ALERT_SAFETY_RESERVOIR_LOW
    ]
    assert alerts_after[0].status == "resolved"
    resolved_events = [
        data for name, data in env.events.rows
        if name == "safety_alert" and data.get("status") == "resolved"
    ]
    assert len(resolved_events) == 1


def test_preview_does_not_broadcast_identical_unchanged_result_twice(db, settings):
    env = make_env(db, settings)
    env.ready()
    request = safety_engine.SafetyCommandRequest(
        node_id="farm_a", actuator="pump", command="on",
        requested_duration_s=10.0, origin="automatic",
    )
    first = env.safety.authorize(request)
    second = env.safety.authorize(request)
    assert first.outcome == second.outcome == "ALLOW"
    result_events = [data for name, data in env.events.rows if name == "safety_result"]
    assert len(result_events) == 1
    assert result_events[0]["evaluation_id"] == first.evaluation_id
    assert result_events[0]["rule_results"][0]["rule_id"] == "S1"


# =====================================
# Fail-closed defaults and physical isolation
# =====================================


def test_missing_safety_service_fails_closed_for_on_but_allows_off(db, settings):
    state = WorldState.from_settings(settings)
    clock = ManualClock(T0)
    transport = RecordingCommandTransport()
    events = Events()
    alerts = AlertService(db, clock=lambda: clock.now, events=events)
    service = ActuationService(
        db, state, transport=transport, alerts=alerts, events=events,
        clock=lambda: clock.now,
    )
    result = service.convert_plan(one_plan())
    assert result["dispatched"] == []
    assert len(result["blocked"]) == 1
    assert transport.sent == []
    off = service.create_off_command("farm_a", "pump")
    assert off is not None
    assert off["command"] == "off" and off["safety_outcome"] == "ALLOW"
    assert len(transport.sent) == 1
    assert off["lifecycle_status"] == "SIMULATED_DISPATCHED"
    assert off["safety_outcome"] == "ALLOW"
    # Default SafetyService still audits the OFF evaluation.
    evaluations = eval_rows(db)
    off_eval = next(ev for ev in evaluations if ev.command == "off")
    assert off_eval.outcome == "ALLOW"
    assert "OFF_DELIVERY_UNCONFIRMED" in off_eval.warnings


def test_production_mqtt_is_not_imported_or_reachable_from_safety_path():
    import inspect

    from backend.app import safety_service as safety_module
    from backend.app.engine import safety as safety_engine_module

    source = inspect.getsource(safety_module) + inspect.getsource(safety_engine_module)
    for forbidden in ("paho", "mqtt_bridge", "connect_async", "RealMqttCommandTransport"):
        assert forbidden not in source
    env_service = SafetyService.__new__(SafetyService)
    assert not hasattr(env_service, "publish_command")


def test_safety_allow_does_not_enable_physical_transport(db, settings):
    env = make_env(db, settings)
    env.ready()
    result = env.safety.authorize(
        safety_engine.SafetyCommandRequest(
            node_id="farm_a", actuator="pump", command="on",
            requested_duration_s=10.0, origin="automatic",
        )
    )
    assert result.outcome == "ALLOW"
    assert env.transport.simulated is True
    from backend.app.actuation_transport import (
        LiveDispatchDisabledError,
        RealMqttCommandTransport,
    )

    try:
        RealMqttCommandTransport()
        raise AssertionError("physical transport must stay disabled")
    except LiveDispatchDisabledError:
        pass

    class NotSimulated:
        name = "mqtt"
        simulated = False

        def dispatch(self, payload):
            raise AssertionError("must never be called")

    try:
        ActuationService(db, env.state, transport=NotSimulated(), safety=env.safety)
        raise AssertionError("non-simulated transport must be rejected")
    except LiveDispatchDisabledError:
        pass


def test_simulation_safety_path_never_opens_a_socket(db, settings, monkeypatch):
    import socket

    def blocked(*_args, **_kwargs):
        raise AssertionError("safety simulation path must not open a socket")

    monkeypatch.setattr(socket, "socket", blocked)
    env = make_env(db, settings)
    env.ready()
    result = env.actuation.convert_plan(one_plan())
    assert len(result["dispatched"]) == 1
    assert len(env.transport.sent) == 1


def test_manual_stale_warning_integration_through_service(db, settings):
    clock = ManualClock(T0)
    state = WorldState.from_settings(settings)
    events = Events()
    alerts = AlertService(db, clock=lambda: clock.now, events=events)
    now = epoch(T0)
    stale_res = safety_engine.MeasurementContext(
        metric="dist_cm", value=50.0, calibrated=True, quality="stale",
        original_quality="valid", received_at=now - 120, age_seconds=120,
        calibration_id="res", calibration_version=1, provenance="SIMULATED",
    )
    stale_soil = safety_engine.MeasurementContext(
        metric="soil_raw", value=40.0, calibrated=True, quality="stale",
        original_quality="valid", received_at=now - 120, age_seconds=120,
        calibration_id="soil", calibration_version=1, provenance="SIMULATED",
    )
    ctx = safety_engine.SafetyContext(
        evaluated_at=now,
        provenance="SIMULATED",
        nodes={
            "farm_a": safety_engine.NodeSafetyContext(
                node_id="farm_a", deployment_status="active", connection_state="online",
                last_contact_at=now, last_telemetry_at=now,
            ),
            "reservoir": safety_engine.NodeSafetyContext(
                node_id="reservoir", node_type="reservoir", deployment_status="active",
                connection_state="online", last_contact_at=now, last_telemetry_at=now,
            ),
        },
        reservoir=stale_res,
        moisture=stale_soil,
        watering=safety_engine.WateringEvidence(
            commissioned_no_prior_watering=True, commissioning_reference="fixture"
        ),
        kill_switch=safety_engine.KillSwitchContext(state="off", source="fixture"),
    )
    service = SafetyService(
        db, state, alerts=alerts, events=events, clock=lambda: clock.now,
        context_provider=StaticSafetyContextProvider(ctx),
    )
    automatic = service.authorize(
        safety_engine.SafetyCommandRequest(
            node_id="farm_a", command="on", requested_duration_s=10, origin="automatic"
        )
    )
    assert automatic.outcome == "BLOCK"
    assert "SENSOR_DATA_STALE" in automatic.reason_codes
    manual = service.authorize(
        safety_engine.SafetyCommandRequest(
            node_id="farm_a", command="on", requested_duration_s=10,
            origin="manual", origin_trusted=True,
        )
    )
    assert manual.outcome == "ALLOW"
    assert "MANUAL_STALE_DATA_WARNING" in manual.warnings
    assert manual.warnings.count("MANUAL_STALE_DATA_WARNING") == 1
    untrusted = service.authorize(
        safety_engine.SafetyCommandRequest(
            node_id="farm_a", command="on", requested_duration_s=10,
            origin="manual", origin_trusted=False,
        )
    )
    assert untrusted.outcome == "BLOCK"
    assert "ORIGIN_UNTRUSTED" in untrusted.reason_codes


# =====================================
# Read-only API
# =====================================


def test_safety_api_status_evaluations_and_detail(settings, db):
    app = create_app(settings=settings, database=db, alert_monitor_enabled=False)
    with TestClient(app) as client:
        paths = client.get("/openapi.json").json()["paths"]
        assert set(paths["/api/safety/status"]) == {"get"}
        assert set(paths["/api/safety/evaluations"]) == {"get"}
        assert set(paths["/api/safety/evaluations/{evaluation_id}"]) == {"get"}
        for path in (
            "/api/safety/status",
            "/api/safety/evaluate",
            "/api/safety/override",
        ):
            response = client.post(
                path, json={"node_id": "farm_a", "duration_s": 10}
            )
            assert response.status_code in (404, 405)
        status = client.get("/api/safety/status")
        assert status.status_code == 200
        body = status.json()
        assert body["available"] is True
        assert body["configuration_valid"] is True
        assert body["pack"] == "irrigation"
        assert body["configuration"]["min_level_pct"] == 15
        assert body["configuration"]["soak_min"] == 20
        assert body["configuration"]["max_concurrent"] == 2
        assert body["configuration"]["saturation_pct"] == 85
        assert body["configuration"]["max_command_duration_s"] == 60
        assert body["kill_switch"]["state"] == "unknown"
        assert body["kill_switch"]["authoritative"] is False
        assert body["counts"]["total"] == 0
        assert body["deferred_to_s15"] == ["physical_kill_switch"]

        # Live app state defaults fail closed: no telemetry and unknown switch.
        live_safety = app.state.safety
        request = safety_engine.SafetyCommandRequest(
            node_id="farm_a", command="on", requested_duration_s=10, origin="automatic"
        )
        result = live_safety.authorize(request)
        assert result.outcome == "BLOCK"

        listed = client.get("/api/safety/evaluations")
        assert listed.status_code == 200
        data = listed.json()
        assert data["count"] == 1
        row = data["evaluations"][0]
        assert row["outcome"] == "BLOCK"
        assert len(row["rule_results"]) == 8
        assert row["rule_results"][0]["rule_id"] == "S1"
        assert row["provenance"] in ("MIXED", "SIMULATED", "UNKNOWN")
        assert row["simulation_only"] is True
        assert row["dispatch_outcome"] == "BLOCKED"
        detail = client.get(f"/api/safety/evaluations/{row['evaluation_id']}")
        assert detail.status_code == 200
        assert detail.json()["evaluation_id"] == row["evaluation_id"]
        assert detail.json()["evidence_snapshot"]["request"]["node_id"] == "farm_a"
        assert client.get("/api/safety/evaluations/safe-missing").status_code == 404
        assert client.get("/api/safety/evaluations?outcome=ALLOW").json()["count"] == 0
        assert client.get("/api/safety/evaluations?outcome=NOPE").status_code == 400
        assert client.get("/api/safety/evaluations?limit=0").status_code == 422

        # Command API exposes safety link fields when present.
        command = app.state.actuation.convert_plan(one_plan())
        # No command rows are created through the API; convert_plan is a service call.
        assert command["simulation_only"] is True


def test_safety_api_503_when_service_is_absent(settings, db):
    app = create_app(settings=settings, database=db, alert_monitor_enabled=False)
    with TestClient(app) as client:
        app.state.safety = None
        response = client.get("/api/safety/status")
        assert response.status_code == 503
        assert response.json()["code"] == "SAFETY_UNAVAILABLE"


def test_command_api_includes_safety_fields(settings, db):
    # Direct DB seed of a command with safety link fields.
    row = CommandRecord(
        cmd_id="cmd-safety-api",
        node_id="farm_a",
        actuator="pump",
        command="on",
        duration_s=10,
        state="pending",
        dispatch_mode="simulation",
        lifecycle_status=actuation_engine.CANCELLED,
        payload='{"v":1}',
        provenance="simulation",
        safety_evaluation_id="safe-api-1",
        safety_outcome="BLOCK",
        failure_reason="SAFETY_BLOCK: RESERVOIR_BELOW_MINIMUM",
    )
    with db.session() as session:
        session.add(row)
    app = create_app(settings=settings, database=db, alert_monitor_enabled=False)
    with TestClient(app) as client:
        body = client.get("/api/commands/cmd-safety-api").json()
        assert body["safety_evaluation_id"] == "safe-api-1"
        assert body["safety_outcome"] == "BLOCK"
        assert body["lifecycle_status"] == "CANCELLED"
        assert body["simulation_only"] is True
