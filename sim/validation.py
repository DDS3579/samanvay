"""S-16 real-versus-simulated drying-curve validation pipeline.

The pipeline loads real H-11 drying observations only when they exist, filters
drying periods with explicit quality rules, estimates the existing soil-model
drying coefficient from those periods, and compares them with S-13 synthetic
runs that use separate validation seeds. It never fabricates real observations.
"""

from __future__ import annotations

import csv
import json
import math
import statistics
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sim.dataset import (
    DATASET_COLUMNS,
    DEFAULT_DAYS,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_SAMPLE_INTERVAL_S,
    DEFAULT_SPEED,
    DEFAULT_STEP_S,
    PROVENANCE,
    REPO_ROOT,
    DatasetError,
    generate_datasets,
    parse_seeds,
)
from sim.engine.soil import SoilModel

REAL_PROVENANCE = frozenset({"REAL", "MEASURED", "HARDWARE"})
SYNTHETIC_PROVENANCE = frozenset({PROVENANCE})
DEFAULT_VALIDATION_SEEDS = (9101, 9202)
DEFAULT_VALIDATION_SCENARIOS = ("normal_week", "heatwave")
MAX_GAP_S = 7200.0
MIN_DURATION_S = 7200.0
MIN_POINTS = 4
MODEL_MIN_TEMPERATURE_FACTOR_FOR_REPORT = 0.1


def _find_real_csv_files(real_dirs: list[Path]) -> list[Path]:
    found: list[Path] = []
    for directory in real_dirs:
        if not directory.exists() or not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*.csv")):
            name = path.name.lower()
            if name.startswith("synthetic_"):
                continue
            if any(token in name for token in ("real", "h11", "drying")):
                found.append(path)
    return sorted(set(found))


def _parse_time_seconds(row: dict[str, Any]) -> float | None:
    elapsed = row.get("simulated_elapsed_time_s")
    if elapsed not in (None, ""):
        try:
            return float(elapsed)
        except (TypeError, ValueError):
            return None
    elapsed = row.get("elapsed_s")
    if elapsed not in (None, ""):
        try:
            return float(elapsed)
        except (TypeError, ValueError):
            return None
    raw = row.get("timestamp")
    if raw in (None, ""):
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        pass
    try:
        text = str(raw).strip().replace("Z", "+00:00")
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def _optional_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _optional_bool(value: Any) -> bool | None:
    if value in (None, ""):
        return None
    text = str(value).strip().lower()
    if text in ("true", "1", "yes", "y"):
        return True
    if text in ("false", "0", "no", "n"):
        return False
    return None


def normalize_row(row: dict[str, Any]) -> dict[str, Any]:
    provenance = str(row.get("provenance", "")).strip().upper()
    return {
        "farm_id": str(row.get("farm_id", "")).strip(),
        "time_s": _parse_time_seconds(row),
        "soil_moisture_pct": _optional_float(
            row.get("soil_moisture_pct", row.get("soil_moisture"))
        ),
        "quality_state": str(row.get("quality_state", "")).strip().lower(),
        "irrigation_state": str(row.get("irrigation_state", "")).strip().lower(),
        "rainfall_mm_per_hour": _optional_float(
            row.get("rainfall_mm_per_hour", row.get("rainfall"))
        ),
        "air_temperature_c": _optional_float(
            row.get("air_temperature_c", row.get("air_temperature"))
        ),
        "provenance": provenance,
        "calibrated": _optional_bool(row.get("calibrated")),
        "simulated_faults": str(row.get("simulated_faults", "")).strip(),
        "scenario": str(row.get("scenario", "")).strip(),
        "seed": str(row.get("seed", "")).strip(),
        "timestamp": str(row.get("timestamp", "")).strip(),
    }


