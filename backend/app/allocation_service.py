"""Allocation preview service (S-11).

Collects the S-10 urgency results and the active pack, then calls the pure
allocator. It never executes a plan, never publishes MQTT messages and never
changes pump state.

Reservoir volume: S-08 stores a calibrated level percentage, not a validated
volume in litres. No geometry or volume model exists in this repository, so the
service reports the volume as unavailable instead of multiplying a percentage
by the tank capacity.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, Protocol

from backend.app.engine.allocator import (
    EXECUTION_STATUS,
    ConsumerInput,
    ResourceState,
    allocate,
)
from backend.app.models import utcnow
from backend.app.pack_config import load_allocation_policy
from backend.app.state import WorldState
from backend.app.urgency_service import UrgencyService

LOG = logging.getLogger("samanvay.allocation")

#: No module in this repository converts reservoir level to litres.
VOLUME_SOURCE_UNAVAILABLE = "NO_VALIDATED_VOLUME_MODEL"


class EventSink(Protocol):
    def publish(self, event: str, data: Mapping[str, Any]) -> bool: ...


def _epoch(value: datetime) -> float:
    return float(value.replace(tzinfo=UTC).timestamp())


class AllocationService:
    """Builds the preview inputs and caches the latest deterministic plan."""

    def __init__(
        self,
        database,  # noqa: ANN001 - Database, kept for future plan history
        state: WorldState,
        urgency: UrgencyService,
        *,
        clock=utcnow,  # noqa: ANN001 - Callable[[], datetime]
        events: EventSink | None = None,
        hardware: str = "unknown",
        control: Any | None = None,
    ) -> None:
        self.database = database
        self.state = state
        self.urgency = urgency
        self.clock = clock
        self.events = events
        self.hardware = hardware
        self.control = control
        self._lock = threading.RLock()
        self._latest = self._empty(self._now())
        self._signature: str | None = None

    @property
    def provenance(self) -> str:
        return self.hardware if self.hardware in ("real", "sim", "mixed") else "unknown"

    def set_control(self, control: Any | None) -> None:
        self.control = control

    # ------------------------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._latest)

    def preview(self) -> dict[str, Any]:
        """Calculate a fresh preview from the current world state."""
        urgency_payload = self.urgency.snapshot()
        if not urgency_payload.get("count"):
            urgency_payload = self.urgency.refresh()
        return self.build_plan(urgency_payload=urgency_payload)

    def build_plan(
        self,
        *,
        urgency_payload: Mapping[str, Any],
        now: float | None = None,
        resource: ResourceState | None = None,
        policy_override: Any | None = None,
    ) -> dict[str, Any]:
        """Run the real S-11 allocator for one explicit urgency input.

        The graph arbiter uses this method with the frozen decision-cycle
        snapshot, forecast and resource observation. ``preview()`` uses the same
        method with the live resource-unavailable default, so there is only one
        allocation implementation and one plan format.
        """
        policy = (
            policy_override
            if policy_override is not None
            else load_allocation_policy(self.state.pack)
        )
        drought_policy: dict[str, Any] | None = None
        if self.control is not None:
            drought_policy = self.control.drought_policy()
            if drought_policy.get("active"):
                reserve = (
                    drought_policy.get("effective_reserve_floor_l")
                    if drought_policy.get("reserve_escalation_status") == "APPLIED"
                    else policy.reserve_floor_l
                )
                policy = replace(
                    policy,
                    critical_only=True,
                    reserve_floor_l=reserve,
                )
        consumers = self._consumers(urgency_payload)
        plan = allocate(
            now=self._now() if now is None else now,
            policy=policy,
            resource=resource if resource is not None else self._resource_state(),
            consumers=consumers,
        )
        payload = plan.as_dict()
        payload["provenance"] = self.provenance
        payload["urgency_generated_at"] = urgency_payload.get("generated_at")
        payload["urgency_method"] = urgency_payload.get("method")
        if drought_policy is not None:
            payload["drought"] = drought_policy
            if drought_policy.get("active") and not drought_policy.get("configuration_complete"):
                payload["constraints"] = list(
                    dict.fromkeys(
                        [
                            *payload.get("constraints", []),
                            "DROUGHT_RESERVE_CONFIGURATION_INCOMPLETE",
                        ]
                    )
                )
        return payload

    def refresh(self) -> dict[str, Any]:
        """Recompute and broadcast only when the plan changes."""
        try:
            payload = self.preview()
        except Exception:  # noqa: BLE001 - a preview must never break ingest
            LOG.exception("Allocation preview failed")
            return self.snapshot()

        signature = self._signature_of(payload)
        changed = False
        with self._lock:
            changed = signature != self._signature
            self._signature = signature
            self._latest = payload

        if changed and self.events is not None:
            try:
                self.events.publish("allocation_preview", payload)
            except Exception:  # noqa: BLE001
                LOG.exception("Allocation preview event publish failed")
        return payload

    # ------------------------------------------------------------------
    def _consumers(self, urgency_payload: Mapping[str, Any]) -> list[ConsumerInput]:
        consumers: list[ConsumerInput] = []
        for node in urgency_payload.get("nodes", []):
            moisture = node.get("moisture") or {}
            value = moisture.get("value")
            consumers.append(
                ConsumerInput(
                    node_id=str(node.get("node_id")),
                    deployment_status=str(node.get("deployment_status")),
                    urgency_status=str(node.get("status")),
                    urgency_score=node.get("score"),
                    urgency_reasons=tuple(node.get("reasons") or ()),
                    moisture=value if isinstance(value, (int, float)) else None,
                    moisture_quality=str(moisture.get("quality") or "missing"),
                    moisture_calibrated=bool(moisture.get("calibrated")),
                    moisture_received_at=moisture.get("received_at"),
                    provenance=str(node.get("provenance") or "unknown"),
                    # No trustworthy rain-probability source exists yet (S-19).
                    rain_probability_pct=None,
                )
            )
        consumers.sort(key=lambda item: item.node_id)
        return consumers

    @staticmethod
    def _resource_state() -> ResourceState:
        """No validated volume model exists, so no volume is invented."""
        return ResourceState(
            volume_l=None,
            source=None,
            reason=VOLUME_SOURCE_UNAVAILABLE,
        )

    # ------------------------------------------------------------------
    def _now(self) -> float:
        return _epoch(self.clock())

    @staticmethod
    def _empty(now: float) -> dict[str, Any]:
        return {
            "plan_id": None,
            "generated_at": int(now),
            "status": "NOT_CALCULATED",
            "execution_status": EXECUTION_STATUS,
            "pack": "",
            "allocator_version": None,
            "input_snapshot_at": int(now),
            "policy": None,
            "resource": None,
            "budget": None,
            "consumers": [],
            "summary": None,
            "constraints": [],
            "rain_deferral_available": False,
            "error": None,
            "provenance": "unknown",
        }

    @staticmethod
    def _signature_of(payload: Mapping[str, Any]) -> str:
        without_time = {key: value for key, value in payload.items() if key != "generated_at"}
        return json.dumps(without_time, sort_keys=True, separators=(",", ":"), default=str)
