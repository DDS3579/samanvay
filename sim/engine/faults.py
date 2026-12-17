"""Deterministic fault timeline (S-13).

Faults are defined in scenario configuration. Each fault records when it was
injected and recovered. A fault only changes simulated node behaviour; it never
writes fake hardware telemetry or bypasses backend detection.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

FAULT_TYPES: tuple[str, ...] = (
    "STUCK_SENSOR",
    "SPIKE",
    "DROPPED_NODE",
    "WIFI_FLAPPING",
    "PUMP_NOT_RESPONDING",
    "EMPTY_TANK",
    "SLOW_DRIFT",
)


class FaultError(ValueError):
    """Invalid fault definition."""


@dataclass(frozen=True)
class FaultSpec:
    id: str
    type: str
    node_id: str
    start_s: float
    duration_s: float = 0.0
    sensor: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    provenance: str = "simulated"

    def __post_init__(self) -> None:
        if self.type not in FAULT_TYPES:
            raise FaultError(f"Unknown fault type: {self.type!r}.")
        if not self.id:
            raise FaultError("Fault needs an id.")
        if self.duration_s < 0.0:
            raise FaultError("Fault duration must be zero or positive.")
        if self.type in ("STUCK_SENSOR", "SPIKE", "SLOW_DRIFT") and not self.sensor:
            raise FaultError(f"{self.type} requires a target sensor.")

    @property
    def end_s(self) -> float:
        return self.start_s + self.duration_s

    def active(self, elapsed_s: float) -> bool:
        if self.duration_s == 0.0:
            return elapsed_s >= self.start_s
        return self.start_s <= elapsed_s < self.end_s

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "node_id": self.node_id,
            "sensor": self.sensor,
            "start_s": self.start_s,
            "duration_s": self.duration_s,
            "params": dict(self.params),
            "provenance": self.provenance,
        }


@dataclass
class FaultRecord:
    spec: FaultSpec
    injected_at_s: float | None = None
    recovered_at_s: float | None = None
    state: str = "scheduled"

    def as_dict(self) -> dict[str, Any]:
        return {
            **self.spec.as_dict(),
            "injected_at_s": self.injected_at_s,
            "recovered_at_s": self.recovered_at_s,
            "state": self.state,
        }


class FaultTimeline:
    """Tracks fault injection/recovery events deterministically."""

    def __init__(self, specs: list[FaultSpec] | tuple[FaultSpec, ...] = ()) -> None:
        self.records: list[FaultRecord] = [FaultRecord(spec) for spec in specs]
        self._failed_nodes: set[str] = set()
        self._drained = False

    def active(
        self,
        elapsed_s: float,
        *,
        node_id: str | None = None,
        fault_type: str | None = None,
    ) -> list[FaultSpec]:
        result = []
        for record in self.records:
            spec = record.spec
            if node_id is not None and spec.node_id != node_id:
                continue
            if fault_type is not None and spec.type != fault_type:
                continue
            if spec.type == "PUMP_NOT_RESPONDING":
                if spec.active(elapsed_s):
                    result.append(spec)
                continue
            if spec.active(elapsed_s):
                result.append(spec)
        return result

    def update(self, elapsed_s: float) -> list[dict[str, Any]]:
        """Return transition events (injected/recovered) at this time."""
        events: list[dict[str, Any]] = []
        for record in self.records:
            spec = record.spec
            if record.state == "scheduled" and elapsed_s >= spec.start_s:
                record.state = "active"
                record.injected_at_s = spec.start_s
                events.append({"event": "injected", "fault": record.as_dict()})
            if (
                record.state == "active"
                and spec.duration_s > 0.0
                and elapsed_s >= spec.end_s
            ):
                record.state = "recovered"
                record.recovered_at_s = spec.end_s
                events.append({"event": "recovered", "fault": record.as_dict()})
        return events

    def active_faults(self, elapsed_s: float) -> list[dict[str, Any]]:
        return [
            record.as_dict()
            for record in self.records
            if record.spec.active(elapsed_s)
        ]