def load_csv_rows(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise DatasetError(f"CSV has no header: {path}.")
        return [normalize_row(row) for row in reader]


def load_synthetic_datasets(
    synthetic_dir: Path,
    *,
    seeds: set[int] | None = None,
    scenarios: set[str] | None = None,
) -> list[tuple[Path, list[dict[str, Any]]]]:
    directory = Path(synthetic_dir)
    if not directory.is_dir():
        raise DatasetError(f"Synthetic directory not found: {directory}.")
    datasets: list[tuple[Path, list[dict[str, Any]]]] = []
    for path in sorted(directory.glob("synthetic_*.csv")):
        rows = load_csv_rows(path)
        if not rows:
            continue
        if any(row["provenance"] not in SYNTHETIC_PROVENANCE for row in rows):
            raise DatasetError(
                f"Synthetic dataset {path.name} contains rows without SYNTHETIC "
                "provenance. Refusing to mix real and synthetic observations."
            )
        if seeds is not None:
            rows = [row for row in rows if row["seed"] and int(row["seed"]) in seeds]
        if scenarios is not None:
            rows = [row for row in rows if row["scenario"] in scenarios]
        if rows:
            datasets.append((path, rows))
    return datasets


def load_real_datasets(real_dirs: list[Path]) -> list[tuple[Path, list[dict[str, Any]]]]:
    datasets: list[tuple[Path, list[dict[str, Any]]]] = []
    for path in _find_real_csv_files(real_dirs):
        rows = load_csv_rows(path)
        if not rows:
            continue
        invalid = [
            row
            for row in rows
            if row["provenance"] not in REAL_PROVENANCE
        ]
        if invalid:
            raise DatasetError(
                f"Real dataset {path.name} must label every row with real "
                "provenance (REAL, MEASURED or HARDWARE)."
            )
        datasets.append((path, rows))
    return datasets


def _is_eligible(
    row: dict[str, Any],
    *,
    source: str,
    m_min: float,
    exclude_faults: bool,
) -> bool:
    if not row["farm_id"] or row["time_s"] is None:
        return False
    moisture = row["soil_moisture_pct"]
    if moisture is None or not math.isfinite(moisture):
        return False
    if moisture <= m_min + 0.5:
        return False
    if row["quality_state"] != "valid":
        return False
    if row["irrigation_state"] not in ("off", "0", "false", "no"):
        return False
    rainfall = row["rainfall_mm_per_hour"]
    if rainfall is None or rainfall > 0.0:
        return False
    if source == "synthetic":
        if exclude_faults and row["simulated_faults"]:
            return False
    else:
        if row["calibrated"] is False:
            return False
    return True


def _compute_period(
    rows: list[dict[str, Any]],
    *,
    source: str,
    m_min: float,
    model: SoilModel,
) -> dict[str, Any] | None:
    if len(rows) < 2:
        return None
    start_moisture = float(rows[0]["soil_moisture_pct"])
    if start_moisture <= m_min:
        return None
    temperatures = [
        value
        for value in (row["air_temperature_c"] for row in rows)
        if value is not None and math.isfinite(value)
    ]
    mean_temp = statistics.fmean(temperatures) if temperatures else 25.0
    cumulative_f = 0.0
    points: list[tuple[float, float]] = [(0.0, 1.0)]
    sum_fy = 0.0
    sum_ff = 0.0
    for previous, current in zip(rows, rows[1:], strict=False):
        dt_s = float(current["time_s"]) - float(previous["time_s"])
        if dt_s <= 0:
            continue
        prev_temp = (
            previous["air_temperature_c"]
            if previous["air_temperature_c"] is not None
            else 25.0
        )
        curr_temp = (
            current["air_temperature_c"]
            if current["air_temperature_c"] is not None
            else 25.0
        )
        temp = (prev_temp + curr_temp) / 2.0
        factor = model.temperature_factor(temp)
        cumulative_f += factor * (dt_s / 3600.0)
        moisture = float(current["soil_moisture_pct"])
        ratio = max(moisture - m_min, 1e-9) / max(start_moisture - m_min, 1e-9)
        y = math.log(ratio)
        points.append((cumulative_f, ratio))
        sum_fy += cumulative_f * y
        sum_ff += cumulative_f * cumulative_f
    duration_s = float(rows[-1]["time_s"]) - float(rows[0]["time_s"])
    if duration_s <= 0:
        return None
    k_eff = (-sum_fy / sum_ff) if sum_ff > 0 else None
    if k_eff is not None and (not math.isfinite(k_eff) or k_eff <= 0):
        k_eff = None
    rate = (
        (float(rows[-1]["soil_moisture_pct"]) - start_moisture)
        / (duration_s / 3600.0)
    )
    return {
        "source": source,
        "farm_id": rows[0]["farm_id"],
        "start_time_s": float(rows[0]["time_s"]),
        "end_time_s": float(rows[-1]["time_s"]),
        "duration_s": round(duration_s, 3),
        "points": len(rows),
        "start_moisture_pct": round(start_moisture, 4),
        "end_moisture_pct": round(float(rows[-1]["soil_moisture_pct"]), 4),
        "mean_temperature_c": round(mean_temp, 3),
        "k_eff_per_hour": round(k_eff, 6) if k_eff is not None else None,
        "mean_rate_pct_per_hour": round(rate, 6),
        "cumulative_temperature_factor": round(cumulative_f, 6),
        "normalized_curve": points,
        "scenario": rows[0]["scenario"],
        "seed": rows[0]["seed"],
        "rows": rows,
    }


def extract_drying_periods(
    rows: list[dict[str, Any]],
    *,
    source: str,
    m_min: float = 15.0,
    max_gap_s: float = MAX_GAP_S,
    min_duration_s: float = MIN_DURATION_S,
    min_points: int = MIN_POINTS,
    start_moisture_range: tuple[float, float] | None = None,
    exclude_faults: bool = True,
) -> list[dict[str, Any]]:
    if source not in ("real", "synthetic"):
        raise DatasetError("source must be 'real' or 'synthetic'.")
    allowed = REAL_PROVENANCE if source == "real" else SYNTHETIC_PROVENANCE
    if any(row["provenance"] not in allowed for row in rows):
        raise DatasetError(
            f"Cannot treat {source} rows with mixed provenance as one dataset."
        )
    model = SoilModel(k_per_hour=1.0, m_min=m_min)
    by_farm: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row["farm_id"] and row["time_s"] is not None:
            by_farm.setdefault(row["farm_id"], []).append(row)
    periods: list[dict[str, Any]] = []
    for farm_id in sorted(by_farm):
        farm_rows = sorted(by_farm[farm_id], key=lambda item: item["time_s"])
        segments: list[list[dict[str, Any]]] = []
        current: list[dict[str, Any]] = []
        previous_time: float | None = None
        for row in farm_rows:
            if not _is_eligible(
                row, source=source, m_min=m_min, exclude_faults=exclude_faults
            ):
                if current:
                    segments.append(current)
                    current = []
                previous_time = None
                continue
            time_s = float(row["time_s"])
            if current and previous_time is not None and time_s - previous_time <= max_gap_s:
                current.append(row)
            else:
                if current:
                    segments.append(current)
                current = [row]
            previous_time = time_s
        if current:
            segments.append(current)
        for segment in segments:
            if len(segment) < min_points:
                continue
            duration = float(segment[-1]["time_s"]) - float(segment[0]["time_s"])
            if duration < min_duration_s:
                continue
            start_moisture = float(segment[0]["soil_moisture_pct"])
            if start_moisture_range is not None:
                low, high = start_moisture_range
                if not (low <= start_moisture <= high):
                    continue
            period = _compute_period(
                segment, source=source, m_min=m_min, model=model
            )
            if period is not None:
                periods.append(period)
    return periods


def summarize_periods(periods: list[dict[str, Any]]) -> dict[str, Any]:
    if not periods:
        return {
            "count": 0,
            "farms": [],
            "median_k_per_hour": None,
            "mean_k_per_hour": None,
            "median_rate_pct_per_hour": None,
            "mean_rate_pct_per_hour": None,
            "start_moisture_min": None,
            "start_moisture_max": None,
            "duration_min_s": None,
            "duration_max_s": None,
        }
    k_values = [
        float(period["k_eff_per_hour"])
        for period in periods
        if period["k_eff_per_hour"] is not None
    ]
    rates = [float(period["mean_rate_pct_per_hour"]) for period in periods]
    starts = [float(period["start_moisture_pct"]) for period in periods]
    durations = [float(period["duration_s"]) for period in periods]
    return {
        "count": len(periods),
        "farms": sorted({str(period["farm_id"]) for period in periods}),
        "median_k_per_hour": round(statistics.median(k_values), 6) if k_values else None,
        "mean_k_per_hour": (
            round(statistics.fmean(k_values), 6) if k_values else None
        ),
        "median_rate_pct_per_hour": round(statistics.median(rates), 6),
        "mean_rate_pct_per_hour": round(statistics.fmean(rates), 6),
        "start_moisture_min": round(min(starts), 4),
        "start_moisture_max": round(max(starts), 4),
        "duration_min_s": round(min(durations), 3),
        "duration_max_s": round(max(durations), 3),
    }


def _fit_rmse(periods: list[dict[str, Any]], k: float, m_min: float) -> float | None:
    model = SoilModel(k_per_hour=k, m_min=m_min)
    squared: list[float] = []
    for period in periods:
        rows = period["rows"]
        predicted = float(rows[0]["soil_moisture_pct"])
        for previous, current in zip(rows, rows[1:], strict=False):
            dt_s = float(current["time_s"]) - float(previous["time_s"])
            if dt_s <= 0:
                continue
            temp = current["air_temperature_c"]
            if temp is None:
                temp = previous["air_temperature_c"]
            if temp is None:
                temp = 25.0
            predicted = model.step(
                predicted,
                dt_seconds=dt_s,
                air_temp_c=float(temp),
                pump_on=False,
                rain_mm_per_hour=0.0,
            )
            observed = float(current["soil_moisture_pct"])
            squared.append((predicted - observed) ** 2)
    if not squared:
        return None
    return round(math.sqrt(statistics.fmean(squared)), 6)


def _median_curve(
    periods: list[dict[str, Any]], grid: list[float]
) -> list[float | None]:
    result: list[float | None] = []
    for x in grid:
        values: list[float] = []
        for period in periods:
            curve = period["normalized_curve"]
            if not curve or x > curve[-1][0] + 1e-9:
                continue
            for (x0, y0), (x1, y1) in zip(curve, curve[1:], strict=False):
                if x0 <= x <= x1:
                    if x1 == x0:
                        values.append(y1)
                    else:
                        ratio = (x - x0) / (x1 - x0)
                        values.append(y0 + (y1 - y0) * ratio)
                    break
            else:
                if abs(x - curve[-1][0]) < 1e-9:
                    values.append(curve[-1][1])
        result.append(round(statistics.median(values), 6) if values else None)
    return result


def compare_real_vs_simulated(
    real_periods: list[dict[str, Any]],
    sim_periods: list[dict[str, Any]],
    *,
    m_min: float = 15.0,
) -> dict[str, Any]:
    real_summary = summarize_periods(real_periods)
    sim_summary = summarize_periods(sim_periods)
    if not real_periods:
        return {
            "status": "BLOCKED",
            "reason": "No real drying periods passed the quality filters.",
            "real": real_summary,
            "simulated": sim_summary,
            "shape_rmse": None,
        }
    if not sim_periods:
        return {
            "status": "BLOCKED",
            "reason": "No simulated drying periods passed the quality filters.",
            "real": real_summary,
            "simulated": sim_summary,
            "shape_rmse": None,
        }
    max_real_f = max(period["cumulative_temperature_factor"] for period in real_periods)
    max_sim_f = max(period["cumulative_temperature_factor"] for period in sim_periods)
    max_f = min(max_real_f, max_sim_f)
    shape_rmse = None
    if max_f > 0:
        grid = [max_f * index / 19.0 for index in range(20)]
        real_curve = _median_curve(real_periods, grid)
        sim_curve = _median_curve(sim_periods, grid)
        pairs = [
            (a, b)
            for a, b in zip(real_curve, sim_curve, strict=False)
            if a is not None and b is not None
        ]
        if pairs:
            shape_rmse = round(
                math.sqrt(
                    statistics.fmean((a - b) ** 2 for a, b in pairs)
                ),
                6,
            )
    delta_k = None
    if (
        real_summary["median_k_per_hour"] is not None
        and sim_summary["median_k_per_hour"] is not None
    ):
        delta_k = round(
            real_summary["median_k_per_hour"] - sim_summary["median_k_per_hour"], 6
        )
    return {
        "status": "COMPARED",
        "reason": None,
        "real": real_summary,
        "simulated": sim_summary,
        "delta_median_k_per_hour": delta_k,
        "shape_rmse": shape_rmse,
        "m_min": m_min,
    }


def suggest_parameter_adjustment(
    real_periods: list[dict[str, Any]],
    *,
    original_k: float,
    original_noise: float,
    m_min: float,
) -> dict[str, Any]:
    k_values = [
        float(period["k_eff_per_hour"])
        for period in real_periods
        if period["k_eff_per_hour"] is not None
    ]
    farms = {period["farm_id"] for period in real_periods}
    if len(k_values) < 3 or len(farms) < 2:
        return {
            "status": "INSUFFICIENT_EVIDENCE",
            "reason": (
                "At least 3 valid real drying periods across 2 farms are needed. "
                "No parameter change is suggested."
            ),
            "original_parameters": {
                "k_per_hour": original_k,
                "noise_sigma_pct": original_noise,
                "m_min": m_min,
            },
            "suggested_parameters": None,
            "adjusted_parameters": None,
        }
    suggested_k = statistics.median(k_values)
    before_rmse = _fit_rmse(real_periods, original_k, m_min)
    after_rmse = _fit_rmse(real_periods, suggested_k, m_min)
    residuals: list[float] = []
    model = SoilModel(k_per_hour=suggested_k, m_min=m_min)
    for period in real_periods:
        rows = period["rows"]
        predicted = float(rows[0]["soil_moisture_pct"])
        for previous, current in zip(rows, rows[1:], strict=False):
            dt_s = float(current["time_s"]) - float(previous["time_s"])
            if dt_s <= 0:
                continue
            temp = current["air_temperature_c"]
            if temp is None:
                temp = previous["air_temperature_c"]
            if temp is None:
                temp = 25.0
            predicted = model.step(
                predicted,
                dt_seconds=dt_s,
                air_temp_c=float(temp),
                pump_on=False,
                rain_mm_per_hour=0.0,
            )
            residuals.append(float(current["soil_moisture_pct"]) - predicted)
    suggested_noise = None
    if residuals:
        centre = statistics.median(residuals)
        mad = statistics.median(abs(value - centre) for value in residuals)
        if mad > 0:
            suggested_noise = round(1.4826 * mad, 6)
    improved = (
        before_rmse is not None
        and after_rmse is not None
        and after_rmse < before_rmse
    )
    return {
        "status": "SUGGESTED" if improved else "NO_IMPROVEMENT",
        "reason": (
            "Suggested values are reported only. Scenario files are not changed "
            "automatically; review and apply them explicitly."
            if improved
            else "The suggested k did not improve the real-period fit."
        ),
        "original_parameters": {
            "k_per_hour": original_k,
            "noise_sigma_pct": original_noise,
            "m_min": m_min,
        },
        "suggested_parameters": {
            "k_per_hour": round(suggested_k, 6),
            "noise_sigma_pct": suggested_noise,
            "m_min": m_min,
        },
        "adjusted_parameters": None,
        "before_rmse_pct": before_rmse,
        "after_rmse_pct": after_rmse,
        "improved": improved,
    }


def _original_parameters_from_synthetic(synthetic_dir: Path) -> dict[str, Any]:
    parameters: dict[str, Any] = {}
    for path in sorted(Path(synthetic_dir).glob("synthetic_*.metadata.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        farms = data.get("active_model_parameters", {}).get("farms", {})
        for farm_id, config in farms.items():
            soil = config.get("soil", {})
            sensor = config.get("sensor", {})
            parameters.setdefault(
                farm_id,
                {
                    "k_per_hour": soil.get("k_per_hour"),
                    "m_min": soil.get("m_min"),
                    "noise_sigma_pct": sensor.get("noise_sigma_pct"),
                },
            )
    return parameters


def _load_validation_synthetic(
    synthetic_dir: Path,
    *,
    validation_seeds: list[int],
    validation_scenarios: list[str],
    days: int,
    sample_interval_s: int,
    step_s: float,
    speed: float,
) -> list[tuple[Path, list[dict[str, Any]]]]:
    seed_set = set(validation_seeds)
    scenario_set = set(validation_scenarios)
    datasets = load_synthetic_datasets(
        synthetic_dir, seeds=seed_set, scenarios=scenario_set
    )
    if datasets:
        return datasets
    with tempfile.TemporaryDirectory(prefix="samanvay-s16-validation-") as temp_dir:
        generate_datasets(
            days=days,
            farms="all",
            scenarios=validation_scenarios,
            seeds=validation_seeds,
            output_dir=temp_dir,
            sample_interval_s=sample_interval_s,
            step_s=step_s,
            speed=speed,
            irrigation_pattern="mixed",
        )
        return load_synthetic_datasets(
            Path(temp_dir), seeds=seed_set, scenarios=scenario_set
        )


def run_validation(
    *,
    synthetic_dir: Path | str = DEFAULT_OUTPUT_DIR,
    real_dirs: list[Path] | None = None,
    validation_seeds: list[int] | str = DEFAULT_VALIDATION_SEEDS,
    validation_scenarios: list[str] | str = DEFAULT_VALIDATION_SCENARIOS,
    days: int = DEFAULT_DAYS,
    sample_interval_s: int = DEFAULT_SAMPLE_INTERVAL_S,
    step_s: float = DEFAULT_STEP_S,
    speed: float = DEFAULT_SPEED,
    m_min: float = 15.0,
    max_gap_s: float = MAX_GAP_S,
    min_duration_s: float = MIN_DURATION_S,
    min_points: int = MIN_POINTS,
    start_moisture_range: tuple[float, float] | None = None,
) -> dict[str, Any]:
    synthetic_path = Path(synthetic_dir)
    directories = (
        [Path(item) for item in real_dirs]
        if real_dirs is not None
        else [REPO_ROOT / "docs" / "evidence", REPO_ROOT / "docs" / "hardware"]
    )
    seeds = parse_seeds(validation_seeds) if isinstance(validation_seeds, str) else list(
        validation_seeds
    )
    scenarios = (
        [item.strip() for item in validation_scenarios.split(",") if item.strip()]
        if isinstance(validation_scenarios, str)
        else list(validation_scenarios)
    )
    real_files = _find_real_csv_files(directories)
    original_params = _original_parameters_from_synthetic(synthetic_path)
    base_report: dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "real_inputs": {
            "directories": [str(path) for path in directories],
            "files": [str(path) for path in real_files],
            "missing": (
                "No H-11 real drying-curve CSV files found. Expected files named "
                "real_*.csv, h11_*.csv or *drying*.csv with explicit REAL "
                "provenance."
                if not real_files
                else None
            ),
        },
        "methodology": {
            "model": "S-13 SoilModel: dm/dt = -k * f(T) * (m - m_min)",
            "k_estimation": (
                "least-squares fit through the origin of the existing model "
                "log-ratio against cumulative temperature factor"
            ),
            "filters": {
                "quality_state": "valid",
                "irrigation_state": "off",
                "rainfall_mm_per_hour": "0",
                "simulated_faults": "none for synthetic rows",
                "max_gap_s": max_gap_s,
                "min_duration_s": min_duration_s,
                "min_points": min_points,
                "m_min": m_min,
            },
            "validation_seeds": seeds,
            "validation_scenarios": scenarios,
        },
        "dataset_schema": list(DATASET_COLUMNS),
        "provenance_rules": [
            "Every synthetic record has provenance=SYNTHETIC.",
            "Real records must use REAL, MEASURED or HARDWARE provenance.",
            "Mixed real and synthetic rows in one dataset are rejected.",
            "soil_moisture_pct is calibrated; raw_sensor_value is raw ADC; "
            "soil_moisture_truth_pct is simulator ground truth.",
            "Invalid or missing quality_state values are never converted to zero.",
        ],
        "generation": {
            "simulator": "existing S-13 SimulationRuntime",
            "training_seeds": "101,202 (default generate command)",
            "validation_seeds": seeds,
            "validation_scenarios": scenarios,
            "scenario_coverage": (
                "normal_week, drought, heatwave, rain_forecast, sensor_failure; "
                "mixed irrigation patterns daily, none, threshold, alternating; "
                "each run uses a separate seed and scenario initial moisture."
            ),
        },
        "original_parameters": original_params,
        "adjusted_parameters": None,
        "real_periods": [],
        "simulated_periods": [],
        "comparison": None,
        "parameter_assessment": {
            "status": "NOT_RUN",
            "reason": "Validation is blocked until H-11 real drying curves exist.",
            "original_parameters": original_params,
            "suggested_parameters": None,
            "adjusted_parameters": None,
        },
        "limitations": [
            "H-11 real drying-curve evidence is not present in the repository.",
            "No real observations were fabricated or inferred.",
            "The simulator has not been validated against physical measurements "
            "in this run.",
            "The synthetic calibration uses scenario sensor references, not "
            "measured H-11 calibration records.",
        ],
        "reproduction": {
            "generate": "python -m sim.dataset generate --days 60 --farms all",
            "validate": (
                "python -m sim.dataset validate --synthetic-dir sim/data "
                "--real-dir docs/evidence --real-dir docs/hardware"
            ),
            "plot": (
                "python -m sim.dataset plot --synthetic-dir sim/data "
                "--output-dir docs/evidence"
            ),
        },
    }
    if not real_files:
        base_report["status"] = "BLOCKED"
        base_report["reason"] = base_report["real_inputs"]["missing"]
        return base_report
    real_datasets = load_real_datasets(directories)
    real_rows = [row for _path, rows in real_datasets for row in rows]
    real_periods = extract_drying_periods(
        real_rows,
        source="real",
        m_min=m_min,
        max_gap_s=max_gap_s,
        min_duration_s=min_duration_s,
        min_points=min_points,
        start_moisture_range=start_moisture_range,
    )
    if not real_periods:
        base_report["status"] = "BLOCKED"
        base_report["reason"] = (
            "Real files were found, but no real drying periods passed the quality "
            "and continuity filters."
        )
        base_report["real_inputs"]["files"] = [str(path) for path, _ in real_datasets]
        return base_report
    synthetic_datasets = _load_validation_synthetic(
        synthetic_path,
        validation_seeds=seeds,
        validation_scenarios=scenarios,
        days=days,
        sample_interval_s=sample_interval_s,
        step_s=step_s,
        speed=speed,
    )
    sim_rows = [row for _path, rows in synthetic_datasets for row in rows]
    sim_periods = extract_drying_periods(
        sim_rows,
        source="synthetic",
        m_min=m_min,
        max_gap_s=max_gap_s,
        min_duration_s=min_duration_s,
        min_points=min_points,
        start_moisture_range=start_moisture_range,
    )
    real_summary = summarize_periods(real_periods)
    sim_summary = summarize_periods(sim_periods)
    overlap_range: tuple[float, float] | None = None
    if (
        real_summary["start_moisture_min"] is not None
        and sim_summary["start_moisture_min"] is not None
    ):
        low = max(
            float(real_summary["start_moisture_min"]),
            float(sim_summary["start_moisture_min"]),
        )
        high = min(
            float(real_summary["start_moisture_max"]),
            float(sim_summary["start_moisture_max"]),
        )
        if low <= high:
            overlap_range = (low, high)
    comparable_real = real_periods
    comparable_sim = sim_periods
    if overlap_range is not None:
        comparable_real = [
            period
            for period in real_periods
            if overlap_range[0] <= period["start_moisture_pct"] <= overlap_range[1]
        ]
        comparable_sim = [
            period
            for period in sim_periods
            if overlap_range[0] <= period["start_moisture_pct"] <= overlap_range[1]
        ]
    comparison = compare_real_vs_simulated(
        comparable_real, comparable_sim, m_min=m_min
    )
    original_k = 0.08
    original_noise = 0.8
    if original_params:
        k_values = [
            float(item["k_per_hour"])
            for item in original_params.values()
            if item.get("k_per_hour") is not None
        ]
        noise_values = [
            float(item["noise_sigma_pct"])
            for item in original_params.values()
            if item.get("noise_sigma_pct") is not None
        ]
        if k_values:
            original_k = statistics.median(k_values)
        if noise_values:
            original_noise = statistics.median(noise_values)
    assessment = suggest_parameter_adjustment(
        comparable_real,
        original_k=original_k,
        original_noise=original_noise,
        m_min=m_min,
    )
    base_report.update(
        {
            "status": "COMPARED" if comparison["status"] == "COMPARED" else "BLOCKED",
            "reason": comparison.get("reason"),
            "real_inputs": {
                "directories": [str(path) for path in directories],
                "files": [str(path) for path, _ in real_datasets],
                "missing": None,
            },
            "real_periods": [
                {
                    key: value
                    for key, value in period.items()
                    if key not in ("rows", "normalized_curve")
                }
                for period in real_periods
            ],
            "simulated_runs": [
                {"file": path.name, "rows": len(rows)}
                for path, rows in synthetic_datasets
            ],
            "simulated_periods": [
                {
                    key: value
                    for key, value in period.items()
                    if key not in ("rows", "normalized_curve")
                }
                for period in sim_periods
            ],
            "starting_moisture_overlap": overlap_range,
            "comparison": comparison,
            "parameter_assessment": assessment,
        }
    )
    return base_report


def _format_value(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.6g}"
    return str(value)


def render_validation_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# S-16 Real-versus-Simulated Drying-Curve Validation",
        "",
        f"**Status: {report['status']}**",
        "",
        f"Generated at: `{report.get('generated_at')}`",
        "",
        "## Summary",
        "",
    ]
    if report["status"] == "BLOCKED":
        lines.extend(
            [
                f"Validation is **BLOCKED**. {report.get('reason') or ''}".strip(),
                "",
                "No H-11 real observations were fabricated, inferred or labelled as real.",
                "The simulator is **not** claimed to be validated against physical "
                "measurements.",
                "",
            ]
        )
    else:
        comparison = report.get("comparison") or {}
        lines.extend(
            [
                "The real and synthetic drying periods were compared with the "
                "existing S-13 soil model.",
                "",
                f"- Real period count: {comparison.get('real', {}).get('count')}",
                f"- Simulated period count: "
                f"{comparison.get('simulated', {}).get('count')}",
                f"- Shape RMSE: {_format_value(comparison.get('shape_rmse'))}",
                "",
            ]
        )
    lines.extend(["## Real inputs", ""])
    real_inputs = report.get("real_inputs", {})
    lines.append(f"- Search directories: `{real_inputs.get('directories')}`")
    lines.append(f"- Files found: `{real_inputs.get('files')}`")
    if real_inputs.get("missing"):
        lines.append(f"- Missing inputs: {real_inputs['missing']}")
    lines.extend(["", "## Methodology", ""])
    methodology = report.get("methodology", {})
    lines.append(f"- Model: {methodology.get('model')}")
    lines.append(f"- k estimation: {methodology.get('k_estimation')}")
    lines.append(f"- Filters: `{methodology.get('filters')}`")
    lines.append(f"- Validation seeds: `{methodology.get('validation_seeds')}`")
    lines.append(f"- Validation scenarios: `{methodology.get('validation_scenarios')}`")
    lines.extend(["", "## Dataset schema and provenance rules", ""])
    lines.append("Columns: `" + "`, `".join(report.get("dataset_schema", [])) + "`")
    lines.append("")
    for rule in report.get("provenance_rules", []):
        lines.append(f"- {rule}")
    lines.extend(["", "## Generation workflow and seed strategy", ""])
    generation = report.get("generation", {})
    lines.append(f"- Simulator: {generation.get('simulator')}")
    lines.append(f"- Training seeds: {generation.get('training_seeds')}")
    lines.append(f"- Validation seeds: `{generation.get('validation_seeds')}`")
    lines.append(f"- Validation scenarios: `{generation.get('validation_scenarios')}`")
    lines.append(f"- Scenario coverage: {generation.get('scenario_coverage')}")
    lines.append(
        "- Collection uses the S-13 virtual clock; 60 simulated days are extended "
        "from the existing scenario definitions without editing the scenario files."
    )
    lines.append(
        "- Irrigation commands are contract v1.0 timed ON commands sent through "
        "the S-13 runtime; reservoir and weather models are the existing models."
    )
    lines.extend(["", "## Original simulator parameters", "", "```json"])
    lines.append(json.dumps(report.get("original_parameters"), indent=2, sort_keys=True))
    lines.extend(
        [
            "```",
            "",
            "## Adjusted parameters",
            "",
            json.dumps(report.get("adjusted_parameters"), indent=2),
            "",
            "No scenario file was modified automatically. A parameter suggestion "
            "is reported only when enough independent real periods exist and the "
            "fit improves.",
            "",
            "## Characteristic drying rate",
            "",
            "The existing model equation is `dm/dt = -k * f(T) * (m - m_min)`. "
            "For each valid period, `k_eff` is estimated from the log moisture "
            "ratio against cumulative temperature-factor time. The simple mean "
            "rate is also reported in percentage points per hour.",
            "",
            "## Comparison results",
            "",
        ]
    )
    comparison = report.get("comparison")
    if comparison:
        lines.extend(
            [
                "| Metric | Real | Simulated |",
                "|---|---|---|",
                f"| Periods | {comparison['real']['count']} | "
                f"{comparison['simulated']['count']} |",
                f"| Median k (1/h) | "
                f"{_format_value(comparison['real']['median_k_per_hour'])} | "
                f"{_format_value(comparison['simulated']['median_k_per_hour'])} |",
                f"| Mean k (1/h) | "
                f"{_format_value(comparison['real']['mean_k_per_hour'])} | "
                f"{_format_value(comparison['simulated']['mean_k_per_hour'])} |",
                f"| Median rate (%/h) | "
                f"{_format_value(comparison['real']['median_rate_pct_per_hour'])} | "
                f"{_format_value(comparison['simulated']['median_rate_pct_per_hour'])} |",
                f"| Start moisture range (%) | "
                f"{_format_value(comparison['real']['start_moisture_min'])}–"
                f"{_format_value(comparison['real']['start_moisture_max'])} | "
                f"{_format_value(comparison['simulated']['start_moisture_min'])}–"
                f"{_format_value(comparison['simulated']['start_moisture_max'])} |",
                "",
                f"Shape RMSE: `{_format_value(comparison.get('shape_rmse'))}`",
                "",
            ]
        )
    else:
        lines.extend(["Not available: validation is BLOCKED.", ""])
    simulated_runs = report.get("simulated_runs") or []
    if simulated_runs:
        lines.extend(["## Simulated runs used", ""])
        for item in simulated_runs:
            lines.append(f"- `{item.get('file')}`: {item.get('rows')} rows")
        lines.append("")
    assessment = report.get("parameter_assessment") or {}
    lines.extend(
        [
            "## Parameter assessment",
            "",
            f"- Status: `{assessment.get('status')}`",
            f"- Reason: {assessment.get('reason')}",
            f"- Suggested parameters: `{assessment.get('suggested_parameters')}`",
            f"- Adjusted parameters: `{assessment.get('adjusted_parameters')}`",
            f"- Before RMSE (%): `{assessment.get('before_rmse_pct')}`",
            f"- After RMSE (%): `{assessment.get('after_rmse_pct')}`",
            "",
            "## Limitations",
            "",
        ]
    )
    for item in report.get("limitations", []):
        lines.append(f"- {item}")
    lines.extend(["", "## Reproduction", "", "```bash"])
    for key, command in report.get("reproduction", {}).items():
        lines.append(command)
        lines.append(f"# {key}")
    lines.extend(["```", ""])
    return "\n".join(lines)


def write_validation_report(
    report: dict[str, Any],
    *,
    markdown_path: Path | str,
    json_path: Path | str | None = None,
) -> tuple[Path, Path | None]:
    markdown = Path(markdown_path)
    markdown.parent.mkdir(parents=True, exist_ok=True)
    markdown.write_text(render_validation_markdown(report), encoding="utf-8")
    written_json: Path | None = None
    if json_path is not None:
        written_json = Path(json_path)
        written_json.parent.mkdir(parents=True, exist_ok=True)
        written_json.write_text(
            json.dumps(report, indent=2, sort_keys=True, default=str) + "\n",
            encoding="utf-8",
        )
    return markdown, written_json


def run_validation_cli(args: Any) -> int:
    real_dirs = (
        [Path(item) for item in args.real_dir]
        if getattr(args, "real_dir", None)
        else None
    )
    start_range = None
    if args.start_moisture_min is not None or args.start_moisture_max is not None:
        start_range = (
            float(args.start_moisture_min) if args.start_moisture_min is not None else 0.0,
            float(args.start_moisture_max) if args.start_moisture_max is not None else 100.0,
        )
    report = run_validation(
        synthetic_dir=args.synthetic_dir,
        real_dirs=real_dirs,
        validation_seeds=args.validation_seeds,
        validation_scenarios=args.validation_scenarios,
        days=args.days,
        sample_interval_s=args.sample_interval_s,
        step_s=args.step_s,
        speed=args.speed,
        m_min=args.m_min,
        max_gap_s=args.max_gap_s,
        min_duration_s=args.min_duration_s,
        min_points=args.min_points,
        start_moisture_range=start_range,
    )
    markdown_path, json_path = write_validation_report(
        report,
        markdown_path=args.output,
        json_path=args.json_output,
    )
    print(f"Validation status: {report['status']}")
    if report.get("reason"):
        print(f"Reason: {report['reason']}")
    print(f"Report: {markdown_path}")
    if json_path is not None:
        print(f"JSON: {json_path}")
    return 0 if report["status"] == "COMPARED" else 1
