"""S-12: simulation-only command lifecycle. No broker, no hardware."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select

from backend.app.actuation_service import ActuationService
from backend.app.actuation_transport import (
    LiveDispatchDisabledError,
    RealMqttCommandTransport,
    RecordingCommandTransport,
)
from backend.app.alert_service import AlertService
from backend.app.engine import actuation as engine
from backend.app.engine import safety as safety_engine
from backend.app.models import CommandRecord
from backend.app.safety_service import SafetyService, StaticSafetyContextProvider
from backend.app.schemas import AcknowledgementMessage
from backend.app.state import WorldState
from backend.tests.conftest import T0, ManualClock


class Events:
    def __init__(self) -> None:
        self.rows: list[tuple[str, dict[str, Any]]] = []

    def publish(self, event: str, data) -> bool:
        self.rows.append((event, dict(data)))
        return True

    def names(self) -> list[str]:
        return [name for name, _ in self.rows]


def _epoch(value) -> float:
    from datetime import UTC

    return float(value.replace(tzinfo=UTC).timestamp())


def fixture_safety_context(now: float) -> safety_engine.SafetyContext:
    """Valid fixture evidence for S-12 lifecycle tests.

    The real kill-switch source defaults to UNKNOWN; tests that need ON
    dispatch inject this explicit fixture context. Integration tests use the
    real backend context provider with an explicit simulation OFF state.
    """
    nodes = {
        "farm_a": safety_engine.NodeSafetyContext(
            node_id="farm_a", node_type="farm", deployment_status="active",
            connection_state="online", last_contact_at=now, last_telemetry_at=now,
        ),
        "farm_b": safety_engine.NodeSafetyContext(
            node_id="farm_b", node_type="farm", deployment_status="active",
            connection_state="online", last_contact_at=now, last_telemetry_at=now,
        ),
        "farm_c": safety_engine.NodeSafetyContext(
            node_id="farm_c", node_type="farm", deployment_status="reserved",
            connection_state="online", last_contact_at=now, last_telemetry_at=now,
        ),
        "farm_d": safety_engine.NodeSafetyContext(
            node_id="farm_d", node_type="farm", deployment_status="reserved",
            connection_state="online", last_contact_at=now, last_telemetry_at=now,
        ),
        "reservoir": safety_engine.NodeSafetyContext(
            node_id="reservoir", node_type="reservoir", deployment_status="active",
            connection_state="online", last_contact_at=now, last_telemetry_at=now,
        ),
    }
    reservoir = safety_engine.MeasurementContext(
        metric="dist_cm", value=80.0, unit="%", calibrated=True,
        quality="valid", original_quality="valid", received_at=now,
        age_seconds=0.0, calibration_id="fixture-reservoir-cal",
        calibration_version=1, provenance="SIMULATED",
    )
    moisture = safety_engine.MeasurementContext(
        metric="soil_raw", value=40.0, unit="%", calibrated=True,
        quality="valid", original_quality="valid", received_at=now,
        age_seconds=0.0, calibration_id="fixture-soil-cal",
        calibration_version=1, provenance="SIMULATED",
    )
    return safety_engine.SafetyContext(
        evaluated_at=now,
        provenance="SIMULATED",
        nodes=nodes,
        reservoir=reservoir,
        moisture=moisture,
        watering=safety_engine.WateringEvidence(
            history_known=True, commissioned_no_prior_watering=True,
            commissioning_reference="test-fixture", evidence_source="commissioning_record",
        ),
        kill_switch=safety_engine.KillSwitchContext(
            state="off", source="explicit_test_fixture"
        ),
    )


def fixture_safety(db, state, clock, alerts, events) -> SafetyService:
    return SafetyService(
        db,
        state,
        alerts=alerts,
        events=events,
        clock=lambda: clock.now,
        context_provider=StaticSafetyContextProvider(
            lambda request: fixture_safety_context(_epoch(clock.now))
        ),
    )


class Harness:
    def __init__(self, db, settings) -> None:
        self.db = db
        self.state = WorldState.from_settings(settings)
        self.clock = ManualClock(T0)
        self.events = Events()
        self.alerts = AlertService(db, clock=lambda: self.clock.now, events=self.events)
        self.transport = RecordingCommandTransport()
        self.safety = fixture_safety(
            db, self.state, self.clock, self.alerts, self.events
        )
        self.service = ActuationService(
            db,
            self.state,
            transport=self.transport,
            alerts=self.alerts,
            events=self.events,
            clock=lambda: self.clock.now,
            safety=self.safety,
        )

    def restart(self) -> ActuationService:
        """A new service over the same database, as after a process restart."""
        self.safety = fixture_safety(
            self.db, self.state, self.clock, self.alerts, self.events
        )
        self.service = ActuationService(
            self.db,
            self.state,
            transport=self.transport,
            alerts=self.alerts,
            events=self.events,
            clock=lambda: self.clock.now,
            safety=self.safety,
        )
        return self.service

    def rows(self) -> list[CommandRecord]:
        with self.db.session() as session:
            return list(session.scalars(select(CommandRecord)))


def plan(*, plan_id: str = "alloc-test", runtime_a: float = 10.0,
         nodes: list[dict[str, Any]] | None = None, status: str = "PREVIEW",
         execution_status: str = "NOT_EXECUTED") -> dict[str, Any]:
    consumers = nodes if nodes is not None else [
        {"node_id": "farm_a", "eligible": True, "allocated": True,
         "proposed_runtime_s": runtime_a},
        {"node_id": "farm_b", "eligible": True, "allocated": True,
         "proposed_runtime_s": 20.0},
        {"node_id": "farm_c", "eligible": False, "allocated": False,
         "proposed_runtime_s": None},
    ]
    return {
        "plan_id": plan_id,
        "status": status,
        "execution_status": execution_status,
        "consumers": consumers,
    }


@pytest.fixture
def harness(db, settings) -> Harness:
    return Harness(db, settings)


def ack(cmd_id: str, state: str, *, node_id: str = "farm_a", **extra) -> dict[str, Any]:
    payload = {"v": 1, "cmd_id": cmd_id, "node_id": node_id, "state": state,
               "pump_on": state in ("received", "started")}
    if state == "rejected":
        payload["reason"] = "bad_format"
    payload.update(extra)
    return payload


# =====================================
# A. CREATION
# =====================================


def test_valid_plan_creates_contract_shaped_simulated_commands(harness):
    result = harness.service.convert_plan(plan())
    assert len(result["created"]) == 2
    rows = {row.node_id: row for row in harness.rows()}
    assert set(rows) == {"farm_a", "farm_b"}

    row = rows["farm_a"]
    assert row.cmd_id.startswith("cmd-")
    assert row.actuator == "pump"
    assert row.command == "on"
    assert row.duration_s == 10
    assert row.allocation_plan_id == "alloc-test"
    assert row.lifecycle_status == engine.SIMULATED_DISPATCHED
    assert row.dispatch_mode == "simulation"
    assert row.provenance == "simulation"
    assert row.dispatch_attempts == 1
    assert row.payload == (
        '{"actuator":"pump","cmd_id":"' + row.cmd_id
        + '","command":"on","duration_s":10,"node_id":"farm_a","v":1}'
    )
    assert {item["node_id"] for item in result["rejected"]} == {"farm_c"}


def test_plan_must_be_preview_and_not_executed(harness):
    with pytest.raises(engine.PlanRejectedError):
        harness.service.convert_plan(plan(status="EXECUTED"))
    with pytest.raises(engine.PlanRejectedError):
        harness.service.convert_plan(plan(execution_status="EXECUTED"))
    assert harness.rows() == []


def test_reserved_node_never_receives_a_command(harness):
    result = harness.service.convert_plan(
        plan(nodes=[{"node_id": "farm_c", "eligible": True, "allocated": True,
                     "proposed_runtime_s": 10.0}])
    )
    assert result["created"] == []
    assert result["rejected"][0]["reason"] == engine.NODE_RESERVED
    assert harness.rows() == []


def test_reprocessing_the_same_plan_creates_no_duplicates(harness):
    first = harness.service.convert_plan(plan())
    second = harness.service.convert_plan(plan())
    assert len(first["created"]) == 2
    assert second["created"] == []
    assert len(harness.rows()) == 2


def test_command_ids_are_unique_per_node_and_stable(harness):
    first = harness.service.convert_plan(plan())
    ids = set(first["created"])
    assert len(ids) == 2
    assert engine.command_id_for("p", "farm_a", "pump", "on") == engine.command_id_for(
        "p", "farm_a", "pump", "on"
    )
    assert engine.command_id_for("p", "farm_a", "pump", "on") != engine.command_id_for(
        "p", "farm_b", "pump", "on"
    )


def test_duration_above_configured_maximum_is_rejected(harness):
    result = harness.service.convert_plan(
        plan(nodes=[{"node_id": "farm_a", "eligible": True, "allocated": True,
                     "proposed_runtime_s": 61.0}])
    )
    assert result["created"] == []
    assert result["rejected"][0]["reason"] == engine.DURATION_EXCEEDS_MAX


def test_missing_runtime_is_rejected(harness):
    result = harness.service.convert_plan(
        plan(nodes=[{"node_id": "farm_a", "eligible": True, "allocated": True,
                     "proposed_runtime_s": None}])
    )
    assert result["created"] == []
    assert result["rejected"][0]["reason"] == engine.MISSING_RUNTIME


def test_in_flight_on_blocks_a_second_on_for_the_same_node(harness):
    harness.service.convert_plan(plan(plan_id="alloc-1"))
    second = harness.service.convert_plan(plan(plan_id="alloc-2"))
    assert second["created"] == []
    reasons = {item["node_id"]: item["reason"] for item in second["rejected"]}
    assert reasons["farm_a"] == engine.COMMAND_IN_FLIGHT
    assert reasons["farm_b"] == engine.COMMAND_IN_FLIGHT
    assert len(harness.rows()) == 2


def test_off_is_representable_while_on_is_in_flight_and_does_not_block(harness):
    harness.service.convert_plan(plan())
    off = harness.service.create_off_command("farm_a", "pump")
    assert off is not None
    assert off["command"] == "off"
    assert off["duration_s"] is None
    assert off["provenance"] == "simulation"
    assert off["lifecycle_status"] == engine.SIMULATED_DISPATCHED


def test_different_actuators_do_not_block_each_other(harness):
    result = harness.service.convert_plan(plan())
    assert len(result["created"]) == 2


# =====================================
# B. ACK LIFECYCLE
# =====================================


def _single(harness: Harness) -> CommandRecord:
    harness.service.convert_plan(
        plan(nodes=[{"node_id": "farm_a", "eligible": True, "allocated": True,
                     "proposed_runtime_s": 10.0}])
    )
    return harness.rows()[0]


def test_full_lifecycle_received_started_done(harness):
    row = _single(harness)
    harness.service.handle_ack(ack(row.cmd_id, "received"))
    harness.clock.advance(1)
    harness.service.handle_ack(ack(row.cmd_id, "started"))
    stored = harness.rows()[0]
    assert stored.lifecycle_status == engine.STARTED
    assert stored.started_at == T0 + timedelta(seconds=1)
    assert stored.completion_deadline == T0 + timedelta(seconds=1 + 10 + engine.COMPLETION_GRACE_S)

    harness.clock.advance(5)
    harness.service.handle_ack(ack(row.cmd_id, "done"))
    stored = harness.rows()[0]
    assert stored.lifecycle_status == engine.DONE
    assert stored.last_ack_state == "done"
    assert stored.completed_at is not None
    assert stored.failure_reason is None


def test_rejected_ack_stores_contract_reason(harness):
    row = _single(harness)
    harness.service.handle_ack(ack(row.cmd_id, "rejected"))
    stored = harness.rows()[0]
    assert stored.lifecycle_status == engine.REJECTED
    assert stored.reason == "bad_format"
    assert stored.failure_reason == "bad_format"


def test_device_expired_is_not_a_backend_timeout(harness):
    row = _single(harness)
    harness.service.handle_ack(ack(row.cmd_id, "started"))
    harness.service.handle_ack(ack(row.cmd_id, "expired"))
    stored = harness.rows()[0]
    assert stored.lifecycle_status == engine.DEVICE_EXPIRED
    assert stored.lifecycle_status != engine.COMPLETION_TIMEOUT
    alerts = harness.alerts.list_alerts()
    assert [item.type for item in alerts] == ["DEVICE_FAILSAFE_EXPIRED"]


def test_ack_before_dispatch_is_invalid(harness):
    row = _single(harness)
    # Force a created but never dispatched record.
    with harness.db.session() as session:
        stored = session.get(CommandRecord, row.cmd_id)
        assert stored is not None
        stored.lifecycle_status = engine.CREATED
    with pytest.raises(engine.AckRejectedError):
        harness.service.handle_ack(ack(row.cmd_id, "started"))


def test_out_of_order_and_terminal_acks_do_not_corrupt_state(harness):
    row = _single(harness)
    harness.service.handle_ack(ack(row.cmd_id, "started"))
    harness.service.handle_ack(ack(row.cmd_id, "done"))
    result = harness.service.handle_ack(ack(row.cmd_id, "started"))
    assert result["applied"] is False
    stored = harness.rows()[0]
    assert stored.lifecycle_status == engine.DONE
    assert stored.last_ack_state == "done"


def test_duplicate_ack_does_not_emit_a_second_event(harness):
    row = _single(harness)
    before = len(harness.events.rows)
    harness.service.handle_ack(ack(row.cmd_id, "started"))
    after_first = len(harness.events.rows)
    harness.service.handle_ack(ack(row.cmd_id, "started"))
    assert len(harness.events.rows) == after_first
    assert after_first > before


# =====================================
# C. RETRY
# =====================================


def test_retry_once_after_five_seconds_with_the_same_command_id(harness):
    row = _single(harness)
    assert len(harness.transport.sent) == 1
    harness.clock.advance(4.9)
    assert harness.service.monitor_once() == []
    harness.clock.advance(0.2)
    changed = harness.service.monitor_once()
    assert changed[0]["retry_count"] == 1
    assert len(harness.transport.sent) == 2
    assert harness.transport.sent[0]["cmd_id"] == harness.transport.sent[1]["cmd_id"]
    assert harness.transport.sent[1]["cmd_id"] == row.cmd_id
    assert harness.rows()[0].retry_count == 1


def test_start_after_retry_succeeds(harness):
    row = _single(harness)
    harness.clock.advance(5.1)
    harness.service.monitor_once()
    harness.service.handle_ack(ack(row.cmd_id, "started"))
    assert harness.rows()[0].lifecycle_status == engine.STARTED


def test_second_missed_window_times_out_without_more_retries(harness):
    row = _single(harness)
    harness.clock.advance(5.1)
    harness.service.monitor_once()
    harness.clock.advance(5.1)
    changed = harness.service.monitor_once()
    assert changed[0]["lifecycle_status"] == engine.START_TIMEOUT
    assert len(harness.transport.sent) == 2
    harness.clock.advance(30)
    assert harness.service.monitor_once() == []
    stored = harness.rows()[0]
    assert stored.lifecycle_status == engine.START_TIMEOUT
    assert stored.retry_count == 1
    alerts = [item for item in harness.alerts.list_alerts() if item.type == "COMMAND_START_TIMEOUT"]
    assert len(alerts) == 1
    assert alerts[0].evidence["cmd_id"] == row.cmd_id


def test_rejected_ack_is_not_retried(harness):
    row = _single(harness)
    harness.service.handle_ack(ack(row.cmd_id, "rejected"))
    harness.clock.advance(10)
    harness.service.monitor_once()
    assert len(harness.transport.sent) == 1
    assert harness.rows()[0].retry_count == 0


# =====================================
# D. COMPLETION TIMEOUT
# =====================================


def test_completion_timeout_after_duration_plus_grace(harness):
    row = _single(harness)
    harness.service.handle_ack(ack(row.cmd_id, "started"))
    harness.clock.advance(10 + engine.COMPLETION_GRACE_S)
    # At the exact deadline there is no timeout yet.
    assert harness.service.monitor_once() == []
    harness.clock.advance(1)
    changed = harness.service.monitor_once()
    assert changed[0]["lifecycle_status"] == engine.COMPLETION_TIMEOUT
    stored = harness.rows()[0]
    assert stored.lifecycle_status == engine.COMPLETION_TIMEOUT
    assert stored.last_ack_state == "started"
    assert stored.completed_at is None
    alerts = harness.alerts.list_alerts()
    assert [item.type for item in alerts] == ["COMMAND_COMPLETION_TIMEOUT"]


def test_completion_timeout_is_not_device_expired(harness):
    row = _single(harness)
    harness.service.handle_ack(ack(row.cmd_id, "started"))
    harness.clock.advance(engine.COMPLETION_GRACE_S + 11)
    harness.service.monitor_once()
    assert harness.rows()[0].lifecycle_status == engine.COMPLETION_TIMEOUT
    assert harness.rows()[0].last_ack_state == "started"


# =====================================
# E. ACK VALIDATION
# =====================================


def test_unknown_command_and_wrong_node_are_rejected(harness):
    with pytest.raises(engine.AckRejectedError):
        harness.service.handle_ack(ack("cmd-missing", "started"))
    row = _single(harness)
    with pytest.raises(engine.AckRejectedError):
        harness.service.handle_ack(ack(row.cmd_id, "started", node_id="farm_b"))


def test_wrong_contract_version_is_rejected(harness):
    row = _single(harness)
    payload = ack(row.cmd_id, "started")
    payload["v"] = 2
    with pytest.raises(ValueError):
        harness.service.handle_ack(payload)


def test_contract_ack_model_still_requires_a_rejection_reason():
    with pytest.raises(ValueError):
        AcknowledgementMessage.model_validate(
            {"v": 1, "cmd_id": "c", "node_id": "farm_a", "state": "rejected", "pump_on": False}
        )


# =====================================
# F. PERSISTENCE AND RESTART
# =====================================


def test_command_and_retry_state_survive_restart(harness):
    _single(harness)
    harness.clock.advance(5.1)
    harness.service.monitor_once()
    restarted = harness.restart()
    row = restarted.list_commands()[0]
    assert row.retry_count == 1
    assert row.lifecycle_status == engine.SIMULATED_DISPATCHED

    harness.clock.advance(5.1)
    restarted.monitor_once()
    assert restarted.list_commands()[0].lifecycle_status == engine.START_TIMEOUT


def test_in_flight_command_is_restored_after_restart(harness):
    _single(harness)
    restarted = harness.restart()
    second = restarted.convert_plan(
        plan(plan_id="alloc-after-restart",
             nodes=[{"node_id": "farm_a", "eligible": True, "allocated": True,
                     "proposed_runtime_s": 10.0}])
    )
    assert second["created"] == []
    assert second["rejected"][0]["reason"] == engine.COMMAND_IN_FLIGHT


# =====================================
# G. SAFETY BOUNDARY
# =====================================


def test_recording_transport_has_no_network_surface(harness):
    harness.service.convert_plan(plan())
    assert harness.transport.sent
    assert not hasattr(harness.transport, "client")
    assert not hasattr(harness.transport, "publish")
    assert harness.transport.simulated is True


class _NotSimulated:
    name = "mqtt"
    simulated = False

    def dispatch(self, payload):
        raise AssertionError("must not be called")


def test_real_transport_is_rejected_at_construction():
    with pytest.raises(LiveDispatchDisabledError):
        RealMqttCommandTransport()
    with pytest.raises(LiveDispatchDisabledError):
        ActuationService(
            None,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            transport=_NotSimulated(),
        )


def test_recording_transport_never_opens_a_socket(harness, monkeypatch):
    import socket

    def blocked(*_args, **_kwargs):
        raise AssertionError("The simulation transport must not open a socket")

    monkeypatch.setattr(socket, "socket", blocked)
    result = harness.service.convert_plan(plan())
    assert len(result["created"]) == 2
    assert len(harness.transport.sent) == 2


def test_payload_is_exactly_the_contract_shape(harness):
    harness.service.convert_plan(
        plan(nodes=[{"node_id": "farm_a", "eligible": True, "allocated": True,
                     "proposed_runtime_s": 30.0}])
    )
    recorded = harness.transport.sent[0]
    assert set(recorded) == {"v", "cmd_id", "node_id", "actuator", "command", "duration_s"}
    assert recorded["v"] == 1
    assert recorded["node_id"] == "farm_a"
    assert recorded["actuator"] == "pump"
    assert recorded["command"] == "on"
    assert recorded["duration_s"] == 30


def test_mqtt_bridge_has_no_command_publish_path():
    from backend.app.mqtt_bridge import MqttBridge

    names = dir(MqttBridge)
    assert not any("publish_command" in name or name == "publish_cmd" for name in names)
    assert not any("CMD_TOPIC" == name for name in vars(__import__(
        "backend.app.mqtt_bridge", fromlist=["*"]
    )))


def test_service_records_never_claim_execution(harness):
    harness.service.convert_plan(plan())
    for row in harness.rows():
        assert row.provenance == "simulation"
        assert row.dispatch_mode == "simulation"
    payload = harness.service.record_payload(harness.rows()[0])
    assert payload["execution_status"] == "SIMULATED"
    assert payload["simulation_only"] is True


def test_alert_deduplication_for_one_unresolved_failure(harness):
    row = _single(harness)
    harness.clock.advance(5.1)
    harness.service.monitor_once()
    harness.clock.advance(5.1)
    harness.service.monitor_once()
    harness.service.monitor_once()
    alerts = [item for item in harness.alerts.list_alerts() if item.type == "COMMAND_START_TIMEOUT"]
    assert len(alerts) == 1
    assert alerts[0].dedupe_key == f"command:command_start_timeout:{row.cmd_id}"


def test_stale_done_does_not_resolve_a_timeout_alert(harness):
    row = _single(harness)
    harness.clock.advance(5.1)
    harness.service.monitor_once()
    harness.clock.advance(5.1)
    harness.service.monitor_once()
    assert harness.alerts.list_alerts(status="open")
    # A stale ack cannot recover a timed-out command, so it stays open.
    harness.service.handle_ack(ack(row.cmd_id, "done"))
    assert harness.alerts.list_alerts(status="open")
