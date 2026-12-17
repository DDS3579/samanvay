"""Simulation-only command manager (S-12).

Converts a PREVIEW allocation plan into persisted command records, dispatches
them only through the recording transport, processes MQTT contract
acknowledgements, retries once and detects timeouts.

There is no live publisher and no path to the MQTT bridge. Any real transport is
rejected at construction. Nothing here changes a relay.
"""

from __future__ import annotations

import hashlib
import json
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
from backend.app.engine import safety as safety_engine
from backend.app.models import CommandRecord, utcnow
from backend.app.pack_config import load_allocation_policy, load_command_policy
from backend.app.safety_service import (
    SOURCE_ORIGINS,
    FailClosedSafetyGateway,
    SafetyGateway,
    SafetyService,
)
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
        safety: SafetyGateway | None = None,
        control: Any | None = None,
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
        # Fail-closed default: an ON command cannot dispatch without the S-14
        # gateway. Production wiring injects the real SafetyService; if none is
        # supplied, a default SafetyService still uses UNKNOWN kill-switch state
        # and live context so ON blocks fail closed and evaluations are audited.
        if safety is None and database is not None and state is not None:
            safety = SafetyService(
                database,
                state,
                alerts=alerts,
                events=events,
                clock=clock,
                provenance="UNKNOWN",
            )
        self.safety: SafetyGateway = safety or FailClosedSafetyGateway()
        self.control = control
        self._lock = threading.RLock()

    def set_control_gate(self, control: Any | None) -> None:
        self.control = control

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
        blocked: list[dict[str, Any]] = []
        for cmd_id in created_ids:
            if dispatch:
                outcome = self.dispatch_simulated(cmd_id)
                if outcome is not None:
                    if outcome.get("safety_outcome") == safety_engine.OUTCOME_BLOCK or str(
                        outcome.get("failure_reason") or ""
                    ).startswith("CONTROL_BLOCK:"):
                        blocked.append(outcome)
                    else:
                        dispatched.append(outcome)
        return {
            "plan_id": result.plan_id,
            "created": created_ids,
            "dispatched": dispatched,
            "blocked": blocked,
            "rejected": rejected,
            "simulation_only": True,
        }

    # ------------------------------------------------------------------
    # Simulated dispatch
    # ------------------------------------------------------------------
    def _safety_request(self, row: CommandRecord) -> safety_engine.SafetyCommandRequest:
        origin = SOURCE_ORIGINS.get(row.source, row.source)
        return safety_engine.SafetyCommandRequest(
            command_id=row.cmd_id,
            node_id=row.node_id,
            actuator=row.actuator,
            command=row.command,
            requested_duration_s=row.duration_s if row.command == "on" else None,
            # No database source can claim the trusted manual exception.
            origin=origin,
            origin_trusted=bool(getattr(row, "origin_trusted", False)),
        )

    @staticmethod
    def _blocked_reason(result: safety_engine.SafetyResult) -> str:
        detail = ", ".join(result.reason_codes) or ", ".join(result.failed_rule_ids)
        return f"SAFETY_BLOCK: {detail}"[:480]

    def _mark_safety_dispatch(self, evaluation_id: str | None, outcome: str) -> None:
        if evaluation_id is None:
            return
        marker = getattr(self.safety, "mark_dispatch", None)
        if marker is None:
            return
        try:
            marker(evaluation_id, outcome)
        except Exception:  # noqa: BLE001 - audit update must not alter dispatch
            LOG.exception("Safety dispatch outcome update failed for %s", evaluation_id)

    def _control_block(
        self, cmd_id: str, code: str, detail: str | None, evaluation_id: str | None
    ) -> dict[str, Any] | None:
        """Cancel an ON command that S-14 allowed but the control plane refuses."""
        now = self.clock()
        with self.database.session() as session:
            row = session.get(CommandRecord, cmd_id)
            if row is None:
                return None
            row.lifecycle_status = engine.CANCELLED
            row.failure_reason = f"CONTROL_BLOCK: {code}"[:120]
            row.updated = now
            session.flush()
            payload = self._payload(row)
        if evaluation_id:
            self._mark_safety_dispatch(evaluation_id, "CONTROL_BLOCKED")
        self._publish("command_update", payload)
        return payload

    def dispatch_simulated(self, cmd_id: str) -> dict[str, Any] | None:
        """Evaluate through S-14 then record one simulated dispatch.

        Never reaches a hardware broker or a device. A BLOCK marks the command
        CANCELLED, keeps it undispatched and returns it for auditing.
        """
        with self._lock:
            with self.database.session() as session:
                row = session.get(CommandRecord, cmd_id)
                if row is None:
                    return None
                if row.provenance != SIMULATION or row.dispatch_mode != SIMULATION:
                    raise LiveDispatchDisabledError("Only simulation commands can be dispatched.")
                if row.lifecycle_status != engine.CREATED:
                    return self._payload(row)
                request = self._safety_request(row)
                source = row.source or "automatic"

            # Single safety gateway. The evaluation and reservation update are
            # committed inside SafetyService before this call returns.
            safety_result = self.safety.authorize(request)
            now = self.clock()
            if safety_result.outcome == safety_engine.OUTCOME_BLOCK:
                with self.database.session() as session:
                    row = session.get(CommandRecord, cmd_id)
                    if row is None:
                        return None
                    row.lifecycle_status = engine.CANCELLED
                    row.failure_reason = self._blocked_reason(safety_result)
                    row.safety_evaluation_id = safety_result.evaluation_id
                    row.safety_outcome = safety_result.outcome
                    row.updated = now
                    session.flush()
                    payload = self._payload(row)
                self._mark_safety_dispatch(safety_result.evaluation_id, "BLOCKED")
                self._publish("command_update", payload)
                return payload

            if request.command == "on" and self.control is not None:
                allowed, code, detail = self.control.authorize_command(
                    source=source, command="on", node_id=request.node_id
                )
                if not allowed:
                    return self._control_block(
                        cmd_id,
                        code or "CONTROL_BLOCK",
                        detail,
                        safety_result.evaluation_id,
                    )

            with self.database.session() as session:
                row = session.get(CommandRecord, cmd_id)
                if row is None:
                    return None
                if row.lifecycle_status != engine.CREATED:
                    return self._payload(row)
                # SafetyService has already applied CLAMP to duration_s and
                # payload. Build the transport payload from the stored row.
                dispatch_payload = {
                    "v": 1,
                    "cmd_id": row.cmd_id,
                    "node_id": row.node_id,
                    "actuator": row.actuator,
                    "command": row.command,
                    "duration_s": row.duration_s,
                }
                row.lifecycle_status = engine.SIMULATED_DISPATCHED
                row.dispatch_attempts = int(row.dispatch_attempts or 0) + 1
                row.last_dispatch_at = now
                row.updated = now
                row.safety_evaluation_id = safety_result.evaluation_id
                row.safety_outcome = safety_result.outcome
                session.flush()

            try:
                result: DispatchResult = self.transport.dispatch(dispatch_payload)
            except Exception:
                self._revert_dispatch(cmd_id)
                self._mark_safety_dispatch(
                    safety_result.evaluation_id, "DISPATCH_FAILED"
                )
                raise
            if not result.simulated or result.transport != getattr(
                self.transport, "name", RECORDING
            ):
                self._revert_dispatch(cmd_id)
                self._mark_safety_dispatch(
                    safety_result.evaluation_id, "DISPATCH_FAILED"
                )
                raise LiveDispatchDisabledError("The transport did not confirm simulation.")

            self._mark_safety_dispatch(
                safety_result.evaluation_id, "DISPATCHED_SIMULATED"
            )
            with self.database.session() as session:
                row = session.get(CommandRecord, cmd_id)
                if row is None:
                    return None
                payload = self._payload(row)

            self._publish("command", payload)
            self._publish("command_update", payload)
            return payload

    def _revert_dispatch(self, cmd_id: str) -> None:
        now = self.clock()
        with self._lock, self.database.session() as session:
            row = session.get(CommandRecord, cmd_id)
            if row is None or row.lifecycle_status != engine.SIMULATED_DISPATCHED:
                return
            row.lifecycle_status = engine.CREATED
            row.dispatch_attempts = max(0, int(row.dispatch_attempts or 0) - 1)
            row.last_dispatch_at = None
            row.updated = now
            session.flush()

    # ------------------------------------------------------------------
    # OFF (representation only)
    # ------------------------------------------------------------------
    def create_off_command(
        self,
        node_id: str,
        actuator: str,
        *,
        request_id: str | None = None,
        source: str = "s12_simulation",
    ) -> dict[str, Any] | None:
        """Create a simulated immediate OFF for one actuator.

        OFF is allowed while an ON is in flight because it is a stop request.
        It remains permitted while the kill switch is active. No API route
        exposes direct OFF execution, and it cannot reach hardware.
        """
        now = self.clock()
        draft = engine.off_draft(
            node_id=node_id, actuator=actuator, now_label=f"{_epoch(now):.0f}"
        )
        cmd_id = draft.cmd_id
        if request_id:
            cmd_id = "off-" + hashlib.sha256(request_id.encode("utf-8")).hexdigest()[:16]
            with self.database.session() as session:
                existing = session.scalars(
                    select(CommandRecord).where(CommandRecord.request_id == request_id)
                ).first()
                if existing is not None:
                    return {**self._payload(existing), "idempotent": True}
        with self._lock, self.database.session() as session:
            if session.get(CommandRecord, cmd_id) is not None:
                row = session.get(CommandRecord, cmd_id)
                return {**self._payload(row), "idempotent": True} if row else None
            payload = json.dumps(
                {
                    "v": 1,
                    "cmd_id": cmd_id,
                    "node_id": node_id,
                    "actuator": actuator,
                    "command": "off",
                },
                sort_keys=True,
                separators=(",", ":"),
            )
            session.add(
                CommandRecord(
                    cmd_id=cmd_id,
                    ts=now,
                    node_id=draft.node_id,
                    actuator=draft.actuator,
                    command="off",
                    duration_s=None,
                    source=source,
                    cycle_id=draft.allocation_plan_id,
                    state="pending",
                    allocation_plan_id=draft.allocation_plan_id,
                    dispatch_mode=SIMULATION,
                    lifecycle_status=engine.CREATED,
                    dispatch_attempts=0,
                    retry_count=0,
                    payload=payload,
                    provenance=SIMULATION,
                    request_id=request_id,
                    origin_trusted=False,
                )
            )
        self.dispatch_simulated(cmd_id)
        row = self.get(cmd_id)
        return self._payload(row) if row is not None else None

    def create_manual_command(
        self,
        *,
        node_id: str,
        duration_s: int,
        request_id: str,
        actor: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Create and dispatch one bounded manual simulated ON command.

        Idempotent by request_id. The command enters the normal S-12 row and
        passes the S-14 safety gateway. No caller can inject safety flags.
        """
        node = (node_id or "").strip()
        request_key = (request_id or "").strip()
        if not request_key:
            raise ValueError("request_id is required.")
        if node not in set(self.state.active_farm_ids):
            raise ValueError(f"Unknown or inactive target: {node!r}")
        if node in set(self.state.reserved_farm_ids):
            raise ValueError(f"Reserved target cannot receive commands: {node!r}")
        policy = load_command_policy(self.state.pack)
        limit = min(60.0, float(policy.max_duration_s or 60.0))
        if isinstance(duration_s, bool) or not isinstance(duration_s, int):
            raise ValueError("duration_s must be an integer.")
        if duration_s < 1 or duration_s > limit:
            raise ValueError(f"duration_s must be between 1 and {int(limit)} seconds.")
        with self.database.session() as session:
            existing = session.scalars(
                select(CommandRecord).where(CommandRecord.request_id == request_key)
            ).first()
            if existing is not None:
                payload = self._payload(existing)
                return self._manual_result(payload, idempotent=True)
        cmd_id = "manual-" + hashlib.sha256(request_key.encode("utf-8")).hexdigest()[:16]
        now = self.clock()
        wire = {
            "v": 1,
            "cmd_id": cmd_id,
            "node_id": node,
            "actuator": "pump",
            "command": "on",
            "duration_s": duration_s,
        }
        with self._lock, self.database.session() as session:
            existing = session.scalars(
                select(CommandRecord).where(CommandRecord.request_id == request_key)
            ).first()
            if existing is not None:
                payload = self._payload(existing)
                return self._manual_result(payload, idempotent=True)
            session.add(
                CommandRecord(
                    cmd_id=cmd_id,
                    ts=now,
                    node_id=node,
                    actuator="pump",
                    command="on",
                    duration_s=duration_s,
                    source="manual",
                    cycle_id=f"manual:{request_key}",
                    state="pending",
                    allocation_plan_id=f"manual:{request_key}",
                    dispatch_mode=SIMULATION,
                    lifecycle_status=engine.CREATED,
                    dispatch_attempts=0,
                    retry_count=0,
                    payload=json.dumps(wire, sort_keys=True, separators=(",", ":")),
                    provenance=SIMULATION,
                    request_id=request_key,
                    origin_trusted=True,
                    reason=(reason or actor or "manual_request")[:32],
                )
            )
        payload = self.dispatch_simulated(cmd_id)
        if payload is None:
            raise ValueError("Manual command could not be created.")
        return self._manual_result(payload, idempotent=False)

    @staticmethod
    def _manual_result(payload: dict[str, Any], *, idempotent: bool) -> dict[str, Any]:
        outcome = payload.get("safety_outcome")
        lifecycle = payload.get("lifecycle_status")
        blocked_reason = payload.get("failure_reason")
        return {
            "accepted": True,
            "idempotent": idempotent,
            "safety_outcome": outcome,
            "lifecycle_status": lifecycle,
            "blocked_reason": blocked_reason,
            "dispatched": lifecycle == engine.SIMULATED_DISPATCHED,
            "command": payload,
            "simulation_only": True,
        }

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
        with self._lock:
            with self.database.session() as session:
                row = session.get(CommandRecord, cmd_id)
                if row is None or row.lifecycle_status != engine.SIMULATED_DISPATCHED:
                    return False
                if int(row.retry_count or 0) >= engine.MAX_RETRIES:
                    return False
                request = self._safety_request(row)
                source = row.source or "automatic"

            # Retry must re-evaluate against current context. It never reuses
            # the earlier result and never bypasses the gateway.
            safety_result = self.safety.authorize(request)
            if safety_result.outcome == safety_engine.OUTCOME_BLOCK:
                cancel_now = self.clock()
                with self.database.session() as session:
                    row = session.get(CommandRecord, cmd_id)
                    if row is None:
                        return False
                    row.lifecycle_status = engine.CANCELLED
                    row.failure_reason = self._blocked_reason(safety_result)
                    row.safety_evaluation_id = safety_result.evaluation_id
                    row.safety_outcome = safety_result.outcome
                    row.updated = cancel_now
                    session.flush()
                    cancelled = self._payload(row)
                self._mark_safety_dispatch(safety_result.evaluation_id, "BLOCKED")
                self._publish("command_update", cancelled)
                return False

            if request.command == "on" and self.control is not None:
                allowed, code, detail = self.control.authorize_command(
                    source=source, command="on", node_id=request.node_id
                )
                if not allowed:
                    self._control_block(
                        cmd_id,
                        code or "CONTROL_BLOCK",
                        detail,
                        safety_result.evaluation_id,
                    )
                    return False

            with self.database.session() as session:
                row = session.get(CommandRecord, cmd_id)
                if row is None or row.lifecycle_status != engine.SIMULATED_DISPATCHED:
                    return False
                row.retry_count = int(row.retry_count or 0) + 1
                row.dispatch_attempts = int(row.dispatch_attempts or 0) + 1
                row.last_dispatch_at = now
                row.updated = now
                row.safety_evaluation_id = safety_result.evaluation_id
                row.safety_outcome = safety_result.outcome
                session.flush()
                payload = self._payload(row)

            try:
                result = self.transport.dispatch(
                    {"v": 1, "cmd_id": cmd_id, "node_id": payload["node_id"],
                     "actuator": payload["actuator"], "command": payload["command"],
                     "duration_s": payload["duration_s"]}
                )
            except Exception:
                self._mark_safety_dispatch(
                    safety_result.evaluation_id, "DISPATCH_FAILED"
                )
                raise
            if not result.simulated or result.transport != getattr(
                self.transport, "name", RECORDING
            ):
                self._mark_safety_dispatch(
                    safety_result.evaluation_id, "DISPATCH_FAILED"
                )
                raise LiveDispatchDisabledError("The transport did not confirm simulation.")
            self._mark_safety_dispatch(
                safety_result.evaluation_id, "DISPATCHED_SIMULATED_RETRY"
            )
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
            "request_id": getattr(row, "request_id", None),
            "safety_evaluation_id": getattr(row, "safety_evaluation_id", None),
            "safety_outcome": getattr(row, "safety_outcome", None),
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
