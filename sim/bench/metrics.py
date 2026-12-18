"""S-21 benchmark metric definitions. Pure functions, no hidden state."""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

PROVENANCE = "SIMULATED"


def aggregate_metric(values: Iterable[float | int | None]) -> dict[str, Any]:
    """Mean, population standard deviation, min, max and sample count."""
    clean = [
        float(value)
        for value in values
        if value is not None
        and not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
    ]
    if not clean:
        return {
            "available": False,
            "mean": None,
            "std": None,
            "min": None,
            "max": None,
            "n": 0,
        }
    return {
        "available": True,
        "mean": round(statistics.fmean(clean), 6),
        "std": round(statistics.pstdev(clean), 6),
        "min": round(min(clean), 6),
        "max": round(max(clean), 6),
        "n": len(clean),
    }


def crop_stress_hours(
    samples_by_farm: Mapping[str, Sequence[tuple[float, float]]],
    *,
    critical_pct: Mapping[str, float] | float,
    wilt_pct: Mapping[str, float] | float,
) -> dict[str, Any]:
    """Time-weighted stress integration over ground-truth samples.

    Each adjacent sample pair contributes its elapsed interval once. Stress time
    is counted when moisture is below critical OR below wilt, never twice when
    both are true.
    """
    farms: dict[str, dict[str, float]] = {}
    total_stress_s = 0.0
    total_critical_s = 0.0
    total_wilt_s = 0.0
    for farm_id, samples in samples_by_farm.items():
        ordered = sorted(samples, key=lambda item: item[0])
        crit = (
            float(critical_pct.get(farm_id, 25.0))
            if isinstance(critical_pct, Mapping)
            else float(critical_pct)
        )
        wilt = (
            float(wilt_pct.get(farm_id, 25.0)) if isinstance(wilt_pct, Mapping) else float(wilt_pct)
        )
        stress_s = 0.0
        below_crit_s = 0.0
        below_wilt_s = 0.0
        for index in range(len(ordered) - 1):
            ts, moisture = ordered[index]
            next_ts, _ = ordered[index + 1]
            dt = max(0.0, float(next_ts) - float(ts))
            if dt <= 0:
                continue
            below_c = float(moisture) < crit
            below_w = float(moisture) < wilt
            if below_c:
                below_crit_s += dt
            if below_w:
                below_wilt_s += dt
            if below_c or below_w:
                stress_s += dt
        farms[farm_id] = {
            "stress_hours": round(stress_s / 3600.0, 6),
            "below_critical_hours": round(below_crit_s / 3600.0, 6),
            "below_wilt_hours": round(below_wilt_s / 3600.0, 6),
        }
        total_stress_s += stress_s
        total_critical_s += below_crit_s
        total_wilt_s += below_wilt_s
    return {
        "available": True,
        "value": round(total_stress_s / 3600.0, 6),
        "unit": "farm-hours",
        "total_stress_farm_hours": round(total_stress_s / 3600.0, 6),
        "total_below_critical_hours": round(total_critical_s / 3600.0, 6),
        "total_below_wilt_hours": round(total_wilt_s / 3600.0, 6),
        "per_farm": farms,
        "integration": "time_weighted_ground_truth",
    }


def jain_fairness(service_ratios: Mapping[str, float | None]) -> dict[str, Any]:
    """Demand-normalized Jain fairness over farms with positive eligible demand.

    ``x_i = min(1, delivered_l / eligible_demand_l)``. Farms with zero eligible
    demand must be removed by the caller. All-zero ratios are undefined, never 0.
    """
    ratios: dict[str, float] = {}
    for farm_id, value in sorted(service_ratios.items()):
        if value is None:
            continue
        number = max(0.0, min(1.0, float(value)))
        if not math.isfinite(number):
            continue
        ratios[farm_id] = round(number, 6)
    n = len(ratios)
    base = {
        "unit": "index_0_to_1",
        "per_farm_service_ratio": ratios,
        "n_positive_demand": n,
        "formula": "J = (sum(x_i)^2) / (n * sum(x_i^2)); x_i = min(1, delivered/demand)",
        "caveat": "High fairness does not imply low crop stress or high efficiency.",
    }
    if n == 0:
        return {
            **base,
            "available": False,
            "value": None,
            "reason": "NO_FARMS_WITH_POSITIVE_DEMAND",
        }
    total = sum(ratios.values())
    squares = sum(value * value for value in ratios.values())
    if squares <= 0.0:
        return {
            **base,
            "available": False,
            "value": None,
            "reason": "ALL_SERVICE_RATIOS_ZERO",
        }
    return {
        **base,
        "available": True,
        "value": round((total * total) / (n * squares), 6),
        "reason": None,
    }


