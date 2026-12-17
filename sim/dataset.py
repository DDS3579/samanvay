"""S-16 synthetic dataset generation from the existing S-13 simulator.

The generator drives the real S-13 runtime with its virtual clock, weather,
soil, sensor, reservoir and fault models. It writes only CSV and JSON files
under the requested output directory. It never opens MQTT, never touches the
backend telemetry database and never changes the default exhibition scenarios.

Run:

    python -m sim.dataset generate --days 60 --farms all
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.app.calibration import CalibrationValues, assess_measurement
from sim.engine.clock import validate_speed
from sim.mqtt import topics
from sim.runtime import SimulationRuntime
from sim.scenarios import (
    Scenario,
    ScenarioError,
    load_scenario,
    scenario_ids,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = REPO_ROOT / "sim" / "data"
DATASET_SCHEMA_VERSION = "1.0.0"
SIMULATOR_NAME = "Samanvay S-13 simulator"
SIMULATOR_VERSION = "1.0.0"
PROVENANCE = "SYNTHETIC"
DEFAULT_DAYS = 60
DEFAULT_SEEDS: tuple[int, ...] = (101, 202)
DEFAULT_SCENARIOS: tuple[str, ...] = (
    "normal_week",
    "drought",
    "heatwave",
    "rain_forecast",
    "sensor_failure",
)
DEFAULT_SAMPLE_INTERVAL_S = 1800
DEFAULT_STEP_S = 1800.0
PUMP_STEP_S = 1.0
DEFAULT_SPEED = 60.0
DEFAULT_IRRIGATION_PATTERN = "mixed"
IRRIGATION_PATTERNS = ("mixed", "none", "daily", "alternating", "threshold")
MIXED_PATTERNS = {
    "normal_week": "daily",
    "drought": "none",
    "heatwave": "threshold",
    "rain_forecast": "alternating",
    "sensor_failure": "daily",
}
CONTROL_INTERVAL_S = 3600.0
COMMAND_DURATION_S = 60
THRESHOLD_MOISTURE_PCT = 35.0
THRESHOLD_MIN_INTERVAL_S = 4 * 3600.0

DATASET_COLUMNS: tuple[str, ...] = (
    "timestamp",
    "farm_id",
    "simulation_run_id",
    "seed",
    "scenario",
    "simulated_elapsed_time_s",
    "soil_moisture_pct",
    "raw_sensor_value",
    "quality_state",
    "air_temperature_c",
    "humidity_pct",
    "soil_temperature_c",
    "rainfall_mm_per_hour",
    "irrigation_state",
    "irrigation_volume_l",
    "provenance",
    "soil_moisture_truth_pct",
    "reservoir_level_pct",
    "reservoir_volume_l",
    "simulated_faults",
)

UNITS: dict[str, str] = {
    "timestamp": "ISO-8601 UTC simulated timestamp",
    "farm_id": "node identifier",
    "simulation_run_id": "deterministic run identifier",
    "seed": "integer random seed",
    "scenario": "scenario identifier",
    "simulated_elapsed_time_s": "seconds of simulated elapsed time",
    "soil_moisture_pct": "percent, calibrated sensor estimate",
    "raw_sensor_value": "ADC count, 0..4095",
    "quality_state": "S-08 quality classification",
    "air_temperature_c": "degrees Celsius, simulated telemetry",
    "humidity_pct": "percent, simulated telemetry",
    "soil_temperature_c": "degrees Celsius, simulated telemetry",
    "rainfall_mm_per_hour": "millimetres per hour, simulated weather",
    "irrigation_state": "on or off, simulated pump state",
    "irrigation_volume_l": "litres in the sample interval, simulated",
    "provenance": "SYNTHETIC",
    "soil_moisture_truth_pct": "percent, simulator ground truth",
    "reservoir_level_pct": "percent of simulated tank capacity",
    "reservoir_volume_l": "litres, simulated tank volume",
    "simulated_faults": "semicolon-separated active fault types",
}


class DatasetError(ValueError):
    """Invalid dataset generation request or output."""


@dataclass(frozen=True)
class GenerationResult:
    rows: list[dict[str, Any]]
    metadata: dict[str, Any]
    csv_path: Path
    metadata_path: Path


def _parse_csv_list(value: str) -> list[str]:
    return [item.strip() for item in str(value).split(",") if item.strip()]


def parse_seeds(value: str | Sequence[int]) -> list[int]:
    if isinstance(value, str):
        raw = _parse_csv_list(value)
        if not raw:
            raise DatasetError("At least one seed is required.")
        try:
            seeds = [int(item) for item in raw]
        except ValueError as exc:
            raise DatasetError(f"Seeds must be integers, got {value!r}.") from exc
    else:
        seeds = [int(item) for item in value]
    if not seeds:
        raise DatasetError("At least one seed is required.")
    if len(set(seeds)) != len(seeds):
        raise DatasetError("Seeds must be unique.")
    return seeds


def resolve_scenarios(value: str | Sequence[str]) -> list[str]:
    available = scenario_ids()
    if isinstance(value, str):
        items = available if value.strip().lower() == "all" else _parse_csv_list(value)
    else:
        items = list(value)
    if not items:
        raise DatasetError("At least one scenario is required.")
    unknown = [item for item in items if item not in available]
    if unknown:
        raise DatasetError(
            f"Unknown scenario(s): {', '.join(unknown)}. Available: {', '.join(available)}."
        )
    return items


def resolve_farms(scenario: Scenario, value: str | Sequence[str]) -> list[str]:
    configured = list(scenario.active_farms)
    if isinstance(value, str):
        items = configured if value.strip().lower() == "all" else _parse_csv_list(value)
    else:
        items = list(value)
    if not items:
        raise DatasetError("At least one farm is required.")
    unknown = [item for item in items if item not in configured]
    if unknown:
        raise DatasetError(
            f"Farm(s) {', '.join(unknown)} are not configured in scenario "
            f"{scenario.id!r}. Configured farms: {', '.join(configured)}. "
            "Reserved farms are not activated by default."
        )
    return items


def build_generation_scenario(
    scenario_id: str,
    *,
    days: int,
    farms: Sequence[str],
    sample_interval_s: int,
    step_s: float,
    speed: float,
) -> Scenario:
    base = load_scenario(scenario_id)
    settings = base.settings.model_copy(deep=True)
    duration_s = float(days) * 86400.0
    settings.duration_s = duration_s
    settings.active_farms = list(farms)
    settings.farm_interval_s = int(sample_interval_s)
    settings.reservoir_interval_s = int(sample_interval_s)
    settings.heartbeat_timeout_s = max(
        int(settings.heartbeat_timeout_s), int(math.ceil(step_s * 2.0))
    )
    settings.default_speed = float(speed)
    valid_nodes = {*farms, "reservoir"}
    settings.faults = [
        fault for fault in settings.faults if fault.node_id in valid_nodes
    ]
    return Scenario(settings)


def _calibration_for(scenario: Scenario, node_id: str) -> CalibrationValues:
    sensor = scenario.farms[node_id].sensor
    return CalibrationValues(
        calibration_id=f"synthetic-{scenario.id}-{node_id}",
        version=1,
        sensor="soil_moisture",
        method="two_point_linear_adc",
        parameters={
            "dry_reference_raw": sensor.dry_reference_raw,
            "wet_reference_raw": sensor.wet_reference_raw,
        },
    )


class _CollectingTransport:
    """In-memory transport that captures telemetry and keeps loopback delivery."""

    def __init__(self, collector: DatasetCollector) -> None:
        self.collector = collector
        self.handler: Callable[[str, str], None] | None = None

    def set_message_handler(self, handler: Callable[[str, str], None]) -> None:
        self.handler = handler

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
        self.collector.on_publish(topic, payload)
        if self.handler is None:
            return
        if topic == topics.HEARTBEAT_TOPIC or topic.endswith("/cmd"):
            self.handler(topic, payload)

    def connect(self) -> None:
        return None

    def disconnect(self) -> None:
        return None


class DatasetCollector:
    """Turns S-13 telemetry into explicit synthetic dataset rows."""

    def __init__(
        self,
        *,
        scenario: Scenario,
        run_id: str,
        seed: int,
        farms: Sequence[str],
        start_epoch_s: float,
    ) -> None:
        self.scenario = scenario
        self.run_id = run_id
        self.seed = seed
        self.farms = tuple(farms)
        self.start_epoch_s = float(start_epoch_s)
        self.runtime: SimulationRuntime | None = None
        self.rows: list[dict[str, Any]] = []
        self._last_irrigated = {node_id: 0.0 for node_id in self.farms}
        self._calibrations = {
            node_id: _calibration_for(scenario, node_id) for node_id in self.farms
        }

    def on_publish(self, topic: str, payload: str) -> None:
        if not topic.endswith("/telemetry"):
            return
        parts = topic.split("/")
        if len(parts) < 2:
            return
        node_id = parts[-2]
        if node_id not in self.farms or self.runtime is None:
            return
        try:
            data = json.loads(payload)
        except (TypeError, ValueError):
            return
        if not isinstance(data, dict):
            return
        runtime = self.runtime
        elapsed = max(0.0, float(runtime._virtual_now) - self.start_epoch_s)
        farm = runtime.farms[node_id]
        weather = farm.last_weather or runtime.last_weather
        raw = data.get("soil_raw")
        errors = data.get("err") or []
        assessment = assess_measurement(
            node_type="farm",
            metric="soil_raw",
            raw=raw,
            raw_unit="adc",
            errors=errors,
            calibration=self._calibrations[node_id],
            age_seconds=0.0,
        )
        calibrated = (
            assessment.calibrated_value
            if assessment.quality == "valid" and assessment.calibrated
            else None
        )
        cumulative = float(farm.irrigated_litres)
        previous = self._last_irrigated.get(node_id, 0.0)
        volume = max(0.0, cumulative - previous)
        self._last_irrigated[node_id] = cumulative
        active_faults = sorted(
            {
                spec.type
                for spec in runtime.fault_timeline.active(elapsed)
                if spec.node_id == node_id
            }
        )
        timestamp = datetime.fromtimestamp(
            self.start_epoch_s + elapsed, UTC
        ).isoformat().replace("+00:00", "Z")
        self.rows.append(
            {
                "timestamp": timestamp,
                "farm_id": node_id,
                "simulation_run_id": self.run_id,
                "seed": self.seed,
                "scenario": self.scenario.id,
                "simulated_elapsed_time_s": elapsed,
                "soil_moisture_pct": calibrated,
                "raw_sensor_value": raw,
                "quality_state": assessment.quality,
                "air_temperature_c": data.get("air_temp_c"),
                "humidity_pct": data.get("humidity_pct"),
                "soil_temperature_c": data.get("soil_temp_c"),
                "rainfall_mm_per_hour": float(weather.rain_mm_per_hour),
                "irrigation_state": "on" if bool(data.get("pump_on")) else "off",
                "irrigation_volume_l": volume,
                "provenance": PROVENANCE,
                "soil_moisture_truth_pct": float(farm.moisture_pct),
                "reservoir_level_pct": float(runtime.reservoir.tank.level_pct),
                "reservoir_volume_l": float(runtime.reservoir.tank.volume_l),
                "simulated_faults": ";".join(active_faults),
            }
        )


def _pattern_for(scenario_id: str, pattern: str) -> str:
    if pattern != "mixed":
        return pattern
    return MIXED_PATTERNS.get(scenario_id, "daily")


def _irrigation_due(
    *,
    pattern: str,
    node_id: str,
    elapsed: float,
    seed: int,
    farm: Any,
    last_irrigation: float,
) -> bool:
    if pattern == "none":
        return False
    if pattern == "daily":
        offset = 6 * 3600.0 + (seed % 3) * 3600.0
        return elapsed + 1e-9 >= offset and (elapsed - offset) % 86400.0 < 1e-6
    if pattern == "alternating":
        if node_id == "farm_a":
            period = 12 * 3600.0
            offset = 4 * 3600.0 + (seed % 2) * 3600.0
        else:
            period = 24 * 3600.0
            offset = 10 * 3600.0 + (seed % 2) * 3600.0
        return elapsed + 1e-9 >= offset and (elapsed - offset) % period < 1e-6
    if pattern == "threshold":
        return (
            float(farm.moisture_pct) < THRESHOLD_MOISTURE_PCT
            and not farm.pump_on
            and elapsed - last_irrigation >= THRESHOLD_MIN_INTERVAL_S - 1e-9
        )
    raise DatasetError(f"Unknown irrigation pattern: {pattern!r}.")


def _deliver_irrigation(
    runtime: SimulationRuntime,
    *,
    pattern: str,
    scenario_id: str,
    seed: int,
    run_id: str,
    farms: Sequence[str],
    elapsed: float,
    last_irrigation: dict[str, float],
) -> bool:
    resolved = _pattern_for(scenario_id, pattern)
    delivered = False
    for node_id in farms:
        farm = runtime.farms[node_id]
        if not _irrigation_due(
            pattern=resolved,
            node_id=node_id,
            elapsed=elapsed,
            seed=seed,
            farm=farm,
            last_irrigation=last_irrigation.get(node_id, -1e12),
        ):
            continue
        cmd_id = f"{run_id}-{node_id}-{int(round(elapsed))}"
        payload = {
            "v": 1,
            "cmd_id": cmd_id,
            "node_id": node_id,
            "actuator": "pump",
            "command": "on",
            "duration_s": COMMAND_DURATION_S,
        }
        runtime.deliver(topics.command_topic(node_id), json.dumps(payload))
        last_irrigation[node_id] = elapsed
        delivered = True
    return delivered


def _format_value(key: str, value: Any) -> str:
    if value is None:
        return ""
    if key in ("seed", "raw_sensor_value"):
        return str(int(value))
    if key == "simulated_elapsed_time_s":
        return f"{float(value):.3f}"
    if key == "soil_moisture_pct":
        return f"{float(value):.2f}"
    if key == "soil_moisture_truth_pct":
        return f"{float(value):.4f}"
    if key in ("air_temperature_c", "humidity_pct", "soil_temperature_c"):
        return f"{float(value):.1f}"
    if key == "rainfall_mm_per_hour":
        return f"{float(value):.6f}"
    if key == "irrigation_volume_l":
        return f"{float(value):.6f}"
    if key in ("reservoir_level_pct", "reservoir_volume_l"):
        return f"{float(value):.4f}"
    return str(value)


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> str:
    ordered = sorted(
        rows,
        key=lambda row: (
            str(row["farm_id"]),
            float(row["simulated_elapsed_time_s"]),
        ),
    )
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=list(DATASET_COLUMNS),
            lineterminator="\n",
        )
        writer.writeheader()
        for row in ordered:
            writer.writerow(
                {key: _format_value(key, row.get(key)) for key in DATASET_COLUMNS}
            )
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _model_parameters(
    scenario: Scenario, farms: Sequence[str], pattern: str
) -> dict[str, Any]:
    farm_parameters: dict[str, Any] = {}
    for node_id in farms:
        config = scenario.farms[node_id]
        sensor = config.sensor
        farm_parameters[node_id] = {
            "initial_moisture_pct": config.initial_moisture_pct,
            "soil": {
                "k_per_hour": config.soil.k_per_hour,
                "m_min": config.soil.m_min,
                "pct_per_litre": config.soil.pct_per_litre,
                "rain_gain_pct_per_hour_per_mm": (
                    config.soil.rain_gain_pct_per_hour_per_mm
                ),
                "min_temp_factor": config.soil.min_temp_factor,
            },
            "sensor": {
                "dry_reference_raw": sensor.dry_reference_raw,
                "wet_reference_raw": sensor.wet_reference_raw,
                "noise_sigma_pct": sensor.noise_sigma_pct,
                "drift_pct_per_hour": sensor.drift_pct_per_hour,
                "drift_random_walk_pct_per_sqrt_hour": (
                    sensor.drift_random_walk_pct_per_sqrt_hour
                ),
            },
            "actuator": {
                "flow_lps": config.flow_lps,
                "max_run_s": scenario.settings.farms[node_id].actuator.max_run_s,
            },
        }
    weather = scenario.settings.weather.model_dump(mode="json")
    reservoir = scenario.settings.reservoir.model_dump(mode="json")
    return {
        "farms": farm_parameters,
        "weather": weather,
        "reservoir": reservoir,
        "irrigation_pattern": pattern,
        "irrigation_pattern_resolved": _pattern_for(scenario.id, pattern),
        "command_duration_s": COMMAND_DURATION_S,
        "threshold_moisture_pct": THRESHOLD_MOISTURE_PCT,
        "threshold_min_interval_s": THRESHOLD_MIN_INTERVAL_S,
    }


def _metadata(
    *,
    scenario: Scenario,
    run_id: str,
    seed: int,
    farms: Sequence[str],
    days: int,
    sample_interval_s: int,
    step_s: float,
    speed: float,
    pattern: str,
    rows: list[dict[str, Any]],
    csv_path: Path,
    dataset_sha256: str,
) -> dict[str, Any]:
    quality_counts = Counter(str(row["quality_state"]) for row in rows)
    per_farm = Counter(str(row["farm_id"]) for row in rows)
    valid = quality_counts.get("valid", 0)
    invalid = len(rows) - valid
    faulty = sum(1 for row in rows if str(row.get("simulated_faults", "")))
    training_eligible = sum(
        1
        for row in rows
        if row.get("quality_state") == "valid" and not str(row.get("simulated_faults", ""))
    )
    excluded_from_training = len(rows) - training_eligible
    invalid_by_quality = {
        key: value for key, value in sorted(quality_counts.items()) if key != "valid"
    }
    return {
        "schema_version": DATASET_SCHEMA_VERSION,
        "provenance": PROVENANCE,
        "dataset_file": csv_path.name,
        "dataset_sha256": dataset_sha256,
        "generation_timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "simulator_name": SIMULATOR_NAME,
        "simulator_version": SIMULATOR_VERSION,
        "simulation_config_version": scenario.settings.simulation_config_version,
        "farm_ids": list(farms),
        "seeds": [seed],
        "scenarios": [scenario.id],
        "simulation_run_id": run_id,
        "simulation_duration_days": days,
        "simulation_duration_s": float(scenario.duration_s),
        "sample_interval_s": int(sample_interval_s),
        "step_s": float(step_s),
        "speed": float(speed),
        "irrigation_pattern": pattern,
        "irrigation_pattern_resolved": _pattern_for(scenario.id, pattern),
        "active_model_parameters": _model_parameters(scenario, farms, pattern),
        "record_counts": {
            "total": len(rows),
            "per_farm": dict(sorted(per_farm.items())),
            "quality_state": dict(sorted(quality_counts.items())),
            "valid": valid,
            "faulty": faulty,
            "training_eligible": training_eligible,
            "invalid_or_missing": invalid,
            "excluded_from_training": excluded_from_training,
        },
        "units": dict(UNITS),
        "columns": list(DATASET_COLUMNS),
        "calibration_source": (
            "scenario sensor two-point references (synthetic calibration)"
        ),
        "excluded_or_invalid_observations": {
            "count": excluded_from_training,
            "quality_invalid_or_missing": invalid,
            "fault_marked": faulty,
            "by_quality_state": invalid_by_quality,
            "rule": (
                "Rows with quality_state != valid or with simulated_faults are "
                "excluded from model training and drying-curve validation. Missing "
                "and invalid values are never converted to zero."
            ),
        },
        "real_vs_simulated_validation": "not_claimed",
        "notes": [
            "All rows are synthetic and come from the S-13 simulator.",
            "soil_moisture_pct is the calibrated sensor estimate; "
            "soil_moisture_truth_pct is simulator ground truth.",
            "raw_sensor_value is the raw ADC count and is never merged with "
            "calibrated moisture.",
            "No production telemetry database or MQTT broker is used.",
        ],
    }


def run_generation(
    *,
    scenario_id: str,
    seed: int,
    days: int,
    farms: str | Sequence[str] = "all",
    sample_interval_s: int = DEFAULT_SAMPLE_INTERVAL_S,
    step_s: float = DEFAULT_STEP_S,
    speed: float = DEFAULT_SPEED,
    irrigation_pattern: str = DEFAULT_IRRIGATION_PATTERN,
) -> tuple[list[dict[str, Any]], dict[str, Any], Scenario, list[str], str]:
    if days < 1:
        raise DatasetError("days must be 1 or more.")
    if sample_interval_s < 1:
        raise DatasetError("sample_interval_s must be 1 or more.")
    if step_s <= 0:
        raise DatasetError("step_s must be positive.")
    validate_speed(speed)
    if irrigation_pattern not in IRRIGATION_PATTERNS:
        raise DatasetError(
            f"Unknown irrigation pattern {irrigation_pattern!r}. "
            f"Choose from: {', '.join(IRRIGATION_PATTERNS)}."
        )
    base = load_scenario(scenario_id)
    selected_farms = resolve_farms(base, farms)
    scenario = build_generation_scenario(
        scenario_id,
        days=days,
        farms=selected_farms,
        sample_interval_s=sample_interval_s,
        step_s=step_s,
        speed=speed,
    )
    farm_label = (
        "all"
        if selected_farms == list(base.active_farms)
        else "-".join(selected_farms)
    )
    run_id = f"synthetic-{scenario_id}-seed{seed}-{days}d-{farm_label}"
    collector = DatasetCollector(
        scenario=scenario,
        run_id=run_id,
        seed=seed,
        farms=selected_farms,
        start_epoch_s=scenario.start_epoch_s,
    )
    transport = _CollectingTransport(collector)
    runtime = SimulationRuntime(
        scenario,
        seed=seed,
        speed=speed,
        transport=transport,
        step_s=step_s,
        max_published=16,
    )
    collector.runtime = runtime
    runtime.start()
    runtime.run_id = run_id
    duration_s = float(scenario.duration_s)
    control_interval_s = max(CONTROL_INTERVAL_S, float(step_s))
    last_irrigation: dict[str, float] = {}
    elapsed = 0.0
    next_control = 0.0
    while elapsed < duration_s - 1e-9:
        delivered = False
        if elapsed + 1e-9 >= next_control:
            delivered = _deliver_irrigation(
                runtime,
                pattern=irrigation_pattern,
                scenario_id=scenario_id,
                seed=seed,
                run_id=run_id,
                farms=selected_farms,
                elapsed=elapsed,
                last_irrigation=last_irrigation,
            )
            next_control += control_interval_s
        if delivered:
            # Pump commands last 60 s. Use the simulator's fine step for that
            # window so the existing actuator and soil models see the flow.
            pump_window = min(float(COMMAND_DURATION_S), duration_s - elapsed)
            runtime.step_s = PUMP_STEP_S
            try:
                advanced = runtime.advance_virtual(pump_window)
            finally:
                runtime.step_s = step_s
            if advanced <= 0:
                break
            elapsed = float(runtime.clock.elapsed)
            if runtime._state == "stopped":
                break
        target_elapsed = min(next_control, duration_s)
        chunk = target_elapsed - elapsed
        if chunk > 1e-9:
            advanced = runtime.advance_virtual(chunk)
            if advanced <= 0:
                break
            elapsed = float(runtime.clock.elapsed)
            if runtime._state == "stopped":
                break
    if runtime._state in ("running", "paused"):
        runtime.stop()
    metadata = _metadata(
        scenario=scenario,
        run_id=run_id,
        seed=seed,
        farms=selected_farms,
        days=days,
        sample_interval_s=sample_interval_s,
        step_s=step_s,
        speed=speed,
        pattern=irrigation_pattern,
        rows=collector.rows,
        csv_path=Path("pending.csv"),
        dataset_sha256="",
    )
    return collector.rows, metadata, scenario, selected_farms, run_id


def generate_datasets(
    *,
    days: int = DEFAULT_DAYS,
    farms: str | Sequence[str] = "all",
    scenarios: str | Sequence[str] = "all",
    seeds: str | Sequence[int] = DEFAULT_SEEDS,
    output_dir: Path | str = DEFAULT_OUTPUT_DIR,
    sample_interval_s: int = DEFAULT_SAMPLE_INTERVAL_S,
    step_s: float = DEFAULT_STEP_S,
    speed: float = DEFAULT_SPEED,
    irrigation_pattern: str = DEFAULT_IRRIGATION_PATTERN,
    overwrite: bool = True,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    if days < 1:
        raise DatasetError("days must be 1 or more.")
    if sample_interval_s < 1:
        raise DatasetError("sample_interval_s must be 1 or more.")
    if step_s <= 0:
        raise DatasetError("step_s must be positive.")
    validate_speed(speed)
    if irrigation_pattern not in IRRIGATION_PATTERNS:
        raise DatasetError(
            f"Unknown irrigation pattern {irrigation_pattern!r}. "
            f"Choose from: {', '.join(IRRIGATION_PATTERNS)}."
        )
    scenario_list = resolve_scenarios(scenarios)
    seed_list = parse_seeds(seeds)
    output = Path(output_dir)
    if output.exists() and not output.is_dir():
        raise DatasetError(f"Output path is not a directory: {output}.")
    output.mkdir(parents=True, exist_ok=True)
    datasets: list[dict[str, Any]] = []
    all_farms: set[str] = set()
    for scenario_id in scenario_list:
        base = load_scenario(scenario_id)
        selected_farms = resolve_farms(base, farms)
        all_farms.update(selected_farms)
        farm_suffix = (
            ""
            if selected_farms == list(base.active_farms)
            else "_" + "-".join(selected_farms)
        )
        for seed in seed_list:
            if progress is not None:
                progress(
                    f"Generating {scenario_id} seed={seed} days={days} "
                    f"farms={','.join(selected_farms)}"
                )
            rows, metadata, scenario, selected, run_id = run_generation(
                scenario_id=scenario_id,
                seed=seed,
                days=days,
                farms=selected_farms,
                sample_interval_s=sample_interval_s,
                step_s=step_s,
                speed=speed,
                irrigation_pattern=irrigation_pattern,
            )
            filename = f"synthetic_{scenario_id}_seed{seed}_{days}d{farm_suffix}.csv"
            csv_path = output / filename
            metadata_path = output / f"{filename[:-4]}.metadata.json"
            for target in (csv_path, metadata_path):
                if target.exists() and not target.name.startswith("synthetic_"):
                    raise DatasetError(
                        f"Refusing to overwrite unrelated file: {target}."
                    )
            if not overwrite and csv_path.exists():
                if progress is not None:
                    progress(f"Skipping existing dataset: {csv_path.name}")
                continue
            dataset_sha = _write_csv(csv_path, rows)
            metadata = _metadata(
                scenario=scenario,
                run_id=run_id,
                seed=seed,
                farms=selected,
                days=days,
                sample_interval_s=sample_interval_s,
                step_s=step_s,
                speed=speed,
                pattern=irrigation_pattern,
                rows=rows,
                csv_path=csv_path,
                dataset_sha256=dataset_sha,
            )
            metadata_path.write_text(
                json.dumps(metadata, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            datasets.append(
                {
                    "dataset_file": csv_path.name,
                    "metadata_file": metadata_path.name,
                    "dataset_sha256": dataset_sha,
                    "scenario": scenario_id,
                    "seed": seed,
                    "farm_ids": selected,
                    "simulation_run_id": run_id,
                    "record_counts": metadata["record_counts"],
                    "provenance": PROVENANCE,
                }
            )
    manifest = {
        "schema_version": DATASET_SCHEMA_VERSION,
        "provenance": PROVENANCE,
        "generation_timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "simulator_name": SIMULATOR_NAME,
        "simulator_version": SIMULATOR_VERSION,
        "days": days,
        "farms": sorted(all_farms),
        "seeds": seed_list,
        "scenarios": scenario_list,
        "sample_interval_s": sample_interval_s,
        "step_s": step_s,
        "speed": speed,
        "irrigation_pattern": irrigation_pattern,
        "datasets": datasets,
        "total_records": sum(
            int(item["record_counts"]["total"]) for item in datasets
        ),
        "total_invalid_or_missing": sum(
            int(item["record_counts"]["invalid_or_missing"]) for item in datasets
        ),
        "total_excluded_from_training": sum(
            int(item["record_counts"]["excluded_from_training"])
            for item in datasets
        ),
        "notes": [
            "Every dataset file name starts with synthetic_.",
            "All records are synthetic and are not written to the production "
            "telemetry database.",
            "The default exhibition scenarios and live simulator configuration "
            "are unchanged.",
        ],
    }
    manifest_path = output / "synthetic_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m sim.dataset",
        description="S-16 synthetic dataset generation and validation.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    generate = sub.add_parser("generate", help="Generate synthetic datasets")
    generate.add_argument("--days", type=int, default=DEFAULT_DAYS)
    generate.add_argument("--farms", default="all")
    generate.add_argument("--scenarios", default="all")
    generate.add_argument("--seeds", default="101,202")
    generate.add_argument("--output", default=str(DEFAULT_OUTPUT_DIR))
    generate.add_argument(
        "--sample-interval-s", type=int, default=DEFAULT_SAMPLE_INTERVAL_S
    )
    generate.add_argument("--step-s", type=float, default=DEFAULT_STEP_S)
    generate.add_argument("--speed", type=float, default=DEFAULT_SPEED)
    generate.add_argument(
        "--irrigation-pattern",
        choices=IRRIGATION_PATTERNS,
        default=DEFAULT_IRRIGATION_PATTERN,
    )
    generate.add_argument("--no-overwrite", action="store_true")

    validate = sub.add_parser(
        "validate", help="Compare real H-11 drying curves with synthetic runs"
    )
    validate.add_argument("--synthetic-dir", default=str(DEFAULT_OUTPUT_DIR))
    validate.add_argument("--real-dir", action="append", default=None)
    validate.add_argument(
        "--output",
        default=str(REPO_ROOT / "docs" / "evidence" / "real-vs-simulated-validation.md"),
    )
    validate.add_argument(
        "--json-output",
        default=str(REPO_ROOT / "docs" / "evidence" / "s16_validation_summary.json"),
    )
    validate.add_argument("--validation-seeds", default="9101,9202")
    validate.add_argument("--validation-scenarios", default="normal_week,heatwave")
    validate.add_argument("--days", type=int, default=DEFAULT_DAYS)
    validate.add_argument(
        "--sample-interval-s", type=int, default=DEFAULT_SAMPLE_INTERVAL_S
    )
    validate.add_argument("--step-s", type=float, default=DEFAULT_STEP_S)
    validate.add_argument("--speed", type=float, default=DEFAULT_SPEED)
    validate.add_argument("--m-min", type=float, default=15.0)
    validate.add_argument("--max-gap-s", type=float, default=7200.0)
    validate.add_argument("--min-duration-s", type=float, default=7200.0)
    validate.add_argument("--min-points", type=int, default=4)
    validate.add_argument("--start-moisture-min", type=float, default=None)
    validate.add_argument("--start-moisture-max", type=float, default=None)

    plot = sub.add_parser("plot", help="Generate drying-curve comparison charts")
    plot.add_argument("--synthetic-dir", default=str(DEFAULT_OUTPUT_DIR))
    plot.add_argument("--real-dir", action="append", default=None)
    plot.add_argument(
        "--output-dir", default=str(REPO_ROOT / "docs" / "evidence")
    )
    plot.add_argument("--farm", default="farm_a")
    plot.add_argument("--scenario", default="normal_week")
    plot.add_argument("--seeds", default="101,202")
    plot.add_argument("--m-min", type=float, default=15.0)
    plot.add_argument("--max-gap-s", type=float, default=7200.0)
    plot.add_argument("--min-duration-s", type=float, default=7200.0)
    plot.add_argument("--min-points", type=int, default=4)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "generate":
            manifest = generate_datasets(
                days=args.days,
                farms=args.farms,
                scenarios=args.scenarios,
                seeds=args.seeds,
                output_dir=args.output,
                sample_interval_s=args.sample_interval_s,
                step_s=args.step_s,
                speed=args.speed,
                irrigation_pattern=args.irrigation_pattern,
                overwrite=not args.no_overwrite,
                progress=lambda message: print(message, file=sys.stderr),
            )
            print(
                f"Generated {len(manifest['datasets'])} datasets, "
                f"{manifest['total_records']} records, "
                f"{manifest['total_invalid_or_missing']} invalid/missing rows."
            )
            print(f"Manifest: {Path(args.output) / 'synthetic_manifest.json'}")
            return 0
        if args.command == "validate":
            from sim.validation import run_validation_cli

            return run_validation_cli(args)
        if args.command == "plot":
            from sim.plotting import run_plot_cli

            return run_plot_cli(args)
    except (DatasetError, ScenarioError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
