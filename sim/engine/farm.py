"""Virtual farm node (S-13).

Behaves like a contract v1.0 node: raw telemetry, status, timed commands,
acknowledgements and the 60-second heartbeat failsafe. It never touches real
hardware.
"""

from __future__ import annotations

import json
import logging
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from backend.app.schemas import (
    AcknowledgementMessage,
    CommandMessage,
    FarmTelemetry,
    HeartbeatMessage,
)
from sim.engine import random as sim_random
from sim.engine.faults import FaultSpec
from sim.engine.sensor import SoilSensor, SoilSensorConfig
from sim.engine.soil import SoilModel
from sim.engine.weather import WeatherSample

LOG = logging.getLogger("samanvay.sim.farm")

CONTRACT_VERSION = 1
FW_VERSION = "1.0.0"
MAX_DURATION_S = 60
COMMAND_CACHE_SIZE = 128


@dataclass(frozen=True)
class FarmConfig:
    node_id: str
    initial_moisture_pct: float = 45.0
    initial_soil_temp_c: float | None = None
    soil: SoilModel = field(default_factory=SoilModel)
    sensor: SoilSensorConfig = field(default_factory=SoilSensorConfig)
    flow_lps: float = 0.06
    pct_per_litre: float = 2.0
    ip_address: str = "127.0.0.1"


class FaultTracker:
    """Snapshot of active fault specs for one node at a given virtual time."""

    def __init__(self, specs: list[FaultSpec] | tuple[FaultSpec, ...] = ()) -> None:
        self.specs = tuple(specs)

    def active(self, elapsed_s: float, fault_type: str) -> list[FaultSpec]:
        return [spec for spec in self.specs if spec.type == fault_type and spec.active(elapsed_s)]


