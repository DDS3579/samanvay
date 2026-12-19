"""Deterministic simulation runtime for S-13.

Owns the virtual world: weather, reservoir, virtual farm nodes, fault
timeline, virtual clock and the MQTT-shaped transport. It never opens a socket
by itself; the caller supplies a transport (loopback, test broker or the
dedicated simulation MQTT broker).
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from sim.engine.clock import DEFAULT_STEP_S, SimulationClock, validate_speed
from sim.engine.farm import FarmSimulator
from sim.engine.faults import FaultTimeline
from sim.engine.reservoir import ReservoirSimulator
from sim.engine.weather import WeatherModel
from sim.mqtt import topics
from sim.scenarios import Scenario, load_scenario

LOG = logging.getLogger("samanvay.sim.runtime")

PROVENANCE = "SIMULATED"
FIRMWARE_VERSION = "1.0.0"


def _json(payload: Any) -> str:
    if isinstance(payload, str):
        return payload
    return json.dumps(payload, separators=(",", ":"))


class LoopbackTransport:
    """In-memory transport: publishes go straight back to the runtime."""

    def __init__(self) -> None:
        self.handler: Callable[[str, str], None] | None = None
        self.sent: list[dict[str, Any]] = []

    def set_message_handler(self, handler: Callable[[str, str], None]) -> None:
        self.handler = handler

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
        self.sent.append({"topic": topic, "payload": payload, "qos": qos, "retain": retain})
        if self.handler is None:
            return
        # Only messages a node subscribes to are delivered back.
        if topic == topics.HEARTBEAT_TOPIC or topic.endswith("/cmd"):
            self.handler(topic, payload)

    def connect(self) -> None:
        return None

    def disconnect(self) -> None:
        return None


@dataclass
class RuntimeState:
    state: str = "idle"  # idle | running | paused | stopped


class SimulationRuntime:
    """One deterministic virtual irrigation world."""

    def __init__(
        self,
        scenario: Scenario | str,
        *,
        seed: int | None = None,
        speed: float | None = None,
        start_epoch_s: float | None = None,
        transport: Any | None = None,
        step_s: float = DEFAULT_STEP_S,
        on_fault: Callable[[dict[str, Any]], None] | None = None,
        on_status: Callable[[dict[str, Any]], None] | None = None,
        max_published: int = 5000,
    ) -> None:
        self.scenario = load_scenario(scenario) if isinstance(scenario, str) else scenario
        self.seed = int(self.scenario.seed if seed is None else seed)
        self.start_epoch_s = float(
            self.scenario.start_epoch_s if start_epoch_s is None else start_epoch_s
        )
        initial_speed = self.scenario.default_speed if speed is None else speed
        self.clock = SimulationClock(
            start_epoch=self.start_epoch_s, speed=validate_speed(initial_speed)
        )
        self.step_s = float(step_s)
        if self.step_s <= 0:
            raise ValueError("step_s must be positive.")
        self.transport = transport if transport is not None else LoopbackTransport()
        self.on_fault = on_fault
        self.on_status = on_status
        self.published: deque[dict[str, Any]] = deque(maxlen=max_published)
        self.seq_log: list[dict[str, Any]] = []
        self.status = RuntimeState()
        self.run_id: str | None = None
        self._processed_elapsed = 0.0
        self._state = "idle"
        self._lock = threading.RLock()
        self._fault_events: list[dict[str, Any]] = []
        self._heartbeat_seq = 0
        self._build_world()
        self.transport.set_message_handler(self.deliver)
        self.last_weather = self.weather_model.sample(
            0.0, start_epoch_s=self.start_epoch_s
        )

    # ------------------------------------------------------------------
    # World construction
    # ------------------------------------------------------------------
    def _build_world(self) -> None:
        self.weather_model = WeatherModel(config=self.scenario.weather, seed=self.seed)
        self.fault_timeline = FaultTimeline(list(self.scenario.faults))
        reservoir_faults = [
            fault for fault in self.scenario.faults if fault.node_id == "reservoir"
        ]
        self.reservoir = ReservoirSimulator(
            self.scenario.reservoir,
            seed=self.seed,
            faults=reservoir_faults,
            start_epoch_s=self.start_epoch_s,
        )
        self.reservoir.interval_s = self.scenario.reservoir_interval_s
        self.reservoir.heartbeat_timeout_s = self.scenario.heartbeat_timeout_s
        self.farms: dict[str, FarmSimulator] = {}
        for node_id, config in self.scenario.farms.items():
            farm_faults = [
                fault for fault in self.scenario.faults if fault.node_id == node_id
            ]
            farm = FarmSimulator(
                config,
                seed=self.seed,
                faults=farm_faults,
                start_epoch_s=self.start_epoch_s,
            )
            farm.interval_s = self.scenario.farm_interval_s
            farm.heartbeat_timeout_s = self.scenario.heartbeat_timeout_s
            farm._publish = self._publish
            self.farms[node_id] = farm
        self.reservoir._publish = self._publish
        self._next_heartbeat_at = float(self.scenario.heartbeat_interval_s)
        self._reservoir_next_at = 0.0
        self._reservoir_offline = False
        self._farm_next_at = {node_id: 0.0 for node_id in self.farms}

    def _reset_world(self) -> None:
        self.clock.reset(start_epoch=self.start_epoch_s, speed=self.clock.speed)
        self._processed_elapsed = 0.0
        self._heartbeat_seq = 0
        self._fault_events = []
        self.published.clear()
        self.seq_log.clear()
        self.run_id = None
        self._build_world()

    # ------------------------------------------------------------------
    # Transport
    # ------------------------------------------------------------------
    def _publish(
        self,
        topic: str,
        payload: Any,
        *,
        qos: int = 0,
        retain: bool = False,
    ) -> None:
        text = _json(payload)
        self.published.append(
            {
                "topic": topic,
                "payload": text,
                "qos": qos,
                "retain": retain,
                "elapsed_s": self.clock.elapsed,
            }
        )
        self.transport.publish(topic, text, qos, retain)

    def deliver(self, topic: str, payload: bytes | str) -> None:
        """Deliver one MQTT message that a virtual node subscribes to."""
        text = payload.decode("utf-8") if isinstance(payload, (bytes, bytearray)) else payload
        now = self.clock.now
        elapsed = self.clock.elapsed
        if topic == topics.HEARTBEAT_TOPIC:
            for farm in self.farms.values():
                if farm.connected:
                    farm.handle_heartbeat(text, now=now)
            return
        for node_id, farm in self.farms.items():
            if topic == topics.command_topic(node_id):
                farm.handle_command(text, now=now, elapsed_s=elapsed)
                return

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self) -> str:
        with self._lock:
            if self._state in ("running", "paused"):
                raise RuntimeError("Simulation is already running.")
            if self._state == "stopped":
                raise RuntimeError("Simulation is stopped. Reset it before start.")
            self.run_id = f"sim-{uuid.uuid4().hex[:12]}"
            self._state = "running"
            self.clock.paused = False
            self.clock.stopped = False
            self.transport.connect()
            for node_id in self._node_ids():
                self._publish_status(node_id, "online")
            self._emit("sim_started", self.status_payload())
            LOG.info(
                "Simulation started: run=%s scenario=%s seed=%s speed=%sx",
                self.run_id,
                self.scenario.id,
                self.seed,
                self.clock.speed,
            )
            return self.run_id

    def pause(self) -> dict[str, Any]:
        with self._lock:
            if self._state != "running":
                raise RuntimeError("Only a running simulation can be paused.")
            self.clock.pause()
            self._state = "paused"
            self._emit("sim_paused", self.status_payload())
            return self.status_payload()

    def resume(self) -> dict[str, Any]:
        with self._lock:
            if self._state != "paused":
                raise RuntimeError("Only a paused simulation can be resumed.")
            self.clock.resume()
            self._state = "running"
            self._emit("sim_resumed", self.status_payload())
            return self.status_payload()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            if self._state in ("stopped", "idle"):
                raise RuntimeError("Simulation is not running.")
            self._state = "stopped"
            self.clock.stop()
            for farm in self.farms.values():
                if farm.pump_on:
                    farm._stop_pump(farm.active_cmd_id, state="done", now=self.clock.now)
            for node_id in self._node_ids():
                self._publish_status(node_id, "offline")
            self.transport.disconnect()
            self._emit("sim_stopped", self.status_payload())
            return self.status_payload()

    def reset(self) -> dict[str, Any]:
        with self._lock:
            if self._state == "running":
                raise RuntimeError("Pause or stop the simulation before reset.")
            self._reset_world()
            self._state = "idle"
            self.clock.paused = False
            self.clock.stopped = False
            payload = self.status_payload()
            self._emit("sim_reset", payload)
            return payload

    def set_speed(self, speed: float) -> float:
        return self.clock.set_speed(speed)

    def _node_ids(self) -> list[str]:
        return [*self.farms, "reservoir"]

    def _publish_status(self, node_id: str, state: str) -> None:
        payload: dict[str, Any] = {"v": 1, "state": state}
        if state == "online":
            payload["fw"] = FIRMWARE_VERSION
            payload["ip"] = "127.0.0.1"
        self._publish(topics.status_topic(node_id), payload, qos=topics.QOS_STATUS, retain=True)

    # ------------------------------------------------------------------
    # Time advance
    # ------------------------------------------------------------------
    @property
    def state(self) -> RuntimeState:
        return self.status

    def advance_wall(self, wall_seconds: float) -> float:
        """Advance virtual time from wall time, respecting pause and speed."""
        with self._lock:
            if self._state != "running":
                return 0.0
            whole = self.clock.advance_wall(wall_seconds)
            if whole > 0:
                self._process_until(self.clock.elapsed)
            return whole

    def advance_virtual(self, seconds: float) -> float:
        """Advance by an exact number of virtual seconds (tests, stepping)."""
        with self._lock:
            if self._state != "running":
                return 0.0
            advanced = self.clock.step(seconds)
            if advanced > 0:
                self._process_until(self.clock.elapsed)
            return advanced

    def _process_until(self, target_elapsed: float) -> None:
        while self._processed_elapsed + 1e-9 < target_elapsed:
            dt = min(self.step_s, target_elapsed - self._processed_elapsed)
            self._processed_elapsed += dt
            self._fixed_step(self._processed_elapsed, dt)
            if self._processed_elapsed >= self.scenario.duration_s - 1e-9:
                LOG.info("Scenario duration reached; stopping simulation")
                self._state = "stopped"
                self.clock.stop()
                for farm in self.farms.values():
                    if farm.pump_on:
                        farm._stop_pump(farm.active_cmd_id, state="done", now=self.clock.now)
                self._emit("sim_stopped", self.status_payload())
                break

    def _fixed_step(self, elapsed: float, dt: float) -> None:
        now = self.start_epoch_s + elapsed
        self.clock.now_epoch = now
        self._virtual_now = now

        # 1. Fault timeline transitions
        for transition in self.fault_timeline.update(elapsed):
            entry = {
                "elapsed_s": elapsed,
                "transition": transition["event"],
                "fault": transition["fault"],
            }
            self._fault_events.append(entry)
            self._emit("sim_fault", entry)
            fault = entry.get("fault") or {}
            if (
                fault.get("node_id") == "reservoir"
                and fault.get("type") == "DROPPED_NODE"
            ):
                if entry.get("transition") == "injected":
                    self._reservoir_offline = True
                    self._publish_status("reservoir", "offline")
                elif entry.get("transition") == "recovered":
                    self._reservoir_offline = False
                    self._publish_status("reservoir", "online")

        weather = self.weather_model.sample(elapsed, start_epoch_s=self.start_epoch_s)
        self.last_weather = weather

        # 2. Connectivity/status transitions before physics
        for farm in self.farms.values():
            was_connected = farm.connected
            farm._handle_connectivity(elapsed, now)
            if was_connected and not farm.connected:
                self._publish_status(farm.node_id, "offline")
            elif not was_connected and farm.connected:
                self._publish_status(farm.node_id, "online")

        # 3. Requested pump flow from connected farms
        requested = 0.0
        requests: dict[str, float] = {}
        for node_id, farm in self.farms.items():
            lps = 0.0
            if farm.connected and farm.pump_on and farm.pump_deadline is not None:
                not_responding = farm._fault(elapsed, "PUMP_NOT_RESPONDING")
                no_flow = bool(
                    not_responding and not_responding.params.get("mode") == "no_flow"
                )
                if not no_flow and self.reservoir.tank.volume_l > 0.0:
                    lps = farm.config.flow_lps
            requests[node_id] = lps
            requested += lps

        # 4. Reservoir mass balance
        result = self.reservoir.step(
            dt_s=dt, elapsed_s=elapsed, weather=weather, pumped_lps=requested
        )
        requested_l = requested * dt
        pumped_this_step = float(result.get("pumped_l", 0.0))
        scale = (
            1.0
            if requested_l <= 0.0
            else min(1.0, max(0.0, pumped_this_step / requested_l))
        )
        had_water = pumped_this_step > 0.0 or self.reservoir.tank.volume_l > 0.0

        # 5. Farms physics
        for node_id, farm in self.farms.items():
            farm.step(
                now=now,
                elapsed_s=elapsed,
                dt_s=dt,
                weather=weather,
                reservoir_volume_l=1.0 if had_water else 0.0,
                reservoir_capacity_l=self.reservoir.tank.capacity_l,
                flow_scale=scale if requests.get(node_id, 0.0) > 0 else 0.0,
            )

        # 6. Core heartbeat on virtual schedule
        if elapsed + 1e-9 >= self._next_heartbeat_at:
            self._publish(
                topics.HEARTBEAT_TOPIC,
                {"v": 1, "seq": self._heartbeat_seq},
                qos=topics.QOS_HEARTBEAT,
            )
            self._heartbeat_seq += 1
            while self._next_heartbeat_at <= elapsed:
                self._next_heartbeat_at += self.scenario.heartbeat_interval_s

        # 7. Telemetry on virtual schedule
        interval = self.scenario.farm_interval_s
        for node_id, farm in self.farms.items():
            if elapsed + 1e-9 >= self._farm_next_at[node_id]:
                while self._farm_next_at[node_id] <= elapsed + 1e-9:
                    self._farm_next_at[node_id] += interval
                if farm.connected and not farm._is_offline(elapsed):
                    payload, ok = farm.next_telemetry(elapsed_s=elapsed, weather=weather)
                    if ok:
                        self._publish(
                            topics.telemetry_topic(node_id),
                            payload,
                            qos=topics.QOS_TELEMETRY,
                        )
        if elapsed + 1e-9 >= self._reservoir_next_at:
            while self._reservoir_next_at <= elapsed + 1e-9:
                self._reservoir_next_at += self.scenario.reservoir_interval_s
            if not self._reservoir_offline:
                payload, ok = self.reservoir.next_telemetry(
                    elapsed_s=elapsed, weather=weather, weather_model=self.weather_model
                )
                if ok and payload is not None:
                    self._publish(
                        topics.telemetry_topic("reservoir"),
                        payload,
                        qos=topics.QOS_TELEMETRY,
                    )

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------
    def status_payload(self) -> dict[str, Any]:
        elapsed = round(self.clock.elapsed, 3)
        active_faults = self.fault_timeline.active_faults(elapsed)
        pumps = {
            node_id: {
                "pump_on": farm.pump_on,
                "active_cmd_id": farm.active_cmd_id,
                "remaining_s": (
                    None
                    if farm.pump_deadline is None
                    else round(max(0.0, farm.pump_deadline - self.clock.now), 3)
                ),
                "flow_lps": round(farm.effective_flow_lps, 6),
            }
            for node_id, farm in self.farms.items()
        }
        weather = self.last_weather
        forecast = self.weather_model.forecast_payload(
            elapsed_s=self.clock.elapsed,
            now_epoch=self.clock.now,
            start_epoch_s=self.start_epoch_s,
            scenario_id=self.scenario.id,
        )
        weather_payload = {
            **forecast,
            "air_temp_c": weather.air_temp_c,
            "humidity_pct": weather.humidity_pct,
            "rain_mm_per_hour": weather.rain_mm_per_hour,
            "heatwave": weather.heatwave,
            "forecast_probability_pct": weather.forecast_probability_pct,
        }
        return {
            "provenance": PROVENANCE,
            "simulation_only": True,
            "run_id": self.run_id,
            "scenario_id": self.scenario.id,
            "state": self._state,
            "seed": self.seed,
            "speed": self.clock.speed,
            "paused": self.clock.paused,
            "virtual_now": round(self.clock.now, 3),
            "virtual_start": self.start_epoch_s,
            "elapsed_s": elapsed,
            "duration_s": self.scenario.duration_s,
            "remaining_s": round(max(0.0, self.scenario.duration_s - elapsed), 3),
            "active_nodes": self._node_ids(),
            "active_faults": active_faults,
            "fault_timeline": [record.as_dict() for record in self.fault_timeline.records],
            "pumps": pumps,
            "reservoir": {
                "volume_l": round(self.reservoir.tank.volume_l, 3),
                "capacity_l": self.reservoir.tank.capacity_l,
                "level_pct": round(self.reservoir.tank.level_pct, 3),
                "geometry": self.scenario.reservoir.sensor.geometry,
            },
            "weather": weather_payload,
            "simulation_config_version": self.scenario.settings.simulation_config_version,
        }

    def report(self) -> dict[str, Any]:
        """Auditable run report with provenance and mass balance."""
        from sim.engine.clock import MIN_SPEED  # noqa: F401 - documents bounds

        try:
            from backend.app.config import APP_VERSION as software_version
        except Exception:  # noqa: BLE001
            software_version = "unknown"
        return {
            "run_id": self.run_id,
            "provenance": PROVENANCE,
            "scenario_id": self.scenario.id,
            "seed": self.seed,
            "virtual_start": self.start_epoch_s,
            "simulated_duration_s": round(self.clock.elapsed, 3),
            "acceleration": self.clock.speed,
            "active_nodes": self._node_ids(),
            "active_faults": self.fault_timeline.active_faults(self.clock.elapsed),
            "fault_timeline": [record.as_dict() for record in self.fault_timeline.records],
            "simulation_config_version": self.scenario.settings.simulation_config_version,
            "pack": "irrigation",
            "software_version": software_version,
            "reservoir_mass_balance": self.reservoir.tank.mass_balance(),
            "farm_truth": {
                node_id: {
                    "moisture_pct": round(farm.moisture_pct, 4),
                    "pump_on": farm.pump_on,
                    "irrigated_litres": round(farm.irrigated_litres, 4),
                }
                for node_id, farm in self.farms.items()
            },
            "published_messages": len(self.published),
            "fault_events": list(self._fault_events[-200:]),
        }

    def _emit(self, event: str, data: Mapping[str, Any]) -> None:
        callback = self.on_status
        if callback is not None:
            try:
                callback({"event": event, **dict(data)})
            except Exception:  # noqa: BLE001
                LOG.exception("Simulation event callback failed")
