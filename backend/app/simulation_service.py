"""Simulation control service for S-13.

Runs the deterministic virtual world only in explicit simulation deployment
mode (`SIMULATION_MODE=true`). In hardware mode every control operation is
refused and nothing is constructed. The service owns one runtime thread and
publishes meaningful `sim_*` events on the existing WebSocket manager.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any, Protocol

from backend.app.config import Settings
from sim.scenarios import ScenarioError, list_scenarios, load_scenario

LOG = logging.getLogger("samanvay.simulation")

SIM_EVENT_TYPES = frozenset(
    {
        "sim_state",
        "sim_started",
        "sim_paused",
        "sim_resumed",
        "sim_stopped",
        "sim_fault",
        "sim_reset",
    }
)


class EventSink(Protocol):
    def publish(self, event: str, data: Mapping[str, Any]) -> bool: ...


class SimulationError(RuntimeError):
    def __init__(self, message: str, code: str = "SIMULATION_ERROR") -> None:
        super().__init__(message)
        self.code = code


class SimulationService:
    def __init__(
        self,
        settings: Settings,
        *,
        events: EventSink | None = None,
        runtime_factory: Callable[..., Any] | None = None,
        transport_factory: Callable[[Any], Any] | None = None,
        state_publish_interval_s: float = 2.0,
        wall_tick_s: float = 0.1,
    ) -> None:
        self.settings = settings
        self.events = events
        self._runtime_factory = runtime_factory
        self._transport_factory = transport_factory
        self.state_publish_interval_s = state_publish_interval_s
        self.wall_tick_s = wall_tick_s
        self._lock = threading.RLock()
        self._runtime: Any | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._last_publish = 0.0
        self._last_report: dict[str, Any] | None = None
        self.last_error: str | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.settings.simulation_mode)

    @property
    def runtime(self) -> Any | None:
        return self._runtime

    # ------------------------------------------------------------------
    def _require_simulation(self) -> None:
        if not self.enabled:
            raise SimulationError(
                "Simulation control is available only in explicit simulation "
                "deployment mode (SIMULATION_MODE=true).",
                code="SIMULATION_ONLY",
            )

    def status(self) -> dict[str, Any]:
        if not self.enabled:
            return {
                "simulation_mode": False,
                "available": False,
                "state": "unavailable",
                "provenance": "SIMULATED",
                "simulation_only": True,
                "error": "This backend runs in hardware mode. Simulation is disabled.",
            }
        runtime = self._runtime
        if runtime is None:
            payload = {
                "provenance": "SIMULATED",
                "simulation_only": True,
                "run_id": None,
                "scenario_id": None,
                "state": "idle",
                "seed": None,
                "speed": 1.0,
                "paused": False,
                "virtual_now": None,
                "virtual_start": None,
                "elapsed_s": 0.0,
                "duration_s": None,
                "remaining_s": None,
                "active_nodes": [],
                "active_faults": [],
                "fault_timeline": [],
                "pumps": {},
                "reservoir": None,
                "weather": None,
                "simulation_config_version": None,
            }
        else:
            payload = runtime.status_payload()
        payload["simulation_mode"] = True
        payload["available"] = True
        payload["last_error"] = self.last_error
        return payload

    def scenarios(self) -> list[dict[str, Any]]:
        self._require_simulation()
        return list_scenarios()

    def report(self) -> dict[str, Any]:
        self._require_simulation()
        runtime = self._runtime
        if runtime is not None and getattr(runtime, "run_id", None) is not None:
            # Live report so progress (duration, mass balance, truth) is current.
            return runtime.report()
        if self._last_report is not None:
            return self._last_report
        raise SimulationError("No simulation run exists yet.", code="NO_RUN")

    # ------------------------------------------------------------------
    def _make_transport(self, scenario: Any) -> Any:
        if self._transport_factory is not None:
            return self._transport_factory(scenario)
        from sim.mqtt.live_transport import SimBrokerTransport
        from sim.mqtt.sim_broker import SimBrokerConfig, SimBrokerError

        config = SimBrokerConfig(
            host=self.settings.sim_mqtt_host,
            port=self.settings.sim_mqtt_port,
            username=self.settings.sim_user,
            password=self.settings.sim_password,
        )
        if not config.password:
            raise SimBrokerError(
                "MQTT_SIM_PASSWORD is not set, so the simulation broker transport "
                "cannot start. Set the dedicated simulator account password."
            )
        instance_id = ""
        return SimBrokerTransport(config, list(scenario.active_farms), instance_id=instance_id)

    def start(
        self,
        scenario_id: str,
        *,
        seed: int | None = None,
        speed: float | None = None,
    ) -> dict[str, Any]:
        self._require_simulation()
        with self._lock:
            if self._runtime is not None and getattr(self._runtime, "state", None) is not None:
                state = self._runtime.status_payload().get("state")
                if state in ("running", "paused"):
                    raise SimulationError(
                        "A simulation is already running or paused.", code="INVALID_STATE"
                    )
                if state == "stopped":
                    raise SimulationError(
                        "The last simulation is stopped. Reset it before a new start.",
                        code="INVALID_STATE",
                    )
            try:
                scenario = load_scenario(scenario_id)
            except ScenarioError as exc:
                raise SimulationError(str(exc), code="INVALID_SCENARIO") from None
            if seed is not None:
                if isinstance(seed, bool) or not isinstance(seed, int):
                    raise SimulationError("Seed must be an integer.", code="INVALID_SEED")
                try:
                    int(seed)
                except (TypeError, ValueError):
                    raise SimulationError("Seed must be an integer.", code="INVALID_SEED") from None
            if speed is not None:
                try:
                    speed_value = float(speed)
                except (TypeError, ValueError):
                    raise SimulationError("Speed must be a number.", code="INVALID_SPEED") from None
                if not 1.0 <= speed_value <= float(self.settings.sim_max_speed):
                    raise SimulationError(
                        f"Speed must be between 1x and {self.settings.sim_max_speed:g}x.",
                        code="INVALID_SPEED",
                    )
            else:
                speed_value = None

            try:
                transport = self._make_transport(scenario)
            except Exception as exc:  # noqa: BLE001 - no fallback to production broker
                self.last_error = str(exc)
                raise SimulationError(
                    f"Simulation broker transport failed: {exc}", code="SIM_BROKER_ERROR"
                ) from None

            factory = self._runtime_factory
            if factory is None:
                from sim.runtime import SimulationRuntime

                factory = SimulationRuntime
            try:
                runtime = factory(
                    scenario,
                    seed=seed,
                    speed=speed_value,
                    transport=transport,
                    on_status=self._on_runtime_event,
                )
            except Exception as exc:  # noqa: BLE001
                self.last_error = str(exc)
                raise SimulationError(
                    f"Simulation runtime failed: {exc}", code="RUNTIME_ERROR"
                ) from None

            self._runtime = runtime
            self.last_error = None
            try:
                runtime.start()
            except Exception as exc:  # noqa: BLE001
                raise SimulationError(str(exc), code="INVALID_STATE") from None
            self._stop.clear()
            self._last_publish = time.monotonic()
            self._write_report(runtime)
            self._ensure_thread()
            return self.status()

    def pause(self) -> dict[str, Any]:
        self._require_simulation()
        with self._lock:
            runtime = self._require_runtime()
            try:
                runtime.pause()
            except Exception as exc:  # noqa: BLE001
                raise SimulationError(str(exc), code="INVALID_STATE") from None
            return self.status()

    def resume(self) -> dict[str, Any]:
        self._require_simulation()
        with self._lock:
            runtime = self._require_runtime()
            try:
                runtime.resume()
            except Exception as exc:  # noqa: BLE001
                raise SimulationError(str(exc), code="INVALID_STATE") from None
            return self.status()

    def stop(self) -> dict[str, Any]:
        self._require_simulation()
        with self._lock:
            runtime = self._require_runtime()
            try:
                runtime.stop()
            except Exception as exc:  # noqa: BLE001
                raise SimulationError(str(exc), code="INVALID_STATE") from None
            self._write_report(runtime)
            return self.status()

    def reset(self) -> dict[str, Any]:
        self._require_simulation()
        with self._lock:
            runtime = self._require_runtime()
            try:
                runtime.reset()
            except Exception as exc:  # noqa: BLE001
                raise SimulationError(str(exc), code="INVALID_STATE") from None
            self._last_report = None
            return self.status()

    def set_speed(self, speed: float) -> dict[str, Any]:
        self._require_simulation()
        with self._lock:
            runtime = self._require_runtime()
            try:
                value = float(speed)
            except (TypeError, ValueError):
                raise SimulationError("Speed must be a number.", code="INVALID_SPEED") from None
            if not 1.0 <= value <= float(self.settings.sim_max_speed):
                raise SimulationError(
                    f"Speed must be between 1x and {self.settings.sim_max_speed:g}x.",
                    code="INVALID_SPEED",
                )
            try:
                runtime.set_speed(value)
            except Exception as exc:  # noqa: BLE001
                raise SimulationError(str(exc), code="INVALID_SPEED") from None
            payload = self.status()
            self._publish_event("sim_state", payload)
            return payload

    def _require_runtime(self) -> Any:
        if self._runtime is None:
            raise SimulationError("No simulation runtime exists. Start one first.", code="NO_RUN")
        return self._runtime

    # ------------------------------------------------------------------
    def _on_runtime_event(self, event: Mapping[str, Any]) -> None:
        name = str(event.get("event", ""))
        if name not in SIM_EVENT_TYPES:
            return
        data = {key: value for key, value in event.items() if key != "event"}
        if name == "sim_fault":
            self._publish_event("sim_fault", data)
        else:
            self._publish_event(name, data)
        runtime = self._runtime
        if runtime is not None:
            self._publish_event("sim_state", runtime.status_payload())

    def _publish_event(self, event: str, data: Mapping[str, Any]) -> None:
        if self.events is None:
            return
        try:
            self.events.publish(event, dict(data))
        except Exception:  # noqa: BLE001
            LOG.exception("Simulation event publish failed: %s", event)

    def _write_report(self, runtime: Any) -> None:
        try:
            self._last_report = runtime.report()
        except Exception:  # noqa: BLE001
            LOG.exception("Simulation report failed")

    def _ensure_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._loop, name="samanvay-simulation-loop", daemon=True
        )
        self._thread.start()

    def _loop(self) -> None:
        last = time.monotonic()
        while not self._stop.is_set():
            time.sleep(self.wall_tick_s)
            now = time.monotonic()
            wall_dt = now - last
            last = now
            with self._lock:
                runtime = self._runtime
                if runtime is None:
                    continue
                state = runtime.status_payload().get("state")
                if state == "running":
                    try:
                        runtime.advance_wall(wall_dt)
                    except Exception:  # noqa: BLE001
                        LOG.exception("Simulation tick failed")
                    if now - self._last_publish >= self.state_publish_interval_s:
                        self._last_publish = now
                        self._publish_event("sim_state", runtime.status_payload())
                if runtime.status_payload().get("state") == "stopped":
                    self._write_report(runtime)

    def advance_virtual(self, seconds: float) -> dict[str, Any]:
        """Deterministic stepping helper for tests and bounded runs."""
        self._require_simulation()
        with self._lock:
            runtime = self._require_runtime()
            runtime.advance_virtual(seconds)
            self._write_report(runtime)
            return self.status()

    def shutdown(self) -> None:
        self._stop.set()
        thread = self._thread
        self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        with self._lock:
            runtime = self._runtime
            if runtime is not None:
                payload = runtime.status_payload()
                if payload.get("state") in ("running", "paused"):
                    try:
                        runtime.stop()
                    except Exception:  # noqa: BLE001
                        pass
                self._write_report(runtime)
