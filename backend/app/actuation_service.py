"""Simulation-only command manager (S-12).

Converts a PREVIEW allocation plan into persisted command records, dispatches
them only through the recording transport, processes MQTT contract
acknowledgements, retries once and detects timeouts.

There is no live publisher and no path to the MQTT bridge. Any real transport is
rejected at construction. Nothing here changes a relay.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import func, select

from backend.app.actuation_transport import (
    RECORDING,
    SIMULATION,
    CommandTransport,
    DispatchResult,
    LiveDispatchDisabledError,
    RecordingCommandTransport,
)
from backend.app.alert_rules import (
    SEVERITY_CRITICAL,
    SEVERITY_WARNING,
    AlertCandidate,
)
from backend.app.db import Database
from backend.app.engine import actuation as engine
from backend.app.models import CommandRecord, utcnow
from backend.app.pack_config import load_allocation_policy, load_command_policy
from backend.app.state import WorldState

LOG = logging.getLogger("samanvay.actuation")

ACK_ALERT_TYPES = {
    "COMMAND_START_TIMEOUT": SEVERITY_CRITICAL,
    "COMMAND_COMPLETION_TIMEOUT": SEVERITY_CRITICAL,
    "COMMAND_REJECTED": SEVERITY_WARNING,
    "DEVICE_FAILSAFE_EXPIRED": SEVERITY_CRITICAL,
}


class EventSink(Protocol):
    def publish(self, event: str, data: Mapping[str, Any]) -> bool: ...


class AlertSink(Protocol):
    def apply_condition(self, candidate: AlertCandidate, *, active: bool = True): ...


def _epoch(value: datetime | None) -> float | None:
    if value is None:
        return None
    return float(value.replace(tzinfo=UTC).timestamp())


class ActuationService:
    """Owns the command lifecycle. Every dispatch is simulated."""

    def __init__(
        self,
        database: Database,
        state: WorldState,
        *,
        transport: CommandTransport | None = None,
        alerts: AlertSink | None = None,
        events: EventSink | None = None,
        clock=utcnow,  # noqa: ANN001 - Callable[[], datetime]
    ) -> None:
        chosen = transport or RecordingCommandTransport()
        if not getattr(chosen, "simulated", False):
            raise LiveDispatchDisabledError(
                "Only a simulation transport is allowed in S-12."
            )
        self.database = database
        self.state = state
        self.transport = chosen
        self.alerts = alerts
        self.events = events
        self.clock = clock
        self._lock = threading.RLock()

    @property
    def dispatch_mode(self) -> str:
        return SIMULATION

    # ------------------------------------------------------------------
    # Read helpers
    # ------------------------------------------------------------------
    def list_commands(
        self,
        *,
        node_id: str | None = None,
        lifecycle_status: str | None = None,
        limit: int = 100,
    ) -> list[CommandRecord]:
        statement = select(CommandRecord)
        if node_id is not None:
            statement = statement.where(CommandRecord.node_id == node_id)
        if lifecycle_status is not None:
            statement = statement.where(CommandRecord.lifecycle_status == lifecycle_status)
        statement = statement.order_by(CommandRecord.ts.desc(), CommandRecord.cmd_id).limit(limit)
        with self.database.session() as session:
            return list(session.scalars(statement))

    def get(self, cmd_id: str) -> CommandRecord | None:
        with self.database.session() as session:
            return session.get(CommandRecord, cmd_id)

    def status(self) -> dict[str, Any]:
        with self.database.session() as session:
            rows = session.execute(
                select(CommandRecord.lifecycle_status, func.count()).group_by(
                    CommandRecord.lifecycle_status
                )
            ).all()
            in_flight = session.scalar(
                select(func.count()).where(
                    CommandRecord.lifecycle_status.in_(sorted(engine.IN_FLIGHT_STATUSES))
                )
            )
        counts = {status: 0 for status in engine.LIFECYCLE_STATUSES}
        for status, count in rows:
            counts[status] = int(count)
        return {
            "simulation_only": True,
            "dispatch_mode": self.dispatch_mode,
            "transport": getattr(self.transport, "name", RECORDING),
            "transport_simulated": True,
            "in_flight": int(in_flight or 0),
            "counts": counts,
            "ack_window_s": engine.ACK_WINDOW_S,
            "completion_grace_s": engine.COMPLETION_GRACE_S,
            "max_retries": engine.MAX_RETRIES,
        }

    # ------------------------------------------------------------------
    # Command creation
    # ------------------------------------------------------------------
    def convert_plan(self, plan: Mapping[str, Any], *, dispatch: bool = True) -> dict[str, Any]:
        """Convert one PREVIEW plan into command records. Idempotent."""
        policy = load_allocation_policy(self.state.pack)
        max_duration = load_command_policy(self.state.pack).max_duration_s
        active = tuple(self.state.active_farm_ids)
        reserved = tuple(self.state.reserved_farm_ids)

        with self._lock, self.database.session() as session:
            plan_exists = (
                session.scalar(
                    select(func.count()).where(
                        CommandRecord.allocation_plan_id == str(plan.get("plan_id"))
                    )
                )
                or 0
            ) > 0
            in_flight = set(
                session.scalars(
                    select(CommandRecord.node_id).where(
                        CommandRecord.lifecycle_status.in_(sorted(engine.IN_FLIGHT_STATUSES))
                    )
                )
            )
            existing = set(
                session.scalars(
                    select(CommandRecord.cmd_id).where(
                        CommandRecord.allocation_plan_id == str(plan.get("plan_id"))
                    )
                )
            )

            result = engine.validate_plan(
                plan,
                policy=policy,
                max_duration_s=max_duration,
                active_node_ids=active,
                reserved_node_ids=reserved,
                in_flight_node_ids=in_flight,
                existing_cmd_ids=existing,
                plan_exists=plan_exists,
            )

            now = self.clock()
            created: list[CommandRecord] = []
            for draft in result.drafts:
                row = CommandRecord(
                    cmd_id=draft.cmd_id,
                    ts=now,
                    node_id=draft.node_id,
                    actuator=draft.actuator,
                    command=draft.command_type,
                    duration_s=draft.duration_s,
                    source="s12_allocator",
                    cycle_id=draft.allocation_plan_id,
                    state="pending",
                    reason=None,
                    allocation_plan_id=draft.allocation_plan_id,
                    dispatch_mode=SIMULATION,
                    lifecycle_status=engine.CREATED,
                    dispatch_attempts=0,
                    retry_count=0,
                    payload=draft.payload_json,
                    provenance=SIMULATION,
                )
                session.add(row)
                created.append(row)
            session.flush()
            created_ids = [row.cmd_id for row in created]
            rejected = [
                {"node_id": item.node_id, "reason": item.reason, "detail": item.detail}
                for item in result.rejected
            ]

        dispatched: list[dict[str, Any]] = []
        for cmd_id in created_ids:
            if dispatch:
                outcome = self.dispatch_simulated(cmd_id)
                if outcome is not None:
                    dispatched.append(outcome)
        return {
            "plan_id": result.plan_id,
            "created": created_ids,
            "dispatched": dispatched,
            "rejected": rejected,
            "simulation_only": True,
        }

    # ------------------------------------------------------------------
    # Simulated dispatch
    # ------------------------------------------------------------------
    def dispatch_simulated(self, cmd_id: str) -> dict[str, Any] | None:
        """Record one dispatch. Never reaches a broker or a device."""
        now = self.clock()
        with self._lock, self.database.session() as session:
            row = session.get(CommandRecord, cmd_id)
            if row is None:
                return None
            if row.provenance != SIMULATION or row.dispatch_mode != SIMULATION:
                raise LiveDispatchDisabledError("Only simulation commands can be dispatched.")
            if row.lifecycle_status != engine.CREATED:
                return self._payload(row)

        result: DispatchResult = self.transport.dispatch(
            {"v": 1, "cmd_id": row.cmd_id, "node_id": row.node_id,
             "actuator": row.actuator, "command": row.command,
             "duration_s": row.duration_s}
        )
        if not result.simulated or result.transport != RECORDING:
            raise LiveDispatchDisabledError("The transport did not confirm simulation.")

        with self._lock, self.database.session() as session:
            row = session.get(CommandRecord, cmd_id)
            if row is None:
                return None
            row.lifecycle_status = engine.SIMULATED_DISPATCHED
            row.dispatch_attempts = int(row.dispatch_attempts or 0) + 1
            row.last_dispatch_at = now
            row.updated = now
            session.flush()
            payload = self._payload(row)

        self._publish("command", payload)
        self._publish("command_update", payload)
        return payload

    # ------------------------------------------------------------------
    # OFF (representation only)
    # ------------------------------------------------------------------
    def create_off_command(self, node_id: str, actuator: str) -> dict[str, Any] | None:
        """Create a simulated immediate OFF for one actuator.

        OFF is allowed while an ON is in flight because it is a stop request.
        No API route exposes this, and it cannot reach hardware.
        """
        now = self.clock()
        draft = engine.off_draft(
            node_id=node_id, actuator=actuator, now_label=f"{_epoch(now):.0f}"
        )
        with self._lock, self.database.session() as session:
            if session.get(CommandRecord, draft.cmd_id) is not None:
                return None
            session.add(
                CommandRecord(
                    cmd_id=draft.cmd_id,
                    ts=now,
                    node_id=draft.node_id,
                    actuator=draft.actuator,
                    command="off",
                    duration_s=None,
                    source="s12_simulation",
                    cycle_id=draft.allocation_plan_id,
                    state="pending",
                    allocation_plan_id=draft.allocation_plan_id,
                    dispatch_mode=SIMULATION,
                    lifecycle_status=engine.CREATED,
                    dispatch_attempts=0,
                    retry_count=0,
                    payload=draft.payload_json,
                    provenance=SIMULATION,
                )
            )
        self.dispatch_simulated(draft.cmd_id)
        row = self.get(draft.cmd_id)
        return self._payload(row) if row is not None else None

    # ------------------------------------------------------------------
    # Acknowledgement processing
    # ------------------------------------------------------------------
    def handle_ack(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Validate one MQTT contract ack and apply the lifecycle change."""
        from backend.app.schemas import AcknowledgementMessage

        ack = AcknowledgementMessage.model_validate(dict(payload))
        now = self.clock()
        with self._lock, self.database.session() as session:
            row = session.get(CommandRecord, ack.cmd_id)
            if row is None:
                raise engine.AckRejectedError("UNKNOWN_COMMAND", "Unknown command ID.")
            if row.node_id != ack.node_id:
                raise engine.AckRejectedError("NODE_MISMATCH", "Ack node does not match.")
            if row.provenance != SIMULATION:
                raise engine.AckRejectedError(
                    "NOT_SIMULATED", "Only simulated commands accept simulated acks."
                )

            decision, next_status = engine.evaluate_ack(
                getattr(row, "lifecycle_status", engine.CREATED), ack.state
            )
            if decision == "invalid":
                raise engine.AckRejectedError(
                    "INVALID_TRANSITION",
                    f"State {ack.state!r} cannot follow {row.lifecycle_status!r}.",
                )
            if decision in ("duplicate", "stale"):
                return {
                    "cmd_id": row.cmd_id,
                    "state": ack.state,
                    "accepted": True,
                    "applied": False,
                    "duplicate": True,
                    "simulation_only": True,
                }

            row.lifecycle_status = next_status
            row.last_ack_state = ack.state
            row.last_ack_at = now
            row.state = ack.state
            row.reason = ack.reason
            row.updated = now
            if ack.state == "started":
                row.started_at = now
                row.completion_deadline = _datetime(
                    engine.completion_deadline(_epoch(now) or 0.0, row.duration_s)
                )
                row.failure_reason = None
            elif ack.state == "done":
                row.completed_at = now
                row.failure_reason = None
            elif ack.state == "rejected":
                row.failure_reason = ack.reason or "rejected"
            session.flush()
            record = self._payload(row)

        if ack.state == "done":
            self._resolve_command_alerts(ack.cmd_id)
        elif next_status in (engine.REJECTED, engine.DEVICE_EXPIRED):
            self._raise_command_alert(record, next_status)

        self._publish(
            "ack",
            {
                "cmd_id": ack.cmd_id,
                "node_id": ack.node_id,
                "state": ack.state,
                "pump_on": False,
                "simulated": True,
                "reason": ack.reason,
            },
        )
        self._publish("command_update", record)
        return {**record, "accepted": True, "applied": True, "simulation_only": True}

    # ------------------------------------------------------------------
    # Monitoring: retry and timeouts
    # ------------------------------------------------------------------
    def monitor_once(self) -> list[dict[str, Any]]:
        """Evaluate persisted commands with the injected clock. Idempotent."""
        now = self.clock()
        now_epoch = _epoch(now) or 0.0
        changed: list[dict[str, Any]] = []
        with self.database.session() as session:
            rows = list(
                session.scalars(
                    select(CommandRecord).where(
                        CommandRecord.lifecycle_status.in_(
                            [engine.SIMULATED_DISPATCHED, engine.STARTED]
                        )
                    )
                )
            )

        for row in rows:
            lifecycle = row.lifecycle_status
            retry_count = int(row.retry_count or 0)
            last_dispatch = _epoch(row.last_dispatch_at)

            if engine.retry_due(
                lifecycle=lifecycle,
                retry_count=retry_count,
                last_dispatch_epoch=last_dispatch,
                now_epoch=now_epoch,
            ) and self._still_eligible(row):
                if self._retry(row.cmd_id, now):
                    changed.append(
                        {
                            "cmd_id": row.cmd_id,
                            "lifecycle_status": engine.SIMULATED_DISPATCHED,
                            "retry_count": retry_count + 1,
                        }
                    )
                continue

            if engine.start_timeout_due(
                lifecycle=lifecycle,
                retry_count=retry_count,
                last_dispatch_epoch=last_dispatch,
                now_epoch=now_epoch,
            ):
                outcome = self._timeout(
                    row.cmd_id, engine.START_TIMEOUT, "No started acknowledgement after one retry."
                )
                if outcome:
                    changed.append(outcome)
                continue

            if engine.completion_timeout_due(
                lifecycle=lifecycle,
                deadline_epoch=_epoch(row.completion_deadline),
                now_epoch=now_epoch,
            ):
                outcome = self._timeout(
                    row.cmd_id,
                    engine.COMPLETION_TIMEOUT,
                    "No done acknowledgement before the completion deadline.",
                )
                if outcome:
                    changed.append(outcome)

        return changed

    def _still_eligible(self, row: CommandRecord) -> bool:
        return (
            row.lifecycle_status == engine.SIMULATED_DISPATCHED
            and row.node_id in set(self.state.active_farm_ids)
            and row.node_id not in set(self.state.reserved_farm_ids)
        )

    def _retry(self, cmd_id: str, now: datetime) -> bool:
        with self.database.session() as session:
            row = session.get(CommandRecord, cmd_id)
            if row is None or row.lifecycle_status != engine.SIMULATED_DISPATCHED:
                return False
            if int(row.retry_count or 0) >= engine.MAX_RETRIES:
                return False
            row.retry_count = int(row.retry_count or 0) + 1
            row.dispatch_attempts = int(row.dispatch_attempts or 0) + 1
            row.last_dispatch_at = now
            row.updated = now
            session.flush()
            payload = self._payload(row)

        result = self.transport.dispatch(
            {"v": 1, "cmd_id": cmd_id, "node_id": payload["node_id"],
             "actuator": payload["actuator"], "command": payload["command"],
             "duration_s": payload["duration_s"]}
        )
        if not result.simulated:
            raise LiveDispatchDisabledError("The transport did not confirm simulation.")
        self._publish("command_update", payload)
        return True

    def _timeout(self, cmd_id: str, status: str, detail: str) -> dict[str, Any] | None:
        now = self.clock()
        with self._lock, self.database.session() as session:
            row = session.get(CommandRecord, cmd_id)
            if row is None or row.lifecycle_status not in (
                engine.SIMULATED_DISPATCHED,
                engine.STARTED,
            ):
                return None
            row.lifecycle_status = status
            row.failure_reason = detail
            row.updated = now
            session.flush()
            payload = self._payload(row)

        self._raise_command_alert(payload, status)
        self._publish("command_update", payload)
        return {"cmd_id": cmd_id, "lifecycle_status": status, "failure_reason": detail}

    # ------------------------------------------------------------------
    # Alerts
    # ------------------------------------------------------------------
    def _raise_command_alert(self, record: Mapping[str, Any], status: str) -> None:
        if self.alerts is None:
            return
        alert_type = engine.alert_for(status)
        if not alert_type:
            return
        severity = ACK_ALERT_TYPES.get(alert_type, SEVERITY_WARNING)
        cmd_id = str(record.get("cmd_id"))
        candidate = AlertCandidate(
            type=alert_type,
            severity=severity,
            dedupe_key=f"command:{alert_type.lower()}:{cmd_id}",
            node_id=record.get("node_id"),
            title=f"Command {cmd_id} {status.replace('_', ' ').lower()}",
            description=(
                f"Simulated command {cmd_id} for {record.get('node_id')} ended as {status}. "
                f"Last acknowledgement: {record.get('last_ack_state') or 'none'}."
            ),
            suggested_action=(
                "Review the simulation command in the Control page. "
                "Do not treat this as hardware telemetry."
            ),
            source=f"rule.{alert_type.lower()}.v1",
            evidence={
                "cmd_id": cmd_id,
                "node_id": record.get("node_id"),
                "command": record.get("command"),
                "last_ack_state": record.get("last_ack_state"),
                "retry_count": record.get("retry_count", 0),
                "timeout_at": _epoch(self.clock()),
                "failure_reason": record.get("failure_reason"),
                "provenance": SIMULATION,
            },
            provenance=SIMULATION,
        )
        try:
            self.alerts.apply_condition(candidate, active=True)
        except Exception:  # noqa: BLE001 - alerting must not break the lifecycle
            LOG.exception("Command alert could not be stored for %s", cmd_id)

    def _resolve_command_alerts(self, cmd_id: str) -> None:
        if self.alerts is None:
            return
        for alert_type in ACK_ALERT_TYPES:
            candidate = AlertCandidate(
                type=alert_type,
                severity=SEVERITY_WARNING,
                dedupe_key=f"command:{alert_type.lower()}:{cmd_id}",
                title="",
                description="",
                suggested_action="",
                source="",
                provenance=SIMULATION,
            )
            try:
                self.alerts.apply_condition(candidate, active=False)
            except Exception:  # noqa: BLE001
                LOG.exception("Command alert could not be resolved for %s", cmd_id)

    # ------------------------------------------------------------------
    def _publish(self, event: str, payload: Mapping[str, Any]) -> None:
        if self.events is None:
            return
        try:
            self.events.publish(event, dict(payload))
        except Exception:  # noqa: BLE001
            LOG.exception("Command event publish failed: %s", event)

    @classmethod
    def record_payload(cls, row: CommandRecord) -> dict[str, Any]:
        """Public JSON payload for REST responses."""
        return cls._payload(row)

    @staticmethod
    def _payload(row: CommandRecord | None) -> dict[str, Any]:
        assert row is not None
        return {
            "cmd_id": row.cmd_id,
            "node_id": row.node_id,
            "actuator": row.actuator,
            "command": row.command,
            "duration_s": row.duration_s,
            "allocation_plan_id": row.allocation_plan_id,
            "created_at": _epoch(row.ts),
            "lifecycle_status": row.lifecycle_status,
            "last_ack_state": row.last_ack_state,
            "last_ack_at": _epoch(row.last_ack_at),
            "dispatch_mode": row.dispatch_mode,
            "dispatch_attempts": int(row.dispatch_attempts or 0),
            "retry_count": int(row.retry_count or 0),
            "last_dispatch_at": _epoch(row.last_dispatch_at),
            "started_at": _epoch(row.started_at),
            "completed_at": _epoch(row.completed_at),
            "completion_deadline": _epoch(row.completion_deadline),
            "failure_reason": row.failure_reason,
            "provenance": row.provenance,
            "execution_status": "SIMULATED",
            "simulation_only": True,
        }


def _datetime(epoch: float | None) -> datetime | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, UTC).replace(tzinfo=None)


class ActuationMonitor:
    """Small periodic monitor. Simulation only, one thread, clean stop."""

    def __init__(self, service: ActuationService, *, interval_s: float = 1.0) -> None:
        self.service = service
        self.interval_s = interval_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="samanvay-command-monitor", daemon=True
        )
        self._thread.start()
        LOG.info("Command monitor started (simulation only, interval %.1fs)", self.interval_s)

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(timeout=5)
        LOG.info("Command monitor stopped")

    def tick(self) -> list[dict[str, Any]]:
        try:
            return self.service.monitor_once()
        except Exception:  # noqa: BLE001
            LOG.exception("Command monitor tick failed")
            return []

    def _loop(self) -> None:
        # Evaluate once at startup, so persisted in-flight commands recover.
        while not self._stop.is_set():
            self.tick()
            if self._stop.wait(self.interval_s):
                break