def response_time_stats(episodes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Summarize critical-crossing episodes, keeping NO_RESPONSE explicit."""
    eligible = [dict(item) for item in episodes]
    responded = [
        item
        for item in eligible
        if item.get("responded") and item.get("response_time_s") is not None
    ]
    values = [float(item["response_time_s"]) for item in responded]
    no_response = [item for item in eligible if not item.get("responded")]
    return {
        "available": bool(responded),
        "value": round(statistics.fmean(values), 6) if values else None,
        "unit": "seconds",
        "eligible_episodes": len(eligible),
        "responded_episodes": len(responded),
        "no_response_episodes": len(no_response),
        "coverage": (round(len(responded) / len(eligible), 6) if eligible else None),
        "mean_response_s": round(statistics.fmean(values), 6) if values else None,
        "mean_response_minutes": round(statistics.fmean(values) / 60.0, 6) if values else None,
        "std_response_s": round(statistics.pstdev(values), 6) if values else None,
        "min_response_s": round(min(values), 6) if values else None,
        "max_response_s": round(max(values), 6) if values else None,
        "reason": None if values else "NO_RESPONSE_EPISODES",
        "episodes": eligible,
        "response_basis": "first_confirmed_pump_start_after_ground_truth_crossing",
    }


def prediction_error_metrics(
    pairs_by_horizon: Mapping[int, Sequence[tuple[float, float]]],
    *,
    unmatched_by_horizon: Mapping[int, int] | None = None,
    model: str = "s17_exponential_decay",
    model_version: str = "1.0.0",
    provenance: str = "SIMULATED",
) -> dict[str, Any]:
    """MAE per horizon from matched (predicted, actual) pairs.

    Missing or unmatched forecasts are counted separately, never scored as zero.
    """
    horizons: dict[str, Any] = {}
    any_matched = False
    for horizon in sorted(pairs_by_horizon, key=int):
        pairs = [
            (float(pred), float(actual))
            for pred, actual in pairs_by_horizon[horizon]
            if pred is not None
            and actual is not None
            and math.isfinite(float(pred))
            and math.isfinite(float(actual))
        ]
        unmatched = int((unmatched_by_horizon or {}).get(horizon, 0))
        if not pairs:
            horizons[str(int(horizon))] = {
                "available": False,
                "mae": None,
                "unit": "percentage_points",
                "sample_count": 0,
                "matched_count": 0,
                "unmatched_count": unmatched,
                "sum_abs_error": 0.0,
                "reason": "NO_MATCHED_PREDICTIONS",
            }
            continue
        any_matched = True
        sum_abs = sum(abs(pred - actual) for pred, actual in pairs)
        horizons[str(int(horizon))] = {
            "available": True,
            "mae": round(sum_abs / len(pairs), 6),
            "unit": "percentage_points",
            "sample_count": len(pairs),
            "matched_count": len(pairs),
            "unmatched_count": unmatched,
            "sum_abs_error": round(sum_abs, 6),
            "reason": None,
        }
    return {
        "available": any_matched,
        "reason": None if any_matched else "NO_VALID_FORECAST_PREDICTIONS",
        "unit": "percentage_points",
        "model": model,
        "version": model_version,
        "provenance": provenance,
        "horizons_s": horizons,
    }


def aggregate_runs(
    runs: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Aggregate run records by scenario and policy using correct denominators."""
    grouped: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for run in runs:
        grouped.setdefault((str(run["scenario"]), str(run["policy"])), []).append(run)

    by_scenario_policy: list[dict[str, Any]] = []
    for (scenario, policy), items in sorted(grouped.items()):
        completed = [item for item in items if item.get("status") == "completed"]

        def metric(run: Mapping[str, Any], name: str) -> Any:
            return (run.get("metrics") or {}).get(name) or {}

        water = aggregate_metric(
            [
                metric(run, "water_used_l").get("total_l")
                for run in completed
                if metric(run, "water_used_l").get("available")
            ]
        )
        stress = aggregate_metric(
            [
                metric(run, "crop_stress").get("value")
                for run in completed
                if metric(run, "crop_stress").get("available")
            ]
        )
        fairness_values = [
            metric(run, "jain_fairness").get("value")
            for run in completed
            if metric(run, "jain_fairness").get("available")
        ]
        fairness = aggregate_metric(fairness_values)
        fairness["available_runs"] = len(fairness_values)
        fairness["undefined_runs"] = len(completed) - len(fairness_values)
        fairness["farms_positive_demand"] = [
            metric(run, "jain_fairness").get("n_positive_demand", 0) for run in completed
        ]
        response_runs = [
            metric(run, "response_time_to_critical")
            for run in completed
            if metric(run, "response_time_to_critical").get("available")
        ]
        response = aggregate_metric([item.get("mean_response_s") for item in response_runs])
        response["unit"] = "seconds"
        response["runs_with_response"] = len(response_runs)
        response["eligible_episodes"] = sum(
            int(metric(run, "response_time_to_critical").get("eligible_episodes") or 0)
            for run in completed
        )
        response["responded_episodes"] = sum(
            int(metric(run, "response_time_to_critical").get("responded_episodes") or 0)
            for run in completed
        )
        response["no_response_episodes"] = sum(
            int(metric(run, "response_time_to_critical").get("no_response_episodes") or 0)
            for run in completed
        )
        response["coverage"] = (
            round(response["responded_episodes"] / response["eligible_episodes"], 6)
            if response["eligible_episodes"]
            else None
        )
        response["response_time_s_pooled"] = (
            round(
                sum(
                    float(metric(run, "response_time_to_critical").get("mean_response_s") or 0)
                    * int(metric(run, "response_time_to_critical").get("responded_episodes") or 0)
                    for run in completed
                )
                / max(1, response["responded_episodes"]),
                6,
            )
            if response["responded_episodes"]
            else None
        )
        prediction_runs = [
            metric(run, "prediction_error")
            for run in completed
            if metric(run, "prediction_error").get("available")
        ]
        prediction: dict[str, Any] = {
            "available": bool(prediction_runs),
            "unit": "percentage_points",
            "runs_with_prediction": len(prediction_runs),
            "horizons_s": {},
        }
        if not prediction_runs:
            first = metric(completed[0], "prediction_error") if completed else {}
            prediction["reason"] = first.get("reason") or "NOT_AVAILABLE"
        for horizon in ("1800", "3600"):
            per_run = [
                item["horizons_s"][horizon]
                for item in prediction_runs
                if item.get("horizons_s", {}).get(horizon, {}).get("available")
            ]
            pooled_count = sum(int(item.get("matched_count") or 0) for item in per_run)
            pooled_sum = sum(float(item.get("sum_abs_error") or 0.0) for item in per_run)
            pooled_mae = round(pooled_sum / pooled_count, 6) if pooled_count else None
            values = [item["mae"] for item in per_run if item.get("mae") is not None]
            spread = aggregate_metric(values)
            prediction["horizons_s"][horizon] = {
                "available": bool(per_run),
                "mae": pooled_mae,
                "seed_mean_mae": spread["mean"],
                "std": spread["std"],
                "min": spread["min"],
                "max": spread["max"],
                "n_seeds": spread["n"],
                "matched_samples": pooled_count,
                "unmatched_samples": sum(int(item.get("unmatched_count") or 0) for item in per_run),
                "sum_abs_error": round(pooled_sum, 6),
                "horizon_minutes": int(horizon) // 60,
            }
        by_scenario_policy.append(
            {
                "scenario": scenario,
                "policy": policy,
                "run_count": len(items),
                "completed_count": len(completed),
                "failed_count": len(items) - len(completed),
                "water_used_l": {**water, "unit": "litres"},
                "crop_stress_hours": stress,
                "jain_fairness": fairness,
                "response_time_to_critical": response,
                "prediction_error": prediction,
            }
        )

    overall: list[dict[str, Any]] = []
    policies = sorted({str(run["policy"]) for run in runs})
    for policy in policies:
        items = [
            run for run in runs if str(run["policy"]) == policy and run.get("status") == "completed"
        ]

        def metric_all(run: Mapping[str, Any], name: str) -> Any:
            return (run.get("metrics") or {}).get(name) or {}

        water = aggregate_metric(
            [
                metric_all(run, "water_used_l").get("total_l")
                for run in items
                if metric_all(run, "water_used_l").get("available")
            ]
        )
        stress = aggregate_metric(
            [
                metric_all(run, "crop_stress").get("value")
                for run in items
                if metric_all(run, "crop_stress").get("available")
            ]
        )
        fairness = aggregate_metric(
            [
                metric_all(run, "jain_fairness").get("value")
                for run in items
                if metric_all(run, "jain_fairness").get("available")
            ]
        )
        response = aggregate_metric(
            [
                metric_all(run, "response_time_to_critical").get("mean_response_s")
                for run in items
                if metric_all(run, "response_time_to_critical").get("available")
            ]
        )
        response["unit"] = "seconds"
        response["eligible_episodes"] = sum(
            int(metric_all(run, "response_time_to_critical").get("eligible_episodes") or 0)
            for run in items
        )
        response["responded_episodes"] = sum(
            int(metric_all(run, "response_time_to_critical").get("responded_episodes") or 0)
            for run in items
        )
        response["no_response_episodes"] = sum(
            int(metric_all(run, "response_time_to_critical").get("no_response_episodes") or 0)
            for run in items
        )
        response["coverage"] = (
            round(response["responded_episodes"] / response["eligible_episodes"], 6)
            if response["eligible_episodes"]
            else None
        )
        prediction: dict[str, Any] = {
            "available": any(metric_all(run, "prediction_error").get("available") for run in items),
            "unit": "percentage_points",
            "horizons_s": {},
        }
        if not prediction["available"]:
            prediction["reason"] = (
                metric_all(items[0], "prediction_error").get("reason")
                if items
                else "NO_COMPLETED_RUNS"
            )
        for horizon in ("1800", "3600"):
            per_run = [
                metric_all(run, "prediction_error").get("horizons_s", {}).get(horizon, {})
                for run in items
                if metric_all(run, "prediction_error")
                .get("horizons_s", {})
                .get(horizon, {})
                .get("available")
            ]
            matched = sum(int(item.get("matched_count") or 0) for item in per_run)
            total = sum(float(item.get("sum_abs_error") or 0.0) for item in per_run)
            spread = aggregate_metric(
                [item.get("mae") for item in per_run if item.get("mae") is not None]
            )
            prediction["horizons_s"][horizon] = {
                "available": bool(per_run),
                "mae": round(total / matched, 6) if matched else None,
                "seed_mean_mae": spread["mean"],
                "std": spread["std"],
                "n_seeds": spread["n"],
                "matched_samples": matched,
                "unmatched_samples": sum(int(item.get("unmatched_count") or 0) for item in per_run),
                "sum_abs_error": round(total, 6),
                "horizon_minutes": int(horizon) // 60,
            }
        overall.append(
            {
                "policy": policy,
                "completed_count": len(items),
                "water_used_l": {**water, "unit": "litres"},
                "crop_stress_hours": stress,
                "jain_fairness": fairness,
                "response_time_to_critical": response,
                "prediction_error": prediction,
            }
        )
    return {"by_scenario_policy": by_scenario_policy, "overall": overall}
