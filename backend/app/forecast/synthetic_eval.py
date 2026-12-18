"""Reproducible held-out evaluation on the S-16 synthetic datasets.

Run:

    python -m backend.app.forecast.synthetic_eval

Training uses simulation seed 101 and held-out evaluation uses seed 202. The
same simulation run never appears in both sets. Metrics are reported per farm,
scenario and horizon, with the persistence baseline beside every model.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.app.forecast import FORECAST_VERSION
from backend.app.forecast.evaluation import (
    chronological_split_examples,
    mean_absolute_error,
    r_squared,
)
from backend.app.forecast.exponential import fit_exponential_decay
from backend.app.forecast.features import Observation, observation_eligible
from backend.app.forecast.models import (
    MODEL_BOOSTING,
    MODEL_RIDGE,
    DirectForecastModel,
    fit_and_select_for_horizon,
)
from backend.app.forecast.policy import load_forecast_policy
from backend.app.forecast.training_data import (
    DEFAULT_HORIZONS,
    TrainingExample,
    build_training_examples,
)
from backend.app.forecast.ttc import TTC_MAX_HORIZON_H, project_ttc

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SYNTHETIC_DIR = REPO_ROOT / "sim" / "data"
DEFAULT_JSON_OUT = REPO_ROOT / "docs" / "evidence" / "s17_model_results.json"
DEFAULT_MD_OUT = REPO_ROOT / "docs" / "evidence" / "s17-model-results.md"

TRAIN_SEED = 101
TEST_SEED = 202
TTC_STRIDE = 12
CRITICAL_DEFAULT = 25.0


@dataclass
class FarmDataset:
    farm_id: str
    scenario: str
    seed: int
    run_id: str
    provenance: str
    observations: list[Observation]
    watering_completed: list[float] = field(default_factory=list)
    watering_intervals: list[tuple[float, float]] = field(default_factory=list)
    rain_intervals: list[tuple[float, float]] = field(default_factory=list)
    m_min: float = 15.0

    @property
    def exclusion_intervals(self) -> list[tuple[float, float]]:
        return [*self.watering_intervals, *self.rain_intervals]


def _float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _parse_ts(value: str) -> float:
    text = value.strip().replace("Z", "+00:00")
    return datetime.fromisoformat(text).astimezone(UTC).timestamp()


def load_dataset(csv_path: Path, metadata_path: Path) -> dict[str, FarmDataset]:
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    provenance = str(metadata.get("provenance", "UNKNOWN")).upper()
    if provenance != "SYNTHETIC":
        raise ValueError(f"Expected a SYNTHETIC dataset, got {provenance}: {csv_path}")
    scenario = str((metadata.get("scenarios") or ["unknown"])[0])
    seed = int((metadata.get("seeds") or [0])[0])
    run_id = str(metadata.get("simulation_run_id") or csv_path.stem)
    farm_params = metadata.get("active_model_parameters", {}).get("farms", {})
    by_farm: dict[str, list[dict[str, str]]] = defaultdict(list)
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            by_farm[row["farm_id"]].append(row)

    datasets: dict[str, FarmDataset] = {}
    for farm_id, rows in by_farm.items():
        observations: list[Observation] = []
        watering_completed: list[float] = []
        watering_intervals: list[tuple[float, float]] = []
        rain_intervals: list[tuple[float, float]] = []
        previous_ts: float | None = None
        for row in rows:
            ts = _parse_ts(row["timestamp"])
            quality_state = str(row.get("quality_state") or "missing")
            faults = str(row.get("simulated_faults") or "").strip()
            raw_value = _float_or_none(row.get("soil_moisture_pct"))
            eligible = (
                quality_state == "valid"
                and not faults
                and raw_value is not None
                and 0.0 <= raw_value <= 100.0
            )
            quality = quality_state
            if faults:
                quality = "fault_excluded"
            observation = Observation(
                ts=ts,
                soil_moisture_pct=raw_value if eligible else None,
                quality=quality if eligible else quality,
                calibrated=True,
                air_temperature_c=_float_or_none(row.get("air_temperature_c")),
                humidity_pct=_float_or_none(row.get("humidity_pct")),
                soil_temperature_c=_float_or_none(row.get("soil_temperature_c")),
                rainfall_mm_per_hour=_float_or_none(row.get("rainfall_mm_per_hour")),
                irrigation_on=str(row.get("irrigation_state") or "").lower() == "on",
                rain_probability_pct=None,
            )
            observations.append(observation)
            irrigation_volume = _float_or_none(row.get("irrigation_volume_l")) or 0.0
            watering = observation.irrigation_on or irrigation_volume > 0.0
            rainfall = (observation.rainfall_mm_per_hour or 0.0) > 0.0
            if previous_ts is not None:
                if watering:
                    watering_intervals.append((previous_ts, ts))
                if rainfall:
                    rain_intervals.append((previous_ts, ts))
            if watering:
                watering_completed.append(ts)
            previous_ts = ts
        m_min = float(farm_params.get(farm_id, {}).get("soil", {}).get("m_min", 15.0))
        datasets[farm_id] = FarmDataset(
            farm_id=farm_id,
            scenario=scenario,
            seed=seed,
            run_id=run_id,
            provenance=provenance,
            observations=observations,
            watering_completed=sorted(watering_completed),
            watering_intervals=watering_intervals,
            rain_intervals=rain_intervals,
            m_min=m_min,
        )
    return datasets


def _examples_for(dataset: FarmDataset) -> list[TrainingExample]:
    return build_training_examples(
        dataset.observations,
        watering_completed_timestamps=dataset.watering_completed,
        exclude_intervals=dataset.exclusion_intervals,
        farm_id=dataset.farm_id,
        include_rain=False,
    )


def _summarize_predictions(
    y_true: list[float],
    predictions: list[float | None],
    *,
    farm_id: str,
    horizon_s: int,
    model_name: str,
    version: str | None,
    provenance: str,
    interval_start: float | None,
    interval_end: float | None,
) -> tuple[dict[str, Any], dict[str, float]]:
    valid_pairs = [
        (float(actual), float(predicted))
        for actual, predicted in zip(y_true, predictions, strict=False)
        if predicted is not None and math.isfinite(float(predicted))
    ]
    y_valid = [item[0] for item in valid_pairs]
    p_valid = [item[1] for item in valid_pairs]
    persistence = [float(item) for item in y_valid]  # placeholder, replaced below
    del persistence
    metrics_payload = {
        "farm_id": farm_id,
        "horizon_s": horizon_s,
        "horizon_minutes": horizon_s / 60.0,
        "model_name": model_name,
        "model_version": version,
        "provenance": provenance,
        "sample_count": len(valid_pairs),
        "mae": mean_absolute_error(y_valid, p_valid),
        "r2": r_squared(y_valid, p_valid),
        "interval_start": interval_start,
        "interval_end": interval_end,
    }
    sums = {
        "n": float(len(valid_pairs)),
        "sum_abs": float(sum(abs(actual - predicted) for actual, predicted in valid_pairs)),
        "sum_y": float(sum(y_valid)),
        "sum_y2": float(sum(item * item for item in y_valid)),
        "sse": float(sum((actual - predicted) ** 2 for actual, predicted in valid_pairs)),
    }
    return metrics_payload, sums


def _metric_block(
    examples: list[TrainingExample],
    horizon_s: int,
    model: DirectForecastModel | None,
    *,
    provenance: str,
) -> tuple[dict[str, Any], dict[str, float], dict[str, Any], dict[str, float]]:
    usable = [item for item in examples if item.target(horizon_s) is not None]
    y_true = [float(item.target(horizon_s)) for item in usable]  # type: ignore[arg-type]
    persistence = [float(item.current_moisture) for item in usable]
    predictions = (
        [model.predict_raw(item.features) for item in usable]
        if model is not None
        else [None for _ in usable]
    )
    interval_start = usable[0].ts if usable else None
    interval_end = usable[-1].ts if usable else None
    model_metrics, model_sums = _summarize_predictions(
        y_true,
        predictions,
        farm_id=model.farm_id if model else "",
        horizon_s=horizon_s,
        model_name=model.kind if model else "none",
        version=model.version if model else None,
        provenance=provenance,
        interval_start=interval_start,
        interval_end=interval_end,
    )
    persistence_metrics, persistence_sums = _summarize_predictions(
        y_true,
        persistence,
        farm_id=model.farm_id if model else "",
        horizon_s=horizon_s,
        model_name="persistence",
        version="baseline",
        provenance=provenance,
        interval_start=interval_start,
        interval_end=interval_end,
    )
    model_mae = model_metrics["mae"]
    persistence_mae = persistence_metrics["mae"]
    model_metrics["persistence_baseline"] = {
        "sample_count": persistence_metrics["sample_count"],
        "mae": persistence_mae,
        "r2": persistence_metrics["r2"],
    }
    model_metrics["beats_persistence"] = (
        None if model_mae is None or persistence_mae is None else bool(model_mae < persistence_mae)
    )
    return model_metrics, model_sums, persistence_metrics, persistence_sums


def _aggregate(sums_list: list[dict[str, float]]) -> dict[str, Any]:
    n = sum(item["n"] for item in sums_list)
    sum_abs = sum(item["sum_abs"] for item in sums_list)
    sum_y = sum(item["sum_y"] for item in sums_list)
    sum_y2 = sum(item["sum_y2"] for item in sums_list)
    sse = sum(item["sse"] for item in sums_list)
    if n <= 0:
        return {"sample_count": 0, "mae": None, "r2": None}
    mae = sum_abs / n
    mean_y = sum_y / n
    sst = sum_y2 - n * mean_y * mean_y
    r2 = None if n < 2 or sst <= 1e-12 else 1.0 - sse / sst
    return {"sample_count": int(n), "mae": mae, "r2": r2}


def _evaluate_ttc(dataset: FarmDataset, critical: float) -> dict[str, Any]:
    observations = dataset.observations
    valid = [item for item in observations if observation_eligible(item)]
    if len(valid) < 4:
        return {
            "sample_count": 0,
            "mae_hours": None,
            "unavailable_count": 0,
            "beyond_horizon_count": 0,
            "no_crossing_ground_truth": 0,
        }
    timestamps = [item.ts for item in observations]
    errors: list[float] = []
    unavailable = 0
    beyond = 0
    no_truth = 0
    considered = 0
    for index in range(0, len(valid), TTC_STRIDE):
        point = valid[index]
        current = float(point.soil_moisture_pct)  # type: ignore[arg-type]
        if current <= critical:
            continue
        crossing_ts = None
        for future in valid[index + 1 :]:
            if future.ts - point.ts > TTC_MAX_HORIZON_H * 3600.0:
                break
            future_value = float(future.soil_moisture_pct)  # type: ignore[arg-type]
            if future_value <= critical:
                crossing_ts = future.ts
                break
        if crossing_ts is None:
            no_truth += 1
            continue
        considered += 1
        import bisect

        left = bisect.bisect_left(timestamps, point.ts - 2 * 3600.0)
        right = bisect.bisect_right(timestamps, point.ts)
        window = observations[left:right]
        fit = fit_exponential_decay(
            dataset.farm_id,
            window,
            end_ts=point.ts,
            m_min=dataset.m_min,
            exclude_intervals=dataset.exclusion_intervals,
        )
        if not fit.valid or current <= dataset.m_min:
            unavailable += 1
            continue
        result = project_ttc(
            current_moisture=current,
            critical_threshold=critical,
            m_min=dataset.m_min,
            k_per_hour=float(fit.k_per_hour),  # type: ignore[arg-type]
            model_source="exponential_decay",
        )
        if result.status == "beyond_horizon":
            beyond += 1
            continue
        if not result.available or result.hours is None:
            unavailable += 1
            continue
        actual_hours = (crossing_ts - point.ts) / 3600.0
        errors.append(abs(result.hours - actual_hours))
    return {
        "sample_count": considered,
        "mae_hours": sum(errors) / len(errors) if errors else None,
        "evaluated_predictions": len(errors),
        "unavailable_count": unavailable,
        "beyond_horizon_count": beyond,
        "no_crossing_ground_truth": no_truth,
    }


def run_evaluation(
    *,
    synthetic_dir: Path | str = DEFAULT_SYNTHETIC_DIR,
    json_out: Path | str | None = DEFAULT_JSON_OUT,
    markdown_out: Path | str | None = DEFAULT_MD_OUT,
) -> dict[str, Any]:
    directory = Path(synthetic_dir)
    metadata_files = sorted(directory.glob("synthetic_*.metadata.json"))
    grouped: dict[int, dict[str, dict[str, FarmDataset]]] = defaultdict(lambda: defaultdict(dict))
    for metadata_path in metadata_files:
        csv_name = metadata_path.name.replace(".metadata.json", ".csv")
        csv_path = directory / csv_name
        if not csv_path.is_file():
            continue
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        seed = int((metadata.get("seeds") or [0])[0])
        scenario = str((metadata.get("scenarios") or ["unknown"])[0])
        datasets = load_dataset(csv_path, metadata_path)
        for farm_id, dataset in datasets.items():
            grouped[seed][scenario][farm_id] = dataset

    if TRAIN_SEED not in grouped or TEST_SEED not in grouped:
        raise RuntimeError(
            f"Expected seeds {TRAIN_SEED} and {TEST_SEED} in {directory}. Found: {sorted(grouped)}"
        )
    train_scenarios = grouped[TRAIN_SEED]
    test_scenarios = grouped[TEST_SEED]
    shared_scenarios = sorted(set(train_scenarios) & set(test_scenarios))
    if not shared_scenarios:
        raise RuntimeError("No scenario exists in both the train and test seed.")

    pack_policy = load_forecast_policy("irrigation")
    results: list[dict[str, Any]] = []
    ttc_results: list[dict[str, Any]] = []
    aggregate: dict[str, dict[str, list[dict[str, float]]]] = {
        "model": {str(h): [] for h in DEFAULT_HORIZONS},
        "persistence": {str(h): [] for h in DEFAULT_HORIZONS},
    }
    run_pairs: list[dict[str, Any]] = []

    for scenario in shared_scenarios:
        for farm_id in sorted(set(train_scenarios[scenario]) & set(test_scenarios[scenario])):
            train_dataset = train_scenarios[scenario][farm_id]
            test_dataset = test_scenarios[scenario][farm_id]
            if train_dataset.run_id == test_dataset.run_id:
                raise RuntimeError("Training and test runs must not overlap.")
            run_pairs.append(
                {
                    "scenario": scenario,
                    "farm_id": farm_id,
                    "train_run_id": train_dataset.run_id,
                    "test_run_id": test_dataset.run_id,
                }
            )
            consumer = pack_policy.consumer(farm_id)
            critical = (
                float(consumer.critical)
                if consumer is not None and consumer.critical is not None
                else CRITICAL_DEFAULT
            )
            train_examples = _examples_for(train_dataset)
            test_examples = _examples_for(test_dataset)
            fit_train, validation, _boundary = chronological_split_examples(
                train_examples,
                max_horizon_s=max(DEFAULT_HORIZONS),
                fraction=0.8,
            )
            for horizon in DEFAULT_HORIZONS:
                selection = fit_and_select_for_horizon(
                    farm_id=farm_id,
                    train_examples=fit_train,
                    validation_examples=validation,
                    horizon_s=horizon,
                    version="eval-v1",
                    trained_at=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                    provenance="SYNTHETIC",
                    include_rain=False,
                    allow_boosting=True,
                )
                selected_name = selection["selected_model"]
                model: DirectForecastModel | None = None
                if selected_name == MODEL_BOOSTING:
                    model = selection["boosting"]
                elif selected_name == MODEL_RIDGE:
                    model = selection["ridge"]
                model_metrics, model_sums, persistence_metrics, persistence_sums = _metric_block(
                    test_examples,
                    horizon,
                    model,
                    provenance="SYNTHETIC",
                )
                model_metrics["farm_id"] = farm_id
                model_metrics["scenario"] = scenario
                model_metrics["selected_by_validation"] = selected_name
                model_metrics["selection_reason"] = selection["selection_reason"]
                model_metrics["validation_metrics"] = selection["validation_metrics"]
                model_metrics["training_run_id"] = train_dataset.run_id
                model_metrics["test_run_id"] = test_dataset.run_id
                results.append(model_metrics)
                persistence_metrics["scenario"] = scenario
                persistence_metrics["horizon_minutes"] = horizon / 60.0
                persistence_metrics["test_run_id"] = test_dataset.run_id
                if model is not None:
                    aggregate["model"][str(horizon)].append(model_sums)
                    aggregate["persistence"][str(horizon)].append(persistence_sums)
            ttc = _evaluate_ttc(test_dataset, critical)
            ttc["scenario"] = scenario
            ttc["farm_id"] = farm_id
            ttc["critical_threshold"] = critical
            ttc["test_run_id"] = test_dataset.run_id
            ttc_results.append(ttc)

    aggregate_summary: dict[str, Any] = {}
    for horizon in DEFAULT_HORIZONS:
        model_agg = _aggregate(aggregate["model"][str(horizon)])
        persistence_agg = _aggregate(aggregate["persistence"][str(horizon)])
        beats = None
        if model_agg["mae"] is not None and persistence_agg["mae"] is not None:
            beats = model_agg["mae"] < persistence_agg["mae"]
        aggregate_summary[str(horizon)] = {
            "horizon_minutes": horizon / 60.0,
            "model": model_agg,
            "persistence": persistence_agg,
            "best_eligible_model_beats_persistence": beats,
        }

    payload = {
        "schema_version": "1.0.0",
        "forecast_version": FORECAST_VERSION,
        "provenance": "SYNTHETIC",
        "train_seed": TRAIN_SEED,
        "test_seed": TEST_SEED,
        "run_pairs": run_pairs,
        "aggregate": aggregate_summary,
        "per_farm_results": results,
        "ttc": ttc_results,
        "limits": [
            "All evaluation rows come from the S-13 simulator via the S-16 synthetic datasets.",
            "Synthetic validation is not real-world forecasting accuracy.",
            "No real H-11 observations were available for a separate real-data evaluation.",
        ],
    }
    if json_out is not None:
        path = Path(json_out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if markdown_out is not None:
        path = Path(markdown_out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_render_markdown(payload), encoding="utf-8")
    return payload


def _fmt(value: float | None, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    return f"{value:.{digits}f}"


def _render_markdown(payload: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# S-17 Model Results (Forecaster v1)")
    lines.append("")
    lines.append(
        "This report contains actual metrics from `python -m "
        "backend.app.forecast.synthetic_eval` on the S-16 synthetic datasets."
    )
    lines.append(
        "These results are synthetic validation only. They are not real-world forecasting accuracy."
    )
    lines.append("")
    lines.append("## Provenance and splits")
    lines.append("")
    lines.append(f"- Training seed: `{payload['train_seed']}`")
    lines.append(f"- Held-out test seed: `{payload['test_seed']}`")
    lines.append("- No simulation run appears in both training and test sets.")
    lines.append("- Chronological 80/20 validation split with a 60-minute purge gap.")
    lines.append("- Persistence baseline: prediction = current calibrated moisture.")
    lines.append("")
    lines.append("## Aggregate held-out comparison")
    lines.append("")
    lines.append(
        "| Horizon | Model MAE | Model R² | Persistence MAE | Persistence R² | "
        "Samples | Beats persistence |"
    )
    lines.append("|---|---|---|---|---|---|---|")
    for item in payload["aggregate"].values():
        model = item["model"]
        persistence = item["persistence"]
        lines.append(
            f"| {item['horizon_minutes']:.0f} min | {_fmt(model['mae'])} | "
            f"{_fmt(model['r2'])} | {_fmt(persistence['mae'])} | "
            f"{_fmt(persistence['r2'])} | {model['sample_count']} | "
            f"{item['best_eligible_model_beats_persistence']} |"
        )
    lines.append("")
    lines.append("## Per-farm held-out results")
    lines.append("")
    lines.append(
        "| Scenario | Farm | Horizon | Selected model | MAE | R² | "
        "Samples | Persistence MAE | Persistence R² | Beats persistence |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for row in payload["per_farm_results"]:
        baseline = row.get("persistence_baseline") or {}
        lines.append(
            f"| {row.get('scenario')} | {row.get('farm_id')} | "
            f"{row.get('horizon_minutes', 0):.0f} min | "
            f"{row.get('model_name')} | {_fmt(row.get('mae'))} | "
            f"{_fmt(row.get('r2'))} | {row.get('sample_count')} | "
            f"{_fmt(baseline.get('mae'))} | {_fmt(baseline.get('r2'))} | "
            f"{row.get('beats_persistence')} |"
        )
    lines.append("")
    lines.append("## Time-to-critical evaluation")
    lines.append("")
    lines.append(
        "| Scenario | Farm | Critical | Ground-truth cases | Predicted cases | "
        "TTC MAE (h) | Unavailable | Beyond horizon |"
    )
    lines.append("|---|---|---|---|---|---|---|---|")
    for row in payload["ttc"]:
        lines.append(
            f"| {row['scenario']} | {row['farm_id']} | {row['critical_threshold']:.1f} | "
            f"{row['sample_count']} | {row.get('evaluated_predictions', 0)} | "
            f"{_fmt(row.get('mae_hours'), 3)} | {row['unavailable_count']} | "
            f"{row['beyond_horizon_count']} |"
        )
    lines.append("")
    lines.append("## Limits")
    lines.append("")
    for item in payload["limits"]:
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate S-17 on synthetic datasets.")
    parser.add_argument("--synthetic-dir", default=str(DEFAULT_SYNTHETIC_DIR))
    parser.add_argument("--json-out", default=str(DEFAULT_JSON_OUT))
    parser.add_argument("--markdown-out", default=str(DEFAULT_MD_OUT))
    args = parser.parse_args(argv)
    payload = run_evaluation(
        synthetic_dir=args.synthetic_dir,
        json_out=args.json_out,
        markdown_out=args.markdown_out,
    )
    print(json.dumps(payload["aggregate"], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
