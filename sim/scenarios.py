"""Scenario loading and validation for S-13.

Scenario packs live in `sim/scenarios/*.yaml`. Every physical assumption is
stored there explicitly and labelled SIMULATED. Unknown fields are rejected so
a typo cannot silently fall back to a Python default.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from sim.engine.farm import FarmConfig
from sim.engine.faults import FAULT_TYPES, FaultSpec
from sim.engine.reservoir import ReservoirConfig
from sim.engine.sensor import ReservoirSensorConfig, SoilSensorConfig
from sim.engine.soil import SoilModel
from sim.engine.tank import RefillEvent
from sim.engine.weather import ForecastState, Heatwave, RainEvent, RainForecast, WeatherConfig

SCENARIO_DIR = Path(__file__).resolve().parent / "scenarios"
SIMULATION_CONFIG_VERSION = "1.0.0"
SUPPORTED_FARM_IDS = ("farm_a", "farm_b", "farm_c", "farm_d")


class ScenarioError(ValueError):
    """The scenario file is missing or invalid."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SoilSettings(_Strict):
    k_per_hour: float = Field(gt=0.0, le=1.0)
    m_min: float = Field(ge=0.0, lt=100.0)
    pct_per_litre: float = Field(gt=0.0)
    rain_gain_pct_per_hour_per_mm: float = Field(ge=0.0)
    min_temp_factor: float = Field(default=0.1, gt=0.0)


class SensorSettings(_Strict):
    dry_reference_raw: int = Field(ge=0, le=4095)
    wet_reference_raw: int = Field(ge=0, le=4095)
    noise_sigma_pct: float = Field(ge=0.0)
    drift_pct_per_hour: float = Field(default=0.0, ge=0.0)
    drift_random_walk_pct_per_sqrt_hour: float = Field(default=0.0, ge=0.0)


class ActuatorSettings(_Strict):
    flow_lps: float = Field(gt=0.0)
    max_run_s: int = Field(ge=1, le=60)


class FarmSettings(_Strict):
    initial_moisture_pct: float = Field(ge=0.0, le=100.0)
    initial_soil_temp_c: float | None = Field(default=None, ge=-10.0, le=60.0)
    soil: SoilSettings
    sensor: SensorSettings
    actuator: ActuatorSettings


class ReservoirSensorSettings(_Strict):
    empty_distance_cm: float = Field(ge=20.0, le=400.0)
    full_distance_cm: float = Field(ge=20.0, le=400.0)
    noise_sigma_cm: float = Field(ge=0.0)


class RefillEventSettings(_Strict):
    start_s: float = Field(ge=0.0)
    duration_s: float = Field(gt=0.0)
    rate_lps: float = Field(ge=0.0)
    source: str = "scheduled_refill"


class ReservoirSettings(_Strict):
    capacity_l: float = Field(gt=0.0)
    initial_volume_l: float = Field(ge=0.0)
    constant_refill_lps: float = Field(default=0.0, ge=0.0)
    refill_events: list[RefillEventSettings] = Field(default_factory=list)
    rain_litres_per_mm: float = Field(default=0.0, ge=0.0)
    sensor: ReservoirSensorSettings


class HeatwaveSettings(_Strict):
    start_s: float = Field(ge=0.0)
    duration_s: float = Field(gt=0.0)
    temp_delta_c: float = 8.0
    humidity_delta_pct: float = -10.0


class RainEventSettings(_Strict):
    start_s: float = Field(ge=0.0)
    duration_s: float = Field(gt=0.0)
    intensity_mm_per_hour: float = Field(ge=0.0)


class RainForecastSettings(_Strict):
    start_s: float = Field(ge=0.0)
    duration_s: float = Field(gt=0.0)
    probability_pct: float = Field(ge=0.0, le=100.0)
    expected_mm_per_hour: float = Field(default=0.0, ge=0.0)


class ForecastStateSettings(_Strict):
    start_s: float = Field(ge=0.0)
    duration_s: float = Field(gt=0.0)
    status: Literal["STALE", "UNAVAILABLE"]


class WeatherSettings(_Strict):
    min_temp_c: float
    max_temp_c: float
    min_hour: float = Field(ge=0.0, lt=24.0)
    humidity_min_pct: float = Field(ge=0.0, le=100.0)
    humidity_max_pct: float = Field(ge=0.0, le=100.0)
    daily_variation_c: float = Field(default=0.0, ge=0.0)
    heatwaves: list[HeatwaveSettings] = Field(default_factory=list)
    rain_events: list[RainEventSettings] = Field(default_factory=list)
    forecasts: list[RainForecastSettings] = Field(default_factory=list)
    forecast_states: list[ForecastStateSettings] = Field(default_factory=list)
    forecast_hours: int = Field(default=48, ge=6, le=240)