class FarmSimulator:
    node_type = "farm"
    supports_commands = True
    interval_s = 10
    heartbeat_timeout_s = 60

    def __init__(
        self,
        config: FarmConfig,
        *,
        seed: int,
        faults: list[FaultSpec] | tuple[FaultSpec, ...] = (),
        start_epoch_s: float = 0.0,
    ) -> None:
        self.config = config
        self.node_id = config.node_id
        self.seed = seed
        self.faults = FaultTracker(faults)
        self.start_epoch_s = start_epoch_s

        self.moisture_pct = float(config.initial_moisture_pct)
        self.soil_temp_c = (
            float(config.initial_soil_temp_c)
            if config.initial_soil_temp_c is not None
            else 24.0
        )
        self.sensor = SoilSensor(
            node_id=config.node_id,
            config=config.sensor,
            seed=sim_random.derive_seed(seed, "sensor", config.node_id),
        )

        # Node state. Timestamps are virtual epoch seconds.
        self.seq = 0
        self.uptime_s = 0.0
        self.connected = True
        self.next_telemetry_at = 0.0
        self.last_heartbeat_at = float(start_epoch_s)
        self.heartbeat_expired = False
        self.rebooted_at: float | None = None
        self.telemetry_count = 0
        self._publish = None
        self._virtual_now = float(start_epoch_s)
        self.last_ack: AcknowledgementMessage | None = None
        self._status_changes: list[tuple[str, float]] = []
        self._pending_reboot = False

        # Actuator state (virtual only)
        self.pump_on = False
        self.active_cmd_id: str | None = None
        self.pump_deadline: float | None = None
        self.effective_flow_lps = 0.0
        self._processed: OrderedDict[str, AcknowledgementMessage] = OrderedDict()
        self._last_stuck_raw: int | None = None
        self._disconnect_reported = False
        self.last_weather: WeatherSample | None = None
        self.irrigated_seconds = 0.0
        self.irrigated_litres = 0.0

    # ------------------------------------------------------------------
    # Fault helpers
    # ------------------------------------------------------------------
    def _fault(self, elapsed_s: float, fault_type: str) -> FaultSpec | None:
        active = self.faults.active(elapsed_s, fault_type)
        return active[0] if active else None

    def _is_offline(self, elapsed_s: float) -> bool:
        if self._fault(elapsed_s, "DROPPED_NODE") is not None:
            return True
        flapping = self._fault(elapsed_s, "WIFI_FLAPPING")
        if flapping is not None:
            windows = flapping.params.get("windows") or []
            for window in windows:
                start = float(window.get("start_s", flapping.start_s))
                duration = float(window.get("duration_s", flapping.duration_s))
                if start <= elapsed_s < start + duration:
                    return True
        return False

    # ------------------------------------------------------------------
    # Physics and sensing
    # ------------------------------------------------------------------
    def step(
        self,
        *,
        now: float,
        elapsed_s: float,
        dt_s: float,
        weather: WeatherSample,
        reservoir_volume_l: float,
        reservoir_capacity_l: float,
        flow_scale: float = 1.0,
        status_callback=None,
    ) -> dict[str, Any]:
        self.last_weather = weather
        self._virtual_now = now
        scale = max(0.0, min(1.0, float(flow_scale)))
        if not self.connected:
            # A disconnected node still advances virtual uptime but publishes nothing.
            self.uptime_s += dt_s
            self._handle_connectivity(elapsed_s, now)
            return {"pumped_lps": 0.0}

        self._handle_connectivity(elapsed_s, now)
        self._check_heartbeat(now, elapsed_s)
        self._check_actuator(now, elapsed_s)

        not_responding = self._fault(elapsed_s, "PUMP_NOT_RESPONDING")
        no_flow = bool(not_responding and not_responding.params.get("mode") == "no_flow")
        empty_tank = reservoir_volume_l <= 0.0

        pump_active_seconds = 0.0
        pumped_lps = 0.0
        if self.pump_on and self.pump_deadline is not None:
            pump_active_seconds = min(dt_s, max(0.0, self.pump_deadline - (now - dt_s)))
        effective = (
            self.pump_on
            and not no_flow
            and not empty_tank
            and pump_active_seconds > 0.0
            and scale > 0.0
        )
        flow_lps = self.config.flow_lps * scale if effective else 0.0
        self.effective_flow_lps = flow_lps
        if effective:
            pumped_lps = flow_lps
            self.irrigated_seconds += pump_active_seconds * scale
            self.irrigated_litres += flow_lps * pump_active_seconds

        moisture_model = SoilModel(
            k_per_hour=self.config.soil.k_per_hour,
            m_min=self.config.soil.m_min,
            flow_lps=flow_lps if effective else 0.0,
            pct_per_litre=self.config.pct_per_litre,
            rain_gain_pct_per_hour_per_mm=self.config.soil.rain_gain_pct_per_hour_per_mm,
            min_temp_factor=self.config.soil.min_temp_factor,
        )
        self.moisture_pct = moisture_model.step(
            self.moisture_pct,
            dt_seconds=dt_s,
            air_temp_c=weather.air_temp_c,
            pump_on=effective,
            rain_mm_per_hour=weather.rain_mm_per_hour,
            pump_active_seconds=pump_active_seconds if effective else 0.0,
        )

        target_soil_temp = weather.air_temp_c * 0.75 + 4.0
        if effective:
            target_soil_temp -= 0.5
        # First-order lag, deterministic; soil temperature moves slowly.
        alpha = min(1.0, dt_s / 1800.0)
        self.soil_temp_c += (target_soil_temp - self.soil_temp_c) * alpha
        self.soil_temp_c = max(-10.0, min(60.0, self.soil_temp_c))
        self.uptime_s += dt_s
        return {"pumped_lps": pumped_lps, "pump_active_seconds": pump_active_seconds}

    def _handle_connectivity(self, elapsed_s: float, now: float) -> None:
        self._virtual_now = now
        offline = self._is_offline(elapsed_s)
        if offline and self.connected:
            self.connected = False
            self._disconnect_reported = True
            dropped = self._fault(elapsed_s, "DROPPED_NODE")
            self._pending_reboot = bool(dropped and dropped.params.get("reboot"))
            self.status_changes.append(("offline", now))
            # Dropping the link stops the virtual actuator. A Last Will marks
            # the node offline on the broker.
            if self.pump_on:
                self._stop_pump(self.active_cmd_id, state="done")
        elif not offline and not self.connected:
            self.connected = True
            reboot = self._pending_reboot
            self._pending_reboot = False
            if reboot:
                self.seq = 0
                self.uptime_s = 0.0
                self.rebooted_at = now
            self.status_changes.append(("online", now))
            self.last_heartbeat_at = now
            self.heartbeat_expired = False

    @property
    def status_changes(self) -> list[tuple[str, float]]:
        return self._status_changes

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------
    def handle_command(
        self, payload: bytes | str, *, now: float, elapsed_s: float
    ) -> AcknowledgementMessage | None:
        if not self.connected:
            return None
        data = self._parse(payload)
        if data is None:
            return None
        cmd_id = data.get("cmd_id")
        if not isinstance(cmd_id, str) or not cmd_id.strip():
            return None
        target = data.get("node_id")
        if target is not None and target != self.node_id:
            return None
        if cmd_id in self._processed:
            self._publish_ack(self._processed[cmd_id])
            return self._processed[cmd_id]

        reason = self._rejection_reason(data)
        if reason is not None:
            return self._store_ack(cmd_id, "rejected", now=now, reason=reason)

        not_responding = self._fault(elapsed_s, "PUMP_NOT_RESPONDING")
        if not_responding is not None:
            mode = not_responding.params.get("mode", "no_ack")
            if mode == "reject":
                return self._store_ack(
                    cmd_id,
                    "rejected",
                    now=now,
                    reason=str(not_responding.params.get("reason", "lockout")),
                )
            if mode == "no_ack":
                LOG.info("Simulated pump not responding: %s on %s", cmd_id, self.node_id)
                return None

        try:
            command = CommandMessage.model_validate(data)
        except ValidationError:
            return self._store_ack(cmd_id, "rejected", now=now, reason="bad_format")

        if command.command == "on":
            assert command.duration_s is not None
            self.pump_on = True
            self.active_cmd_id = command.cmd_id
            self.pump_deadline = now + command.duration_s
            return self._store_ack(command.cmd_id, "started", now=now)
        self._stop_pump(command.cmd_id, state="done", now=now)
        return self._processed.get(command.cmd_id)

    def _parse(self, payload: bytes | str) -> dict[str, Any] | None:
        try:
            raw = payload.decode("utf-8") if isinstance(payload, (bytes, bytearray)) else payload
            data = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def _rejection_reason(self, data: dict[str, Any]) -> str | None:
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

    def _check_actuator(self, now: float, elapsed_s: float) -> None:
        if self.pump_on and self.pump_deadline is not None and now >= self.pump_deadline:
            self._stop_pump(self.active_cmd_id, state="done", now=now)

    def _stop_pump(
        self, cmd_id: str | None, *, state: str, now: float | None = None
    ) -> None:
        was_on = self.pump_on
        active = self.active_cmd_id
        self.pump_on = False
        self.pump_deadline = None
        self.active_cmd_id = None
        self.effective_flow_lps = 0.0
        stamp = self._virtual_now if now is None else now
        if active and active != cmd_id:
            self._store_ack(active, state, now=stamp)
        if was_on and cmd_id is not None:
            self._store_ack(cmd_id, state, now=stamp)
        elif cmd_id is not None and cmd_id not in self._processed:
            self._store_ack(cmd_id, state, now=stamp)

    def _store_ack(
        self, cmd_id: str, state: str, *, now: float, reason: str | None = None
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
        if self._publish is not None:
            self._publish(
                f"samanvay/irrigation/{self.node_id}/ack",
                ack.model_dump_json(),
                qos=1,
                retain=False,
            )
        self.last_ack = ack

    # ------------------------------------------------------------------
    # Heartbeat watchdog
    # ------------------------------------------------------------------
    def handle_heartbeat(self, payload: bytes | str, *, now: float) -> bool:
        try:
            raw = payload.decode("utf-8") if isinstance(payload, (bytes, bytearray)) else payload
            HeartbeatMessage.model_validate(json.loads(raw))
        except (ValueError, UnicodeDecodeError, ValidationError):
            return False
        self.last_heartbeat_at = now
        self.heartbeat_expired = False
        return True

    def _check_heartbeat(self, now: float, elapsed_s: float) -> None:
        if self.heartbeat_expired:
            return
        if now - self.last_heartbeat_at < self.heartbeat_timeout_s:
            return
        self.heartbeat_expired = True
        if self.pump_on:
            self._stop_pump(self.active_cmd_id, state="expired", now=now)

    # ------------------------------------------------------------------
    # Telemetry
    # ------------------------------------------------------------------
    def build_telemetry(self, *, elapsed_s: float, weather: WeatherSample) -> dict[str, Any]:
        errors: list[str] = []
        stuck = self._fault(elapsed_s, "STUCK_SENSOR")
        if stuck is not None and stuck.sensor in ("soil_raw", "soil_moisture", "soil"):
            if self._last_stuck_raw is None:
                self._last_stuck_raw = self.sensor.read(
                    self.moisture_pct,
                    elapsed_s=elapsed_s,
                    sample_index=self.telemetry_count,
                )
            soil_raw: int | None = self._last_stuck_raw
        else:
            self._last_stuck_raw = None
            soil_raw = self.sensor.read(
                self.moisture_pct,
                elapsed_s=elapsed_s,
                sample_index=self.telemetry_count,
            )

        spike = self._fault(elapsed_s, "SPIKE")
        if spike is not None and spike.sensor in ("soil_raw", "soil_moisture", "soil"):
            interval = float(spike.params.get("every_s", 0.0) or 0.0)
            spike_seconds = float(spike.params.get("spike_seconds", 10.0) or 10.0)
            offset = int(spike.params.get("offset_raw", 800))
            if spike.params.get("out_of_range"):
                soil_raw = None
                errors.append("soil_raw")
            elif interval > 0.0:
                position = (elapsed_s - spike.start_s) % interval
                if position < spike_seconds:
                    soil_raw = int(max(0, min(4095, (soil_raw or 0) + offset)))
            elif spike.active(elapsed_s):
                soil_raw = int(max(0, min(4095, (soil_raw or 0) + offset)))

        slow = self._fault(elapsed_s, "SLOW_DRIFT")
        if slow is not None and slow.sensor in ("soil_raw", "soil_moisture", "soil"):
            rate = float(slow.params.get("rate_pct_per_hour", 2.0))
            self.sensor.drift_bias_pct = rate * max(0.0, elapsed_s - slow.start_s) / 3600.0
        else:
            self.sensor.drift_bias_pct = 0.0

        missing = self._fault(elapsed_s, "SENSOR_FAILURE")
        if missing is not None and missing.sensor == "soil_raw":
            soil_raw = None
            errors.append("soil_raw")

        if self._fault(elapsed_s, "WIFI_FLAPPING") is not None:
            # Packet interruption can drop a sample while the link is flapping.
            flaps = self._fault(elapsed_s, "WIFI_FLAPPING")
            if flaps is not None and flaps.params.get("drop_telemetry"):
                soil_raw = None

        payload = {
            "v": CONTRACT_VERSION,
            "node_id": self.node_id,
            "seq": self.seq,
            "uptime_s": int(self.uptime_s),
            "soil_raw": soil_raw,
            "soil_temp_c": round(self.soil_temp_c, 1),
            "air_temp_c": round(weather.air_temp_c, 1),
            "humidity_pct": round(weather.humidity_pct, 1),
            "pump_on": bool(self.pump_on and self.connected),
            "rssi": -60 - (self.seq % 7),
            "fw": FW_VERSION,
            "err": sorted(set(errors)),
        }
        return payload

    def validate_telemetry(self, payload: dict[str, Any]) -> bool:
        try:
            FarmTelemetry.model_validate(payload)
        except ValidationError:
            LOG.error("Simulated farm telemetry failed validation for %s", self.node_id)
            return False
        return True

    def next_telemetry(
        self, *, elapsed_s: float, weather: WeatherSample
    ) -> tuple[dict[str, Any], bool]:
        payload = self.build_telemetry(elapsed_s=elapsed_s, weather=weather)
        if not self.validate_telemetry(payload):
            return payload, False
        self.seq += 1
        self.telemetry_count += 1
        return payload, True
