"""Command transport boundary for S-12.

Only the recording transport exists. It keeps canonical payloads in memory and
never opens a socket. There is deliberately no live publisher: the MQTT bridge
subscribes to acknowledgements only and has no command topic.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

SIMULATION = "simulation"
RECORDING = "recording"


class LiveDispatchDisabledError(RuntimeError):
    """Raised for any attempt to use a real broker transport."""

    code = "REAL_MQTT_DISPATCH_DISABLED"


@dataclass(frozen=True)
class DispatchResult:
    accepted: bool
    simulated: bool
    transport: str
    detail: str
    payload: dict[str, Any]


class CommandTransport(Protocol):
    name: str
    simulated: bool

    def dispatch(self, payload: Mapping[str, Any]) -> DispatchResult: ...


class RecordingCommandTransport:
    """In-memory recording transport. No network, no broker, no hardware."""

    name = RECORDING
    simulated = True

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sent: list[dict[str, Any]] = []

    def dispatch(self, payload: Mapping[str, Any]) -> DispatchResult:
        recorded = dict(payload)
        with self._lock:
            self._sent.append(recorded)
        return DispatchResult(
            accepted=True,
            simulated=True,
            transport=self.name,
            detail="Recorded in memory. Not sent to any device.",
            payload=recorded,
        )

    @property
    def sent(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._sent]

    def clear(self) -> None:
        with self._lock:
            self._sent.clear()


class RealMqttCommandTransport:
    """Placeholder that always fails closed.

    It exists only to make an accidental live wiring fail loudly and testably.
    It holds no client and cannot connect, publish or change a relay.
    """

    name = "mqtt"
    simulated = False

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise LiveDispatchDisabledError(
            "Real MQTT command dispatch is disabled in S-12. Use the recording transport."
        )

    def dispatch(self, payload: Mapping[str, Any]) -> DispatchResult:  # pragma: no cover
        raise LiveDispatchDisabledError("Real MQTT command dispatch is disabled in S-12.")
