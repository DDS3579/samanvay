"""Dedicated simulation-broker transport for virtual nodes (S-13).

Uses one MQTT client per virtual node with a retained offline Last Will and a
subscription to the system heartbeat and (for farms) its own command topic.
The endpoint is validated before any client is created: loopback only, port
18884 only, dedicated simulator account only.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from sim.mqtt import topics
from sim.mqtt.sim_broker import (
    SimBrokerConfig,
    SimBrokerError,
    validate_sim_broker,
)

LOG = logging.getLogger("samanvay.sim.mqtt")


class SimBrokerTransport:
    def __init__(
        self,
        config: SimBrokerConfig,
        farm_node_ids: list[str],
        *,
        client_factory: Callable[[str], Any] | None = None,
        instance_id: str = "",
    ) -> None:
        host, port = validate_sim_broker(config.host, config.port)
        if config.username.strip().lower() == "core":
            raise SimBrokerError("Simulation nodes must not use the core MQTT account.")
        self.config = config
        self.host = host
        self.port = port
        self.instance_id = instance_id
        self.node_ids = [*farm_node_ids, "reservoir"]
        self.handler: Callable[[str, str], None] | None = None
        self._client_factory = client_factory or self._default_factory(config)
        self.clients: dict[str, Any] = {}
        self._build_clients()

    def _client_id(self, node_id: str) -> str:
        base = f"samanvay-sim-{node_id.replace('_', '-')}"
        if self.instance_id:
            return f"samanvay-sim-{self.instance_id}-{node_id.replace('_', '-')}"
        return base

    def _default_factory(self, config: SimBrokerConfig):
        def factory(client_id: str) -> Any:
            import paho.mqtt.client as mqtt
            from paho.mqtt.client import CallbackAPIVersion

            client = mqtt.Client(
                callback_api_version=CallbackAPIVersion.VERSION2,
                client_id=client_id,
                protocol=mqtt.MQTTv311,
            )
            client.username_pw_set(config.username, config.password)
            client.reconnect_delay_set(min_delay=1, max_delay=30)
            return client

        return factory

    def _build_clients(self) -> None:
        for node_id in self.node_ids:
            client = self._client_factory(self._client_id(node_id))
            client.on_connect = self._make_on_connect(node_id)
            client.on_message = self._on_message
            client.will_set(
                topics.status_topic(node_id),
                '{"v":1,"state":"offline"}',
                qos=topics.QOS_STATUS,
                retain=True,
            )
            self.clients[node_id] = client

    def _make_on_connect(self, node_id: str):
        def on_connect(client, userdata, flags, reason_code, properties=None):
            is_failure = getattr(reason_code, "is_failure", None)
            failed = is_failure if is_failure is not None else bool(reason_code)
            if failed:
                LOG.error("Simulation node %s broker refused connection", node_id)
                return
            client.subscribe(topics.HEARTBEAT_TOPIC, qos=topics.QOS_HEARTBEAT)
            if node_id != "reservoir":
                client.subscribe(topics.command_topic(node_id), qos=topics.QOS_COMMAND)

        return on_connect

    def _on_message(self, client, userdata, message) -> None:
        if self.handler is None:
            return
        topic = getattr(message, "topic", "")
        payload = getattr(message, "payload", b"")
        text = payload.decode("utf-8", errors="replace") if isinstance(
            payload, (bytes, bytearray)
        ) else str(payload)
        self.handler(topic, text)

    def set_message_handler(self, handler: Callable[[str, str], None]) -> None:
        self.handler = handler

    def connect(self) -> None:
        for client in self.clients.values():
            try:
                client.connect(self.host, self.port, keepalive=self.config.keepalive)
                client.loop_start()
            except OSError as exc:
                # Fail closed: report, never fall back to another broker.
                raise SimBrokerError(
                    f"Cannot connect to simulation broker {self.host}:{self.port}: "
                    f"{exc.__class__.__name__}"
                ) from exc

    def disconnect(self) -> None:
        for client in self.clients.values():
            try:
                client.disconnect()
            finally:
                client.loop_stop()

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
        if not topic.startswith("samanvay/"):
            raise SimBrokerError(f"Refusing non-Samanvay topic {topic!r}.")
        if topic == topics.HEARTBEAT_TOPIC:
            # Core publishes heartbeats; simulator nodes do not publish them.
            return
        parts = topic.split("/")
        node_id = parts[2] if len(parts) >= 3 else ""
        client = self.clients.get(node_id)
        if client is None:
            raise SimBrokerError(
                f"Simulation transport has no client for node {node_id!r}."
            )
        client.publish(topic, payload, qos=qos, retain=retain)