class FaultSettings(_Strict):
    id: str
    type: str
    node_id: str
    start_s: float = Field(ge=0.0)
    duration_s: float = Field(default=0.0, ge=0.0)
    sensor: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class ScenarioSettings(_Strict):
    id: str
    name: str
    description: str
    provenance: Literal["SIMULATED"]
    simulation_config_version: str = SIMULATION_CONFIG_VERSION
    duration_s: float = Field(gt=0.0)
    seed: int
    default_speed: float = Field(ge=1.0, le=60.0)
    start_epoch_s: float = 1_767_225_600.0
    active_farms: list[str]
    farm_interval_s: int = Field(default=10, ge=1)
    reservoir_interval_s: int = Field(default=5, ge=1)
    heartbeat_interval_s: int = Field(default=5, ge=1)
    heartbeat_timeout_s: int = Field(default=60, ge=1)
    reservoir: ReservoirSettings
    weather: WeatherSettings
    farms: dict[str, FarmSettings]
    faults: list[FaultSettings] = Field(default_factory=list)

    @field_validator("active_farms")
    @classmethod
    def _check_farms(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("active_farms must contain at least one farm.")
        unknown = [item for item in value if item not in SUPPORTED_FARM_IDS]
        if unknown:
            raise ValueError(f"Unsupported farm IDs: {unknown}.")
        if len(set(value)) != len(value):
            raise ValueError("active_farms contains duplicates.")
        return value

    @field_validator("faults")
    @classmethod
    def _check_faults(cls, value: list[FaultSettings]) -> list[FaultSettings]:
        for fault in value:
            if fault.type not in FAULT_TYPES:
                raise ValueError(f"Unknown fault type: {fault.type}.")
        return value


class Scenario:
    """Validated scenario with ready-to-use engine models."""

    def __init__(self, settings: ScenarioSettings) -> None:
        self.settings = settings
        self.id = settings.id
        self.name = settings.name
        self.description = settings.description
        self.provenance = settings.provenance
        self.duration_s = settings.duration_s
        self.seed = settings.seed
        self.default_speed = settings.default_speed
        self.start_epoch_s = settings.start_epoch_s
        self.active_farms = tuple(settings.active_farms)
        self.farm_interval_s = settings.farm_interval_s
        self.reservoir_interval_s = settings.reservoir_interval_s
        self.heartbeat_interval_s = settings.heartbeat_interval_s
        self.heartbeat_timeout_s = settings.heartbeat_timeout_s

        missing = [farm for farm in self.active_farms if farm not in settings.farms]
        if missing:
            raise ScenarioError(f"Scenario has no farm configuration for: {missing}.")
        unknown = [farm for farm in self.active_farms if farm not in SUPPORTED_FARM_IDS]
        if unknown:
            raise ScenarioError(f"Unsupported farm IDs: {unknown}.")

        self.weather = WeatherConfig(
            min_temp_c=settings.weather.min_temp_c,
            max_temp_c=settings.weather.max_temp_c,
            min_hour=settings.weather.min_hour,
            humidity_min_pct=settings.weather.humidity_min_pct,
            humidity_max_pct=settings.weather.humidity_max_pct,
            daily_variation_c=settings.weather.daily_variation_c,
            heatwaves=tuple(
                Heatwave(
                    start_s=item.start_s,
                    duration_s=item.duration_s,
                    temp_delta_c=item.temp_delta_c,
                    humidity_delta_pct=item.humidity_delta_pct,
                )
                for item in settings.weather.heatwaves
            ),
            rain_events=tuple(
                RainEvent(
                    start_s=item.start_s,
                    duration_s=item.duration_s,
                    intensity_mm_per_hour=item.intensity_mm_per_hour,
                )
                for item in settings.weather.rain_events
            ),
            forecasts=tuple(
                RainForecast(
                    start_s=item.start_s,
                    duration_s=item.duration_s,
                    probability_pct=item.probability_pct,
                    expected_mm_per_hour=item.expected_mm_per_hour,
                )
                for item in settings.weather.forecasts
            ),
            forecast_states=tuple(
                ForecastState(
                    start_s=item.start_s,
                    duration_s=item.duration_s,
                    status=item.status,
                )
                for item in settings.weather.forecast_states
            ),
            forecast_hours=settings.weather.forecast_hours,
            provenance="simulated",
        )
        reservoir = settings.reservoir
        self.reservoir = ReservoirConfig(
            capacity_l=reservoir.capacity_l,
            initial_volume_l=reservoir.initial_volume_l,
            constant_refill_lps=reservoir.constant_refill_lps,
            refill_events=tuple(
                RefillEvent(
                    start_s=item.start_s,
                    duration_s=item.duration_s,
                    rate_lps=item.rate_lps,
                    source=item.source,
                )
                for item in reservoir.refill_events
            ),
            rain_litres_per_mm=reservoir.rain_litres_per_mm,
            sensor=ReservoirSensorConfig(
                empty_distance_cm=reservoir.sensor.empty_distance_cm,
                full_distance_cm=reservoir.sensor.full_distance_cm,
                noise_sigma_cm=reservoir.sensor.noise_sigma_cm,
            ),
        )
        self.farms: dict[str, FarmConfig] = {}
        for node_id in self.active_farms:
            farm = settings.farms[node_id]
            self.farms[node_id] = FarmConfig(
                node_id=node_id,
                initial_moisture_pct=farm.initial_moisture_pct,
                initial_soil_temp_c=farm.initial_soil_temp_c,
                soil=SoilModel(
                    k_per_hour=farm.soil.k_per_hour,
                    m_min=farm.soil.m_min,
                    flow_lps=farm.actuator.flow_lps,
                    pct_per_litre=farm.soil.pct_per_litre,
                    rain_gain_pct_per_hour_per_mm=farm.soil.rain_gain_pct_per_hour_per_mm,
                    min_temp_factor=farm.soil.min_temp_factor,
                ),
                sensor=SoilSensorConfig(
                    dry_reference_raw=farm.sensor.dry_reference_raw,
                    wet_reference_raw=farm.sensor.wet_reference_raw,
                    noise_sigma_pct=farm.sensor.noise_sigma_pct,
                    drift_pct_per_hour=farm.sensor.drift_pct_per_hour,
                    drift_random_walk_pct_per_sqrt_hour=(
                        farm.sensor.drift_random_walk_pct_per_sqrt_hour
                    ),
                ),
                flow_lps=farm.actuator.flow_lps,
                pct_per_litre=farm.soil.pct_per_litre,
            )
        self.faults = [
            FaultSpec(
                id=item.id,
                type=item.type,
                node_id=item.node_id,
                start_s=item.start_s,
                duration_s=item.duration_s,
                sensor=item.sensor,
                params=dict(item.params),
            )
            for item in settings.faults
        ]
        # Keep only active-farm faults, except reservoir faults.
        valid_nodes = {*self.active_farms, "reservoir"}
        invalid = [fault.node_id for fault in self.faults if fault.node_id not in valid_nodes]
        if invalid:
            raise ScenarioError(f"Fault targets inactive node(s): {sorted(set(invalid))}.")

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "provenance": self.provenance,
            "duration_s": self.duration_s,
            "seed": self.seed,
            "default_speed": self.default_speed,
            "active_farms": list(self.active_farms),
            "active_nodes": [*self.active_farms, "reservoir"],
            "faults": [spec.as_dict() for spec in self.faults],
            "start_epoch_s": self.start_epoch_s,
            "simulation_config_version": self.settings.simulation_config_version,
        }


