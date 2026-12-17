"""Virtual reservoir node (S-13). No actuator, never receives commands."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from backend.app.schemas import ReservoirTelemetry
from sim.engine.faults import FaultSpec
from sim.engine.sensor import ReservoirSensor, ReservoirSensorConfig
from sim.engine.tank import RefillEvent, ReservoirTank
from sim.engine.weather import WeatherModel


@dataclass(frozen=True)
class ReservoirConfig:
    capacity_l: float = 500.0
    initial_volume_l: float = 300.0
    constant_refill_lps: float = 0.0
    refill_events: tuple[RefillEvent, ...] = ()
    rain_litres_per_mm: float = 0.0
    sensor: ReservoirSensorConfig = field(default_factory=ReservoirSensorConfig)
    ip_address: str = "127.0.0.1"


class ReservoirSimulator:
    node_type = "reservoir"
    supports_commands = False
    interval_s = 5
    heartbeat_timeout_s = 60

    def __init__(
        self,
        config: ReservoirConfig,
        *,
        seed: int,
        faults: list[FaultSpec] | tuple[FaultSpec, ...] = (),
        start_epoch_s: float = 0.0,
    ) -> None:
        self.config = config
        self.node_id = "reservoir"
        self.seed = seed
        self.faults = tuple(faults)
        self.start_epoch_s = start_epoch_s
        self.tank = ReservoirTank(
            capacity_l=config.capacity_l,
            volume_l=config.initial_volume_l,
            constant_refill_lps=config.constant_refill_lps,
            refill_events=config.refill_events,
            rain_litres_per_mm=config.rain_litres_per_mm,
        )
        self.sensor = ReservoirSensor(config=config.sensor, seed=seed)
        self.seq = 0
        self.uptime_s = 0.0
        self.next_telemetry_at = 0.0
        self.telemetry_count = 0
        self.last_heartbeat_at = 0.0
        self._empty_injected = False

    def _fault(self, elapsed_s: float, fault_type: str) -> FaultSpec | None:
        for spec in self.faults:
            if spec.type == fault_type and spec.active(elapsed_s):
                return spec
        return None

    def step(
        self,
        *,
        dt_s: float,
        elapsed_s: float,
        weather,
        pumped_lps: float = 0.0,
    ) -> dict[str, float]:
        empty = self._fault(elapsed_s, "EMPTY_TANK")
        if empty is not None:
            if not self._empty_injected:
                self.tank.drain()
                self._empty_injected = True
            # During the fault the tank stays empty; inflow is spilled/ignored.
            self.tank.volume_l = 0.0
            self.uptime_s += dt_s
            return {
                "pumped_l": 0.0,
                "volume_l": 0.0,
                "level_pct": 0.0,
                "shortfall_l": pumped_lps * dt_s,
            }
        self._empty_injected = False
        result = self.tank.step(
            dt_seconds=dt_s,
            elapsed_s=elapsed_s,
            pumped_lps=pumped_lps,
            rain_mm_per_hour=float(getattr(weather, "rain_mm_per_hour", 0.0)),
        )
        self.uptime_s += dt_s
        return result

    def build_telemetry(
        self, *, elapsed_s: float, weather, weather_model: WeatherModel
    ) -> dict[str, Any]:
        errors: list[str] = []
        empty = self._fault(elapsed_s, "EMPTY_TANK")
        volume = 0.0 if empty is not None else self.tank.volume_l
        distance = self.sensor.read_distance(
            volume,
            self.tank.capacity_l,
            elapsed_s=elapsed_s,
            sample_index=self.telemetry_count,
        )
        rain_mm_h = float(getattr(weather, "rain_mm_per_hour", 0.0))
        rain_raw = int(max(0, min(4095, round(3300 + rain_mm_h * 350))))
        lux = weather_model.light_lux(elapsed_s, start_epoch_s=self.start_epoch_s)
        payload = {
            "v": 1,
            "node_id": "reservoir",
            "seq": self.seq,
            "uptime_s": int(self.uptime_s),
            "dist_cm": distance,
            "lux": lux,
            "rain_raw": rain_raw,
            "rssi": -62 - (self.seq % 5),
            "fw": "1.0.0",
            "err": errors,
        }
        return payload

    def next_telemetry(
        self, *, elapsed_s: float, weather, weather_model: WeatherModel
    ) -> tuple[dict[str, Any] | None, bool]:
        payload = self.build_telemetry(
            elapsed_s=elapsed_s, weather=weather, weather_model=weather_model
        )
        try:
            ReservoirTelemetry.model_validate(payload)
        except ValidationError:
            return None, False
        self.seq += 1
        self.telemetry_count += 1
        return payload, True
