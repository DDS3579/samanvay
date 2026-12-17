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
SIM_MQTT = "sim_mqtt"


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


class SimMqttCommandTransport:
    """Simulation-only MQTT publisher for the dedicated simulation broker.

    It can only target the validated loopback simulation broker (127.0.0.1:18884)
    with the dedicated simulator account. It refuses the production broker and
    uses the exact S-12 command payload. It is never a production publisher.
    """

    name = SIM_MQTT
    simulated = True

    def __init__(
        self,
        config: Any,
        *,
        client_factory: Any | None = None,
    ) -> None:
        from sim.mqtt.sim_broker import (
            APPROVED_SIM_HOST,
            APPROVED_SIM_PORT,
            SimBrokerError,
            validate_sim_broker,
        )

        host, port = validate_sim_broker(config.host, config.port)
        if str(getattr(config, "username", "")).strip().lower() == "core":
            raise SimBrokerError(
                "Simulation command transport must use the simulator account, not core."
            )
        if host != APPROVED_SIM_HOST or port != APPROVED_SIM_PORT:
            raise SimBrokerError("Simulation command transport endpoint is not approved.")
        self.config = config
        self._client_factory = client_factory
        self._client: Any | None = None
        self._started = False
        self._lock = threading.Lock()
        self.sent: list[dict[str, Any]] = []

    def _ensure_client(self) -> Any:
        if self._client is not None:
            return self._client
        if self._client_factory is not None:
            client = self._client_factory("samanvay-sim-command")
        else:
            import paho.mqtt.client as mqtt
            from paho.mqtt.client import CallbackAPIVersion

            client = mqtt.Client(
                callback_api_version=CallbackAPIVersion.VERSION2,
                client_id="samanvay-sim-command",
                protocol=mqtt.MQTTv311,
            )
            client.username_pw_set(self.config.username, self.config.password)
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        self._client = client
        return client

    def _connect_if_needed(self) -> Any:
        client = self._ensure_client()
        if not self._started:
            client.connect(self.config.host, self.config.port, keepalive=30)
            client.loop_start()
            self._started = True
        return client

    def dispatch(self, payload: Mapping[str, Any]) -> DispatchResult:
        from backend.app.schemas import CommandMessage

        message = CommandMessage.model_validate(dict(payload))
        wire = message.model_dump()
        topic = f"samanvay/irrigation/{wire['node_id']}/cmd"
        with self._lock:
            client = self._connect_if_needed()
            client.publish(topic, _compact_json(wire), qos=1, retain=False)
            self.sent.append(dict(wire))
        return DispatchResult(
            accepted=True,
            simulated=True,
            transport=self.name,
            detail="Published to the dedicated simulation broker only.",
            payload=wire,
        )

    def close(self) -> None:
        client = self._client
        self._client = None
        if client is None:
            return
        self._started = False
        try:
            client.disconnect()
        finally:
            client.loop_stop()


def _compact_json(payload: Mapping[str, Any]) -> str:
    import json

    return json.dumps(dict(payload), separators=(",", ":"))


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
