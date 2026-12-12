"""Samanvay MQTT simulator skeleton (milestone S-03).

The simulator uses the same MQTT contract v1.0 as the future ESP32 nodes.
It publishes raw sensor telemetry, answers timed pump commands and honours
the system heartbeat watchdog. It makes no allocation decisions.

Run with:

    python -m sim.simulator
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import re
import socket
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import paho.mqtt.client as mqtt
from paho.mqtt.client import CallbackAPIVersion
from pydantic import ValidationError

from backend.app.schemas import (
    AcknowledgementMessage,
    CommandMessage,
    FarmTelemetry,
    HeartbeatMessage,
    NodeStatus,
    ReservoirTelemetry,
)

LOG = logging.getLogger("samanvay.sim")

FW_VERSION = "1.0.0"
CONTRACT_VERSION = 1

FARM_NODE_IDS = ("farm_a", "farm_b", "farm_c", "farm_d")
RESERVOIR_NODE_ID = "reservoir"

HEARTBEAT_TOPIC = "samanvay/system/heartbeat"

QOS_TELEMETRY = 0
QOS_STATUS = 1
QOS_COMMAND = 1
QOS_ACK = 1
QOS_HEARTBEAT = 0

COMMAND_CACHE_SIZE = 128
MAX_DURATION_S = 60


class SimulatorConfigError(RuntimeError):
    """Raised when the simulator configuration is unusable."""


# =====================================
# CONFIGURATION
# =====================================


@dataclass(frozen=True)
class SimulatorConfig:
    host: str = "127.0.0.1"
    port: int = 1883
    sim_user: str = "sim"
    sim_password: str = field(default="", repr=False)
    protocol: str = "3.1.1"
    farm_capacity: int = 4
    active_farm_ids: tuple[str, ...] = ("farm_a", "farm_b")
    reservoir_node_id: str = RESERVOIR_NODE_ID
    heartbeat_timeout_s: int = 60
    farm_telemetry_interval_s: int = 10
    reservoir_telemetry_interval_s: int = 5
    seed: int = 1337
    instance_id: str = ""

    # -------------------------------------------------
    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        load_env_file: bool = True,
    ) -> SimulatorConfig:
        if env is None:
            if load_env_file:
                try:
                    from dotenv import load_dotenv

                    load_dotenv()
                except ImportError:  # pragma: no cover - dotenv is a dependency
                    pass
            env = os.environ

        password = (env.get("MQTT_SIM_PASSWORD") or "").strip()
        if not password:
            raise SimulatorConfigError(
                "MQTT_SIM_PASSWORD is not set. Add the dedicated simulator "
                "account password to the .env file (MQTT_SIM_USER/MQTT_SIM_PASSWORD). "
                "Do not use the core MQTT account."
            )

        user = (env.get("MQTT_SIM_USER") or "").strip()
        if not user:
            raise SimulatorConfigError(
                "MQTT_SIM_USER is not set. Set the dedicated simulator MQTT "
                "username in the .env file, for example MQTT_SIM_USER=sim."
            )

        protocol = (env.get("MQTT_PROTOCOL") or "3.1.1").strip()
        if protocol not in ("3.1", "3.1.1"):
            raise SimulatorConfigError(
                f"Unsupported MQTT_PROTOCOL {protocol!r}. Supported values: 3.1, 3.1.1."
            )

        capacity = _env_int(env, "FARM_CAPACITY", 4)
        if capacity < 1 or capacity > len(FARM_NODE_IDS):
            raise SimulatorConfigError(
                f"FARM_CAPACITY must be between 1 and {len(FARM_NODE_IDS)}, got {capacity}."
            )

        raw_farms = env.get("ACTIVE_FARM_IDS")
        if raw_farms is None:
            active_farm_ids = ("farm_a", "farm_b")
        else:
            active_farm_ids = tuple(
                item.strip() for item in raw_farms.split(",") if item.strip()
            )

        allowed = FARM_NODE_IDS[:capacity]
        unknown = [node_id for node_id in active_farm_ids if node_id not in allowed]
        if unknown:
            raise SimulatorConfigError(
                "ACTIVE_FARM_IDS contains unknown or inactive node IDs: "
                f"{', '.join(unknown)}. Valid values: {', '.join(allowed)}."
            )
        duplicates = {
            node_id for node_id in active_farm_ids if active_farm_ids.count(node_id) > 1
        }
        if duplicates:
            raise SimulatorConfigError(
                "ACTIVE_FARM_IDS contains duplicate node IDs: "
                f"{', '.join(sorted(duplicates))}."
            )
        if not active_farm_ids:
            raise SimulatorConfigError(
                "ACTIVE_FARM_IDS is empty. Configure at least one farm node."
            )

        reservoir_id = (env.get("RESERVOIR_NODE_ID") or RESERVOIR_NODE_ID).strip()
        if reservoir_id != RESERVOIR_NODE_ID:
            raise SimulatorConfigError(
                f"RESERVOIR_NODE_ID must be {RESERVOIR_NODE_ID!r} for contract v1.0, "
                f"got {reservoir_id!r}."
            )

        instance_id = (env.get("SIM_INSTANCE_ID") or "").strip()
        if instance_id and not re.fullmatch(r"[A-Za-z0-9_-]{1,8}", instance_id):
            raise SimulatorConfigError(
                "SIM_INSTANCE_ID must be 1 to 8 characters of A-Z, a-z, 0-9, '-' or '_'."
            )

        heartbeat_timeout_s = _env_int(env, "HEARTBEAT_TIMEOUT_S", 60)
        farm_interval = _env_int(env, "FARM_TELEMETRY_INTERVAL_S", 10)
        reservoir_interval = _env_int(env, "RESERVOIR_TELEMETRY_INTERVAL_S", 5)
        for name, value in (
            ("HEARTBEAT_TIMEOUT_S", heartbeat_timeout_s),
            ("FARM_TELEMETRY_INTERVAL_S", farm_interval),
            ("RESERVOIR_TELEMETRY_INTERVAL_S", reservoir_interval),
        ):
            if value < 1:
                raise SimulatorConfigError(f"{name} must be 1 or more, got {value}.")

        return cls(
            host=(env.get("MQTT_HOST") or "127.0.0.1").strip(),
            port=_env_int(env, "MQTT_PORT", 1883),
            sim_user=user,
            sim_password=password,
            protocol=protocol,
            farm_capacity=capacity,
            active_farm_ids=active_farm_ids,
            reservoir_node_id=reservoir_id,
            heartbeat_timeout_s=heartbeat_timeout_s,
            farm_telemetry_interval_s=farm_interval,
            reservoir_telemetry_interval_s=reservoir_interval,
            seed=_env_int(env, "SIM_SEED", 1337),
            instance_id=instance_id,
        )

    @property
    def mqtt_protocol(self) -> int:
        return mqtt.MQTTv311 if self.protocol == "3.1.1" else mqtt.MQTTv31

    def telemetry_topic(self, node_id: str) -> str:
        return f"samanvay/irrigation/{node_id}/telemetry"

    def status_topic(self, node_id: str) -> str:
        return f"samanvay/irrigation/{node_id}/status"

    def command_topic(self, node_id: str) -> str:
        return f"samanvay/irrigation/{node_id}/cmd"

    def ack_topic(self, node_id: str) -> str:
        return f"samanvay/irrigation/{node_id}/ack"

    def client_id(self, node_id: str) -> str:
        base = f"samanvay-sim-{node_id.replace('_', '-')}"
        if self.instance_id:
            return f"samanvay-sim-{self.instance_id}-{node_id.replace('_', '-')}"
        return base


def _env_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return int(str(raw).strip())
    except ValueError as exc:
        raise SimulatorConfigError(f"{name} must be an integer, got {raw!r}.") from exc


# =====================================
# HELPERS
# =====================================


def _rng_for(seed: int, node_id: str) -> random.Random:
    """One deterministic random stream per node and seed."""
    return random.Random(f"{seed}:{node_id}")


def _is_success(reason_code: Any) -> bool:
    is_failure = getattr(reason_code, "is_failure", None)
    if is_failure is not None:
        return not is_failure
    return reason_code == 0


def _local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _dumps(payload: dict[str, Any]) -> str:
    return json.dumps(payload, separators=(",", ":"))


# =====================================
# SIMULATED NODES
# =====================================


class SimulatedNode:
    """Common behaviour for a simulated MQTT node."""

    node_type = "node"
    supports_commands = False
    telemetry_model: type[FarmTelemetry] | type[ReservoirTelemetry] = FarmTelemetry

    def __init__(
        self,
        *,
        node_id: str,
        interval_s: int,
        client: Any,
        clock: Callable[[], float],
        heartbeat_timeout_s: int,
        rng: random.Random,
        config: SimulatorConfig,
        ip_address: str,
    ) -> None:
        self.node_id = node_id
        self.interval_s = interval_s
        self.client = client
        self.client_id = getattr(client, "client_id", config.client_id(node_id))
        self.clock = clock
        self.heartbeat_timeout_s = heartbeat_timeout_s
        self.rng = rng
        self.config = config
        self.ip_address = ip_address

        self.seq = 0
        self.started_at = clock()
        self.next_telemetry_at = self.started_at
        self.last_heartbeat_at = self.started_at
        self.heartbeat_expired = False
        self.faults: set[str] = set()
        self._running = False
        self._configure_client()

    # ------------------------------------------------------------------
    # Client wiring
    # ------------------------------------------------------------------
    def _configure_client(self) -> None:
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.will_set(
            self.config.status_topic(self.node_id),
            _dumps(
                NodeStatus(v=CONTRACT_VERSION, state="offline").model_dump(exclude_none=True)
            ),
            qos=QOS_STATUS,
            retain=True,
        )

    def _on_connect(
        self,
        client: Any,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        if not _is_success(reason_code):
            LOG.error("MQTT connection failed for %s: %s", self.client_id, reason_code)
            return
        LOG.info("MQTT connected: %s (%s)", self.node_id, self.client_id)
        client.subscribe(HEARTBEAT_TOPIC, qos=QOS_HEARTBEAT)
        if self.supports_commands:
            client.subscribe(self.config.command_topic(self.node_id), qos=QOS_COMMAND)
        self.publish_online_status()

    def _on_disconnect(
        self,
        client: Any,
        userdata: Any,
        disconnect_flags: Any = None,
        reason_code: Any = None,
        properties: Any = None,
    ) -> None:
        LOG.warning(
            "Node disconnected: %s (%s)", self.node_id, getattr(reason_code, "value", reason_code)
        )

    def _on_message(self, client: Any, userdata: Any, message: Any) -> None:
        topic = getattr(message, "topic", "")
        payload = getattr(message, "payload", b"")
        if topic == HEARTBEAT_TOPIC:
            self.handle_heartbeat(payload)
            return
        if self.supports_commands and topic == self.config.command_topic(self.node_id):
            self.handle_command(payload)
            return
        LOG.debug("Ignoring message on unexpected topic %s", topic)

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------
    def publish_online_status(self) -> None:
        status = NodeStatus(
            v=CONTRACT_VERSION,
            state="online",
            fw=FW_VERSION,
            ip=self.ip_address,
        )
        self.client.publish(
            self.config.status_topic(self.node_id),
            status.model_dump_json(),
            qos=QOS_STATUS,
            retain=True,
        )

    def publish_offline_status(self) -> None:
        status = NodeStatus(v=CONTRACT_VERSION, state="offline")
        self.client.publish(
            self.config.status_topic(self.node_id),
            status.model_dump_json(),
            qos=QOS_STATUS,
            retain=True,
        )

    # ------------------------------------------------------------------
    # Heartbeat watchdog
    # ------------------------------------------------------------------
    def handle_heartbeat(self, payload: bytes) -> bool:
        try:
            raw = payload.decode("utf-8") if isinstance(payload, (bytes, bytearray)) else payload
            HeartbeatMessage.model_validate(json.loads(raw))
        except (ValueError, UnicodeDecodeError, ValidationError):
            LOG.warning("Ignoring malformed heartbeat for %s", self.node_id)
            return False
        self.last_heartbeat_at = self.clock()
        if self.heartbeat_expired:
            LOG.info("Heartbeat restored for %s", self.node_id)
        self.heartbeat_expired = False
        return True

    def _check_heartbeat(self, now: float) -> None:
        if self.heartbeat_expired:
            return
        if now - self.last_heartbeat_at < self.heartbeat_timeout_s:
            return
        self.heartbeat_expired = True
        LOG.warning(
            "Heartbeat timeout for %s (no heartbeat for %ss)",
            self.node_id,
            self.heartbeat_timeout_s,
        )
        self._on_heartbeat_timeout()

    def _on_heartbeat_timeout(self) -> None:
        """Override in nodes with actuators."""

    # ------------------------------------------------------------------
    # Telemetry
    # ------------------------------------------------------------------
    def build_telemetry(self) -> dict[str, Any]:
        raise NotImplementedError

    def publish_telemetry(self) -> bool:
        payload = self.build_telemetry()
        try:
            model = self.telemetry_model.model_validate(payload)
        except ValidationError as exc:
            # Never publish a payload that breaks the contract.
            LOG.error("Telemetry validation failed for %s: %s", self.node_id, exc)
            return False
        self.client.publish(
            self.config.telemetry_topic(self.node_id),
            model.model_dump_json(),
            qos=QOS_TELEMETRY,
            retain=False,
        )
        self.seq += 1
        LOG.debug(
            "Telemetry published: %s seq=%s pump_on=%s",
            self.node_id,
            model.seq,
            getattr(model, "pump_on", None),
        )
        return True

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def connect(self) -> None:
        self.started_at = self.clock()
        self.next_telemetry_at = self.started_at
        self.last_heartbeat_at = self.started_at
        self.client.connect(self.config.host, self.config.port, keepalive=30)
        self.client.loop_start()
        self._running = True

    def shutdown(self) -> None:
        LOG.info("Stopping node %s", self.node_id)
        self.publish_offline_status()
        try:
            self.client.disconnect()
        finally:
            self.client.loop_stop()
        self._running = False

    def tick(self, now: float | None = None) -> None:
        now = self.clock() if now is None else now
        self._check_heartbeat(now)
        self._check_actuators(now)
        if now >= self.next_telemetry_at:
            self.publish_telemetry()
            while self.next_telemetry_at <= now:
                self.next_telemetry_at += self.interval_s

    def _check_actuators(self, now: float) -> None:
        """Override in nodes with actuators."""

    def _now_iso_uptime(self) -> int:
        return max(0, int(self.clock() - self.started_at))


class FarmNode(SimulatedNode):
    """Simulated farm node with a pump and timed commands."""

    node_type = "farm"
    supports_commands = True
    telemetry_model = FarmTelemetry

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.pump_on = False
        self.active_cmd_id: str | None = None
        self.pump_deadline: float | None = None
        self._processed: OrderedDict[str, AcknowledgementMessage] = OrderedDict()
        self._soil_raw = self.rng.randint(2250, 2450)
        self._soil_temp = self.rng.uniform(23.0, 25.0)
        self._air_temp = self.rng.uniform(26.5, 28.5)
        self._humidity = self.rng.uniform(56.0, 61.0)

    # ------------------------------------------------------------------
    # Telemetry values
    # ------------------------------------------------------------------
    def build_telemetry(self) -> dict[str, Any]:
        rng = self.rng
        trend = 6 if self.pump_on else -5
        self._soil_raw = int(
            _clamp(self._soil_raw + rng.randint(-18, 18) + trend, 0, 4095)
        )
        self._soil_temp = _clamp(
            self._soil_temp + rng.uniform(-0.3, 0.3) - (0.08 if self.pump_on else 0.0),
            -10,
            60,
        )
        self._air_temp = _clamp(self._air_temp + rng.uniform(-0.4, 0.4), -10, 60)
        self._humidity = _clamp(self._humidity + rng.uniform(-1.2, 1.2), 0, 100)

        err = [name for name in self.faults]
        return {
            "v": CONTRACT_VERSION,
            "node_id": self.node_id,
            "seq": self.seq,
            "uptime_s": self._now_iso_uptime(),
            "soil_raw": None if "soil_raw" in self.faults else self._soil_raw,
            "soil_temp_c": None if "soil_temp_c" in self.faults else round(self._soil_temp, 1),
            "air_temp_c": None if "air_temp_c" in self.faults else round(self._air_temp, 1),
            "humidity_pct": None if "humidity_pct" in self.faults else round(self._humidity, 1),
            "pump_on": self.pump_on,
            "rssi": rng.randint(-75, -50),
            "fw": FW_VERSION,
            "err": sorted(err),
        }

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------
    def handle_command(self, payload: bytes | str) -> AcknowledgementMessage | None:
        data = self._parse(payload)
        if data is None:
            return None

        cmd_id = data.get("cmd_id")
        if not isinstance(cmd_id, str) or not cmd_id.strip():
            LOG.warning("Command without cmd_id ignored on %s", self.node_id)
            return None

        target = data.get("node_id")
        if target is not None and target != self.node_id:
            if target in FARM_NODE_IDS:
                LOG.debug("Command %s targets %s, not %s", cmd_id, target, self.node_id)
                return None

        if cmd_id in self._processed:
            LOG.info("Duplicate command ignored: %s on %s", cmd_id, self.node_id)
            self._publish_ack(self._processed[cmd_id])
            return self._processed[cmd_id]

        reason = self._rejection_reason(data)
        if reason is not None:
            ack = self._store_ack(cmd_id, "rejected", reason=reason)
            LOG.warning("Command %s rejected on %s: %s", cmd_id, self.node_id, reason)
            return ack

        try:
            command = CommandMessage.model_validate(data)
        except ValidationError as exc:
            LOG.warning("Command %s rejected on %s: bad_format (%s)", cmd_id, self.node_id, exc)
            return self._store_ack(cmd_id, "rejected", reason="bad_format")

        if command.command == "on":
            self._start_pump(command)
        else:
            self._stop_pump(command.cmd_id, state="done")
        return self._processed.get(cmd_id)

    def _parse(self, payload: bytes | str) -> dict[str, Any] | None:
        try:
            raw = payload.decode("utf-8") if isinstance(payload, (bytes, bytearray)) else payload
            data = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            LOG.warning("Malformed command payload ignored on %s", self.node_id)
            return None
        if not isinstance(data, dict):
            LOG.warning("Command payload is not an object on %s", self.node_id)
            return None
        return data

    def _rejection_reason(self, data: Mapping[str, Any]) -> str | None:
        if data.get("v") != CONTRACT_VERSION:
            return "bad_format"
        if data.get("node_id") != self.node_id:
            return "bad_format"
        if data.get("actuator") != "pump":
            return "unknown_actuator"
        command = data.get("command")
        if command not in ("on", "off"):
            return "bad_format"
        if command == "on":
            duration = data.get("duration_s")
            if not isinstance(duration, int) or isinstance(duration, bool):
                return "bad_format"
            if duration < 1:
                return "bad_format"
            if duration > MAX_DURATION_S:
                return "max_duration"
        return None

    def _start_pump(self, command: CommandMessage) -> None:
        assert command.duration_s is not None
        self.pump_on = True
        self.active_cmd_id = command.cmd_id
        # A replacement ON replaces the deadline; timers never stack.
        self.pump_deadline = self.clock() + command.duration_s
        self._store_ack(command.cmd_id, "started")
        LOG.info(
            "Command started: %s on %s for %ss", command.cmd_id, self.node_id, command.duration_s
        )

    def _stop_pump(self, cmd_id: str | None, *, state: str) -> None:
        was_on = self.pump_on
        active = self.active_cmd_id
        self.pump_on = False
        self.pump_deadline = None
        self.active_cmd_id = None
        if was_on:
            LOG.info("Command stopped: %s on %s (%s)", cmd_id or active, self.node_id, state)
            if active and active != cmd_id:
                self._store_ack(active, state)
        if cmd_id is not None:
            self._store_ack(cmd_id, state)

    def _check_actuators(self, now: float) -> None:
        if self.pump_on and self.pump_deadline is not None and now >= self.pump_deadline:
            cmd_id = self.active_cmd_id
            LOG.info("Command deadline reached: %s on %s", cmd_id, self.node_id)
            self._stop_pump(cmd_id, state="done")

    def _on_heartbeat_timeout(self) -> None:
        if self.pump_on:
            self._stop_pump(self.active_cmd_id, state="expired")

    # ------------------------------------------------------------------
    # Acknowledgements
    # ------------------------------------------------------------------
    def _store_ack(
        self,
        cmd_id: str,
        state: str,
        *,
        reason: str | None = None,
    ) -> AcknowledgementMessage:
        ack = AcknowledgementMessage(
            v=CONTRACT_VERSION,
            cmd_id=cmd_id,
            node_id=self.node_id,
            state=state,
            pump_on=self.pump_on,
            reason=reason,
        )
        self._processed[cmd_id] = ack
        self._processed.move_to_end(cmd_id)
        while len(self._processed) > COMMAND_CACHE_SIZE:
            self._processed.popitem(last=False)
        self._publish_ack(ack)
        return ack

    def _publish_ack(self, ack: AcknowledgementMessage) -> None:
        self.client.publish(
            self.config.ack_topic(self.node_id),
            ack.model_dump_json(),
            qos=QOS_ACK,
            retain=False,
        )

    def shutdown(self) -> None:
        if self.pump_on:
            self._stop_pump(self.active_cmd_id, state="done")
        super().shutdown()


class ReservoirNode(SimulatedNode):
    """Simulated reservoir node. It has no actuator and never gets commands."""

    node_type = "reservoir"
    supports_commands = False
    telemetry_model = ReservoirTelemetry

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._dist_cm = self.rng.uniform(38.0, 46.0)
        self._lux = self.rng.uniform(16000.0, 20000.0)
        self._rain_raw = self.rng.randint(3900, 4020)

    def build_telemetry(self) -> dict[str, Any]:
        rng = self.rng
        self._dist_cm = _clamp(self._dist_cm + rng.uniform(-1.5, 1.5), 20, 400)
        self._lux = _clamp(self._lux + rng.uniform(-600, 600), 0, 65535)
        self._rain_raw = int(_clamp(self._rain_raw + rng.randint(-40, 40), 0, 4095))

        err = [name for name in self.faults]
        return {
            "v": CONTRACT_VERSION,
            "node_id": self.node_id,
            "seq": self.seq,
            "uptime_s": self._now_iso_uptime(),
            "dist_cm": None if "dist_cm" in self.faults else round(self._dist_cm, 1),
            "lux": None if "lux" in self.faults else round(self._lux, 0),
            "rain_raw": None if "rain_raw" in self.faults else self._rain_raw,
            "rssi": rng.randint(-75, -50),
            "fw": FW_VERSION,
            "err": sorted(err),
        }


# =====================================
# SIMULATOR
# =====================================


class Simulator:
    """Owns the simulated nodes and drives their timers."""

    def __init__(
        self,
        config: SimulatorConfig,
        *,
        client_factory: Callable[[str], Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
        ip_address: str | None = None,
    ) -> None:
        self.config = config
        self.clock = clock
        self.ip_address = ip_address or _local_ip()
        self._client_factory = client_factory or _default_client_factory(config)
        self._stop = threading.Event()
        self.nodes: dict[str, SimulatedNode] = {}
        self.clients: dict[str, Any] = {}
        self._build_nodes()

    def _build_nodes(self) -> None:
        client_ids: set[str] = set()
        for node_id in self.config.active_farm_ids:
            self._add_node(
                FarmNode,
                node_id=node_id,
                interval_s=self.config.farm_telemetry_interval_s,
                client_ids=client_ids,
            )
        self._add_node(
            ReservoirNode,
            node_id=self.config.reservoir_node_id,
            interval_s=self.config.reservoir_telemetry_interval_s,
            client_ids=client_ids,
        )

    def _add_node(
        self,
        node_class: type[SimulatedNode],
        *,
        node_id: str,
        interval_s: int,
        client_ids: set[str],
    ) -> None:
        client_id = self.config.client_id(node_id)
        if client_id in client_ids:
            raise SimulatorConfigError(
                f"Duplicate MQTT client ID {client_id!r}. "
                "Set a unique SIM_INSTANCE_ID for each simulator instance."
            )
        client_ids.add(client_id)
        client = self._client_factory(client_id)
        self.clients[client_id] = client
        self.nodes[node_id] = node_class(
            node_id=node_id,
            interval_s=interval_s,
            client=client,
            clock=self.clock,
            heartbeat_timeout_s=self.config.heartbeat_timeout_s,
            rng=_rng_for(self.config.seed, node_id),
            config=self.config,
            ip_address=self.ip_address,
        )

    # ------------------------------------------------------------------
    def start(self) -> None:
        LOG.info("Simulator starting on %s:%s", self.config.host, self.config.port)
        LOG.info("Active simulated nodes: %s", ", ".join(sorted(self.nodes)))
        for node in self.nodes.values():
            node.connect()

    def tick(self) -> None:
        now = self.clock()
        for node in self.nodes.values():
            node.tick(now)

    def run(self, poll_interval_s: float = 0.1) -> None:
        self.start()
        try:
            while not self._stop.is_set():
                self.tick()
                self._stop.wait(poll_interval_s)
        except KeyboardInterrupt:
            LOG.info("Keyboard interrupt received")
        finally:
            self.stop()

    def stop(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        LOG.info("Simulator shutting down")
        for node in self.nodes.values():
            node.shutdown()


def _default_client_factory(config: SimulatorConfig) -> Callable[[str], Any]:
    def factory(client_id: str) -> Any:
        client = mqtt.Client(
            callback_api_version=CallbackAPIVersion.VERSION2,
            client_id=client_id,
            protocol=config.mqtt_protocol,
        )
        client.username_pw_set(config.sim_user, config.sim_password)
        return client

    return factory


# =====================================
# CLI
# =====================================


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m sim.simulator",
        description="Samanvay MQTT simulator skeleton (contract v1.0).",
    )
    parser.add_argument("--host", help="MQTT broker host (default: MQTT_HOST)")
    parser.add_argument("--port", type=int, help="MQTT broker port (default: MQTT_PORT)")
    parser.add_argument("--seed", type=int, help="Deterministic random seed (default: SIM_SEED)")
    parser.add_argument("--log-level", help="Logging level (default: LOG_LEVEL)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        config = SimulatorConfig.from_env()
    except SimulatorConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    overrides: dict[str, Any] = {}
    if args.host:
        overrides["host"] = args.host
    if args.port:
        overrides["port"] = args.port
    if args.seed is not None:
        overrides["seed"] = args.seed
    if overrides:
        config = replace(config, **overrides)

    level_name = (args.log_level or os.getenv("LOG_LEVEL") or "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, level_name, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    LOG.info(
        "Simulator config: host=%s port=%s protocol=%s farms=%s reservoir=%s seed=%s",
        config.host,
        config.port,
        config.protocol,
        ",".join(config.active_farm_ids),
        config.reservoir_node_id,
        config.seed,
    )
    simulator = Simulator(config)
    try:
        simulator.run()
    except OSError as exc:
        LOG.error("Cannot connect to MQTT broker: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