def scenario_ids() -> list[str]:
    if not SCENARIO_DIR.is_dir():
        return []
    return sorted(path.stem for path in SCENARIO_DIR.glob("*.yaml"))


def load_scenario(scenario_id: str) -> Scenario:
    clean = (scenario_id or "").strip()
    if not clean or "/" in clean or "\\" in clean or clean.startswith("."):
        raise ScenarioError(f"Invalid scenario ID: {scenario_id!r}.")
    path = SCENARIO_DIR / f"{clean}.yaml"
    if not path.is_file():
        raise ScenarioError(f"Unknown scenario: {clean}.")
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ScenarioError(f"Scenario {clean} could not be read: {exc}") from exc
    if not isinstance(data, dict):
        raise ScenarioError(f"Scenario {clean} is not a mapping.")
    try:
        settings = ScenarioSettings.model_validate(data)
    except Exception as exc:  # noqa: BLE001
        raise ScenarioError(f"Scenario {clean} is invalid: {exc}") from exc
    if settings.id != clean:
        raise ScenarioError(
            f"Scenario file {clean}.yaml declares id {settings.id!r}."
        )
    return Scenario(settings)


def list_scenarios() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for scenario_id in scenario_ids():
        try:
            items.append(load_scenario(scenario_id).summary())
        except ScenarioError:
            continue
    return items
