"""Deterministic command lifecycle engine (S-12).

Pure functions only: no database, no MQTT, no clock and no network. The service
layer persists the results and the simulation transport records them.

Every command in this milestone is SIMULATED. Nothing here can publish to a
broker or move a relay.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from backend.app.engine.allocator import AllocationPolicy
from backend.app.schemas import CommandMessage

ACTUATION_VERSION = "1.0.0"

#: Local lifecycle status. Separate from the MQTT acknowledgement state.
CREATED = "CREATED"
SIMULATED_DISPATCHED = "SIMULATED_DISPATCHED"
RECEIVED = "RECEIVED"
STARTED = "STARTED"
DONE = "DONE"
REJECTED = "REJECTED"
DEVICE_EXPIRED = "DEVICE_EXPIRED"
START_TIMEOUT = "START_TIMEOUT"
COMPLETION_TIMEOUT = "COMPLETION_TIMEOUT"
CANCELLED = "CANCELLED"

LIFECYCLE_STATUSES: tuple[str, ...] = (
    CREATED,
    SIMULATED_DISPATCHED,
    RECEIVED,
    STARTED,
    DONE,
    REJECTED,
    DEVICE_EXPIRED,
    START_TIMEOUT,
    COMPLETION_TIMEOUT,
    CANCELLED,
)

#: A command with one of these statuses is in flight for its node/actuator.
IN_FLIGHT_STATUSES: frozenset[str] = frozenset(
    {CREATED, SIMULATED_DISPATCHED, RECEIVED, STARTED}
)
TERMINAL_STATUSES: frozenset[str] = frozenset(
    {DONE, REJECTED, DEVICE_EXPIRED, START_TIMEOUT, COMPLETION_TIMEOUT, CANCELLED}
)

ACK_STATES: tuple[str, ...] = ("received", "started", "done", "rejected", "expired")

SIMULATION = "simulation"
RECORDING_TRANSPORT = "recording"
#: Contract v1.0 defines the actuator field as the literal "pump". The pack's
#: actuator id selects the device; the payload keeps the contract value.
CONTRACT_ACTUATOR = "pump"

#: S-12 retry rule: one retry after this window without `started`.
ACK_WINDOW_S = 5.0
#: S-12 completion grace after the timed run.
COMPLETION_GRACE_S = 10.0
MAX_RETRIES = 1
MIN_DURATION_S = 1
DRIFT_TOLERANCE_S = 1e-6

# Reasons for a rejected plan item.
PLAN_NOT_PREVIEW = "PLAN_NOT_PREVIEW"
PLAN_INVALID = "PLAN_INVALID"
NODE_NOT_ACTIVE = "NODE_NOT_ACTIVE"
NODE_RESERVED = "NODE_RESERVED"
NOT_ELIGIBLE = "NOT_ELIGIBLE"
NOT_ALLOCATED = "NOT_ALLOCATED"
MISSING_RUNTIME = "MISSING_RUNTIME"
DURATION_INVALID = "DURATION_INVALID"
DURATION_EXCEEDS_MAX = "DURATION_EXCEEDS_MAX"
ACTUATOR_MISMATCH = "ACTUATOR_MISMATCH"
COMMAND_IN_FLIGHT = "COMMAND_IN_FLIGHT"
PLAN_ALREADY_CONVERTED = "PLAN_ALREADY_CONVERTED"


class PlanRejectedError(ValueError):
    """The whole plan cannot produce commands."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class AckRejectedError(ValueError):
    """One acknowledgement was rejected. It never changes stored state."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# =====================================
# COMMAND RECORD INPUTS
# =====================================


@dataclass(frozen=True)
class CommandDraft:
    """One validated logical command, before persistence."""

    cmd_id: str
    node_id: str
    actuator: str
    command_type: str
    duration_s: int | None
    allocation_plan_id: str
    payload: dict[str, Any]

    @property
    def payload_json(self) -> str:
        return canonical_payload(self.payload)


@dataclass(frozen=True)
class RejectedItem:
    node_id: str
    reason: str
    detail: str | None = None


@dataclass(frozen=True)
class PlanCommands:
    plan_id: str
    drafts: list[CommandDraft] = field(default_factory=list)
    rejected: list[RejectedItem] = field(default_factory=list)


def canonical_payload(payload: Mapping[str, Any]) -> str:
    return json.dumps(dict(payload), sort_keys=True, separators=(",", ":"))


def command_id_for(plan_id: str, node_id: str, actuator: str, command_type: str) -> str:
    """Stable command identity. Reprocessing one plan gives the same IDs."""
    material = f"{plan_id}|{node_id}|{actuator}|{command_type}"
    return "cmd-" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def _duration(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number) or number <= 0.0:
        return None
    seconds = int(math.floor(number + 0.5))
    return seconds if seconds >= MIN_DURATION_S else None


def build_payload(
    *,
    cmd_id: str,
    node_id: str,
    actuator: str,
    command_type: str,
    duration_s: int | None,
) -> dict[str, Any]:
    """Validate and serialize through the contract model. No second format."""
    message = CommandMessage(
        v=1,
        cmd_id=cmd_id,
        node_id=node_id,  # type: ignore[arg-type]
        actuator=actuator,  # type: ignore[arg-type]
        command=command_type,  # type: ignore[arg-type]
        duration_s=duration_s,
    )
    return message.model_dump()


# =====================================
# PLAN VALIDATION
# =====================================


def validate_plan(
    plan: Mapping[str, Any],
    *,
    policy: AllocationPolicy,
    max_duration_s: float | None,
    active_node_ids: Sequence[str] | frozenset[str],
    reserved_node_ids: Sequence[str] | frozenset[str],
    in_flight_node_ids: Sequence[str] | frozenset[str] = (),
    existing_cmd_ids: Sequence[str] | frozenset[str] = (),
    plan_exists: bool = False,
) -> PlanCommands:
    """Convert a PREVIEW plan into command drafts. Never executes anything."""
    plan_id = plan.get("plan_id")
    if not isinstance(plan_id, str) or not plan_id:
        raise PlanRejectedError(PLAN_INVALID, "The allocation plan has no plan_id.")
    status = plan.get("status")
    if status != "PREVIEW":
        raise PlanRejectedError(
            PLAN_NOT_PREVIEW,
            f"Plan status {status!r} is not PREVIEW, so it cannot produce commands.",
        )
    if plan.get("execution_status") != "NOT_EXECUTED":
        raise PlanRejectedError(
            PLAN_INVALID, "An allocation plan must be NOT_EXECUTED to produce commands."
        )
    entries = plan.get("consumers")
    if not isinstance(entries, list):
        raise PlanRejectedError(PLAN_INVALID, "The allocation plan has no consumers list.")
    if plan_exists:
        return PlanCommands(plan_id=plan_id, rejected=[])

    active = set(active_node_ids)
    reserved = set(reserved_node_ids)
    in_flight = set(in_flight_node_ids)
    existing = set(existing_cmd_ids)

    drafts: list[CommandDraft] = []
    rejected: list[RejectedItem] = []
    used_nodes: set[str] = set()

    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        node_id = str(entry.get("node_id") or "")
        if not node_id:
            continue
        if node_id in reserved:
            rejected.append(
                RejectedItem(node_id, NODE_RESERVED, "Reserved farms never receive commands.")
            )
            continue
        if node_id not in active:
            rejected.append(RejectedItem(node_id, NODE_NOT_ACTIVE, "Node is not active."))
            continue
        if entry.get("eligible") is not True or entry.get("allocated") is not True:
            rejected.append(RejectedItem(node_id, NOT_ALLOCATED, "Not eligible and allocated."))
            continue

        spec = policy.consumer(node_id)
        if spec is None or spec.actuator_id is None:
            rejected.append(RejectedItem(node_id, ACTUATOR_MISMATCH, "No configured actuator."))
            continue
        if node_id in in_flight or node_id in used_nodes:
            rejected.append(
                RejectedItem(node_id, COMMAND_IN_FLIGHT, "An ON command is already in flight.")
            )
            continue

        runtime = entry.get("proposed_runtime_s")
        duration = _duration(runtime)
        if duration is None:
            rejected.append(
                RejectedItem(node_id, MISSING_RUNTIME, "No positive runtime was proposed.")
            )
            continue
        limit = max_duration_s if max_duration_s is not None else spec.max_run_s
        if limit is not None and duration > float(limit):
            rejected.append(
                RejectedItem(
                    node_id,
                    DURATION_EXCEEDS_MAX,
                    f"Duration {duration} s exceeds the configured maximum {limit:g} s.",
                )
            )
            continue

        cmd_id = command_id_for(plan_id, node_id, CONTRACT_ACTUATOR, "on")
        if cmd_id in existing:
            continue
        try:
            payload = build_payload(
                cmd_id=cmd_id,
                node_id=node_id,
                actuator=CONTRACT_ACTUATOR,
                command_type="on",
                duration_s=duration,
            )
        except ValueError as exc:
            rejected.append(RejectedItem(node_id, DURATION_INVALID, str(exc)))
            continue

        drafts.append(
            CommandDraft(
                cmd_id=cmd_id,
                node_id=node_id,
                actuator=CONTRACT_ACTUATOR,
                command_type="on",
                duration_s=duration,
                allocation_plan_id=plan_id,
                payload=payload,
            )
        )
        used_nodes.add(node_id)

    return PlanCommands(plan_id=plan_id, drafts=drafts, rejected=rejected)


def off_draft(*, node_id: str, actuator: str, now_label: str) -> CommandDraft:
    """An OFF is an immediate stop request. It is a simulation record only."""
    cmd_id = command_id_for(f"off:{now_label}", node_id, actuator, "off")
    payload = build_payload(
        cmd_id=cmd_id,
        node_id=node_id,
        actuator=actuator,
        command_type="off",
        duration_s=None,
    )
    return CommandDraft(
        cmd_id=cmd_id,
        node_id=node_id,
        actuator=actuator,
        command_type="off",
        duration_s=None,
        allocation_plan_id=f"off:{now_label}",
        payload=payload,
    )


# =====================================
# ACKNOWLEDGEMENT TRANSITIONS
# =====================================

#: Which acknowledgement states may follow a lifecycle state.
_ALLOWED: dict[str, frozenset[str]] = {
    SIMULATED_DISPATCHED: frozenset({"received", "started", "done", "rejected", "expired"}),
    RECEIVED: frozenset({"started", "done", "rejected", "expired"}),
    STARTED: frozenset({"done", "rejected", "expired"}),
}

_ACK_TO_STATUS = {
    "received": RECEIVED,
    "started": STARTED,
    "done": DONE,
    "rejected": REJECTED,
    "expired": DEVICE_EXPIRED,
}


def evaluate_ack(lifecycle: str, state: str) -> tuple[str, str]:
    """Return (decision, next_status).

    decision is `apply`, `duplicate`, `stale` or `invalid`.
    A duplicate acknowledgement never changes stored state or emits an event.
    """
    if state not in ACK_STATES:
        return "invalid", lifecycle
    if lifecycle in TERMINAL_STATUSES:
        if _ACK_TO_STATUS[state] == lifecycle:
            return "duplicate", lifecycle
        return "stale", lifecycle
    if lifecycle not in (CREATED, SIMULATED_DISPATCHED, RECEIVED, STARTED):
        return "invalid", lifecycle
    if lifecycle == CREATED:
        # Nothing was dispatched, so no acknowledgement can be valid.
        return "invalid", lifecycle
    if lifecycle == _ACK_TO_STATUS[state]:
        return "duplicate", lifecycle
    if state in _ALLOWED.get(lifecycle, frozenset()):
        return "apply", _ACK_TO_STATUS[state]
    return "stale", lifecycle


def completion_deadline(started_at_epoch: float, duration_s: int | None) -> float | None:
    if duration_s is None:
        return None
    return float(started_at_epoch) + float(duration_s) + COMPLETION_GRACE_S


def retry_due(*, lifecycle: str, retry_count: int, last_dispatch_epoch: float | None,
              now_epoch: float) -> bool:
    """One retry, five seconds after the first simulated dispatch."""
    if lifecycle != SIMULATED_DISPATCHED or retry_count >= MAX_RETRIES:
        return False
    if last_dispatch_epoch is None:
        return False
    return now_epoch - last_dispatch_epoch >= ACK_WINDOW_S


def start_timeout_due(*, lifecycle: str, retry_count: int,
                      last_dispatch_epoch: float | None, now_epoch: float) -> bool:
    if lifecycle != SIMULATED_DISPATCHED or retry_count < MAX_RETRIES:
        return False
    if last_dispatch_epoch is None:
        return False
    return now_epoch - last_dispatch_epoch >= ACK_WINDOW_S


def completion_timeout_due(
    *, lifecycle: str, deadline_epoch: float | None, now_epoch: float
) -> bool:
    return lifecycle == STARTED and deadline_epoch is not None and now_epoch > deadline_epoch


def alert_for(lifecycle: str) -> str:
    return {
        START_TIMEOUT: "COMMAND_START_TIMEOUT",
        COMPLETION_TIMEOUT: "COMMAND_COMPLETION_TIMEOUT",
        REJECTED: "COMMAND_REJECTED",
        DEVICE_EXPIRED: "DEVICE_FAILSAFE_EXPIRED",
    }.get(lifecycle, "")


def lifecycle_summary(row: Any) -> dict[str, Any]:
    """JSON-safe command payload. Never claims physical execution."""
    deadline = getattr(row, "completion_deadline", None)
    return {
        "cmd_id": row.cmd_id,
        "node_id": row.node_id,
        "actuator": row.actuator,
        "command": row.command,
        "duration_s": row.duration_s,
        "allocation_plan_id": getattr(row, "allocation_plan_id", None),
        "lifecycle_status": getattr(row, "lifecycle_status", CREATED),
        "last_ack_state": getattr(row, "last_ack_state", None),
        "retry_count": getattr(row, "retry_count", 0),
        "dispatch_attempts": getattr(row, "dispatch_attempts", 0),
        "dispatch_mode": getattr(row, "dispatch_mode", SIMULATION),
        "provenance": getattr(row, "provenance", SIMULATION),
        "completion_deadline": (
            float(deadline.replace(tzinfo=None).timestamp()) if deadline is not None else None
        ),
        "execution_status": "SIMULATED",
    }
