"""MQTT bridge between Mosquitto and the backend ingest service."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

import paho.mqtt.client as mqtt
from paho.mqtt.client import CallbackAPIVersion

from backend.app.config import Settings
from backend.app.ingest import IngestService
from backend.app.schemas import HeartbeatMessage

LOG = logging.getLogger("samanvay.mqtt")

CLIENT_ID = "samanvay-core"

TELEMETRY_TOPIC = "samanvay/irrigation/+/telemetry"
STATUS_TOPIC = "samanvay/irrigation/+/status"
ACK_TOPIC = "samanvay/irrigation/+/ack"
HEARTBEAT_TOPIC = "samanvay/system/heartbeat"

QOS_TELEMETRY = 0
QOS_STATUS = 1
QOS_ACK = 1
QOS_HEARTBEAT = 0

CONTRACT_VERSION = 1


def _is_success(reason_code: Any) -> bool:
    is_failure = getattr(reason_code, "is_failure", None)
    if is_failure is not None:
        return not is_failure
    return reason_code == 0


class MqttBridge:
    """Owns the core MQTT client, subscriptions and heartbeat publishing."""

    def __init__(
        self,
        settings: Settings,
        ingest: IngestService,
        *,
        client_factory: Callable[[str], Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
        connect_retry_s: float = 5.0,
        max_retry_s: float = 30.0,
    ) -> None:
        self.settings = settings
        self.ingest = ingest
        self.clock = clock
        self.connect_retry_s = connect_retry_s
        self.max_retry_s = max_retry_s

        self.client = (client_factory or _default_client_factory(settings))(CLIENT_ID)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(min_delay=1, max_delay=int(max_retry_s))

        self._connected = threading.Event()
        self._stop = threading.Event()
        self._heartbeat_stop = threading.Event()
        self._heartbeat_thread: threading.Thread | None = None
        self._connect_thread: threading.Thread | None = None
        self._loop_started = False
        self.heartbeat_seq = 0
        self._last_heartbeat_at = clock()
        self.error: str | None = None

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------
    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    # ------------------------------------------------------------------
    # Paho callbacks
    # ------------------------------------------------------------------
    def _on_connect(
        self,
        client: Any,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        if not _is_success(reason_code):
            LOG.error("MQTT connection refused: %s", reason_code)
            self._connected.clear()
            return

        self._connected.set()
        self.error = None
        LOG.info("MQTT connected to %s:%s", self.settings.mqtt_host, self.settings.mqtt_port)
        self._subscribe_all()

    def _on_disconnect(
        self,
        client: Any,
        userdata: Any,
        disconnect_flags: Any = None,
        reason_code: Any = None,
        properties: Any = None,
    ) -> None:
        self._connected.clear()
        LOG.warning(
            "MQTT disconnected: %s. Automatic reconnection enabled.",
            getattr(reason_code, "value", reason_code),
        )

    def _on_message(self, client: Any, userdata: Any, message: Any) -> None:
        topic = getattr(message, "topic", "")
        payload = getattr(message, "payload", b"")
        try:
            result = self.ingest.handle_message(topic, payload)
            if not result.accepted:
                LOG.debug("Message not stored from %s: %s", topic, result.reason)
        except Exception:  # noqa: BLE001 - a callback must never crash the loop
            LOG.exception("Unhandled MQTT message error on %s", topic)

    # ------------------------------------------------------------------
    def _subscribe_all(self) -> None:
        try:
            self.client.subscribe(TELEMETRY_TOPIC, qos=QOS_TELEMETRY)
            self.client.subscribe(STATUS_TOPIC, qos=QOS_STATUS)
            self.client.subscribe(ACK_TOPIC, qos=QOS_ACK)
        except Exception:  # noqa: BLE001
            LOG.exception("MQTT subscription failed")
            return
        LOG.info(
            "Subscribed to %s (qos %s), %s (qos %s), %s (qos %s)",
            TELEMETRY_TOPIC,
            QOS_TELEMETRY,
            STATUS_TOPIC,
            QOS_STATUS,
            ACK_TOPIC,
            QOS_ACK,
        )

    # ------------------------------------------------------------------
    # Connection management
    # ------------------------------------------------------------------
    def _attempt_connect(self) -> bool:
        LOG.info(
            "MQTT connecting to %s:%s (core account)",
            self.settings.mqtt_host,
            self.settings.mqtt_port,
        )
        try:
            self.client.connect(
                self.settings.mqtt_host,
                self.settings.mqtt_port,
                keepalive=self.settings.mqtt_keepalive,
            )
            self.client.loop_start()
            self._loop_started = True
            self.error = None
            return True
        except OSError as exc:
            self.error = f"broker unavailable: {exc.__class__.__name__}"
            LOG.warning(
                "MQTT connection to %s:%s failed (%s). Retrying.",
                self.settings.mqtt_host,
                self.settings.mqtt_port,
                exc.__class__.__name__,
            )
            return False

    def _connect_loop(self) -> None:
        delay = 1.0
        while not self._stop.is_set():
            if not self._loop_started:
                if self._attempt_connect():
                    delay = 1.0
                    self._stop.wait(self.connect_retry_s)
                    continue
                self._stop.wait(delay)
                delay = min(delay * 2, self.max_retry_s)
                continue
            self._stop.wait(self.connect_retry_s)

    # ------------------------------------------------------------------
    # Heartbeat
    # ------------------------------------------------------------------
    def publish_heartbeat(self) -> bool:
        if not self.connected:
            return False
        heartbeat = HeartbeatMessage(v=CONTRACT_VERSION, seq=self.heartbeat_seq)
        try:
            self.client.publish(HEARTBEAT_TOPIC, heartbeat.model_dump_json(), qos=QOS_HEARTBEAT)
        except Exception:  # noqa: BLE001
            LOG.exception("Heartbeat publish failed")
            return False
        self.heartbeat_seq += 1
        LOG.debug("Heartbeat published: seq=%s", heartbeat.seq)
        return True

    def tick_heartbeat(self, now: float | None = None) -> bool:
        now = self.clock() if now is None else now
        interval = self.settings.mqtt_heartbeat_interval_s
        if now - self._last_heartbeat_at < interval:
            return False
        if not self.connected:
            return False
        self._last_heartbeat_at = now
        return self.publish_heartbeat()

    def _heartbeat_loop(self) -> None:
        interval = self.settings.mqtt_heartbeat_interval_s
        while not self._heartbeat_stop.is_set():
            self.tick_heartbeat()
            self._heartbeat_stop.wait(min(max(interval / 2, 0.2), 1.0))

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self, *, background: bool = True, start_heartbeat: bool = True) -> None:
        LOG.info("Starting MQTT bridge (client id %s)", CLIENT_ID)
        self._stop.clear()
        self._heartbeat_stop.clear()
        self._last_heartbeat_at = self.clock()
        if start_heartbeat and (
            self._heartbeat_thread is None or not self._heartbeat_thread.is_alive()
        ):
            self._heartbeat_thread = threading.Thread(
                target=self._heartbeat_loop, name="mqtt-heartbeat", daemon=True
            )
            self._heartbeat_thread.start()

        if background:
            if self._connect_thread is None or not self._connect_thread.is_alive():
                self._connect_thread = threading.Thread(
                    target=self._connect_loop, name="mqtt-connect", daemon=True
                )
                self._connect_thread.start()
        if not background:
            self._attempt_connect()

    def stop(self) -> None:
        LOG.info("Stopping MQTT bridge")
        self._heartbeat_stop.set()
        self._stop.set()
        if self._heartbeat_thread is not None:
            self._heartbeat_thread.join(timeout=2.0)
            self._heartbeat_thread = None
        if self._loop_started:
            try:
                self.client.disconnect()
            finally:
                self.client.loop_stop()
                self._loop_started = False
        if self._connect_thread is not None:
            self._connect_thread.join(timeout=2.0)
            self._connect_thread = None
        self._connected.clear()
        LOG.info("MQTT bridge stopped")


def _default_client_factory(settings: Settings) -> Callable[[str], Any]:
    def factory(client_id: str) -> Any:
        client = mqtt.Client(
            callback_api_version=CallbackAPIVersion.VERSION2,
            client_id=client_id,
            protocol=mqtt.MQTTv311,
        )
        client.username_pw_set(settings.mqtt_user, settings.mqtt_password)
        return client

    return factory
