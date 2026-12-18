"""Matplotlib chart generation from stored benchmark results."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from sim.bench.policies import POLICIES, POLICY_LABELS  # noqa: E402
from sim.bench.storage import EVIDENCE_DIR, atomic_write_json  # noqa: E402

COLORS = ["#4C78A8", "#F58518", "#54A24B", "#E45756"]


def _footer(fig: Any, record: dict[str, Any], note: str) -> None:
    config = record.get("config") or {}
    fig.text(
        0.01,
        0.01,
        (
            f"Experiment: {record.get('experiment_id')} | config {record.get('config_version')} | "
            f"seeds: {config.get('seeds')} | scenarios: {len(config.get('scenarios') or [])} | "
            f"provenance: SIMULATED | {note}"
        ),
        fontsize=7,
        color="#555555",
    )


def _save(fig: Any, path: Path, source_data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    atomic_write_json(path.with_suffix(".json"), source_data)


def _overall_map(record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["policy"]: item for item in (record.get("aggregates") or {}).get("overall", [])}


def _simple_bar_chart(
    record: dict[str, Any],
    *,
    output_dir: Path,
    filename: str,
    metric_path: tuple[str, ...],
    title: str,
    ylabel: str,
    unit_scale: float = 1.0,
    note: str = "",
) -> dict[str, Any]:
    overall = _overall_map(record)
    labels: list[str] = []
    means: list[float | None] = []
    stds: list[float] = []
    ns: list[int] = []
    unavailable: list[str] = []
    source_rows: list[dict[str, Any]] = []
    for policy in POLICIES:
        item = overall.get(policy, {})
        node: Any = item
        for key in metric_path:
            node = (node or {}).get(key) if isinstance(node, dict) else None
        mean = node.get("mean") if isinstance(node, dict) else None
        std = node.get("std") if isinstance(node, dict) else None
        n = node.get("n") if isinstance(node, dict) else 0
        labels.append(POLICY_LABELS[policy])
        if mean is None:
            means.append(None)
            stds.append(0.0)
            unavailable.append(policy)
        else:
            means.append(float(mean) * unit_scale)
            stds.append(float(std or 0.0) * unit_scale)
        ns.append(int(n or 0))
        source_rows.append(
            {
                "policy": policy,
                "policy_label": POLICY_LABELS[policy],
                "mean": None if mean is None else float(mean) * unit_scale,
                "std": None if mean is None else float(std or 0.0) * unit_scale,
                "n": int(n or 0),
                "available": mean is not None,
            }
        )
    fig, ax = plt.subplots(figsize=(9, 5.2))
    xs = list(range(len(labels)))
    for index, value in enumerate(means):
        if value is None:
            ax.bar(
                xs[index],
                0,
                color=COLORS[index % len(COLORS)],
                alpha=0.25,
                hatch="//",
            )
            ax.text(
                xs[index],
                0.02,
                "N/A\n(unavailable)",
                ha="center",
                va="bottom",
                fontsize=8,
                color="#880000",
            )
        else:
            ax.bar(
                xs[index],
                value,
                yerr=stds[index],
                capsize=5,
                color=COLORS[index % len(COLORS)],
                alpha=0.9,
            )
    ax.set_xticks(xs)
    ax.set_xticklabels(labels)
    ax.set_title(title, fontsize=12, fontweight="bold")
    ax.set_ylabel(ylabel)
    ax.grid(axis="y", alpha=0.25)
    ax.set_axisbelow(True)
    for index, n in enumerate(ns):
        if means[index] is None:
            continue
        ax.text(
            xs[index],
            0,
            f" n={n}",
            ha="center",
            va="bottom",
            fontsize=7,
            color="#333333",
            transform=ax.get_xaxis_transform(),
        )
    _footer(fig, record, note)
    path = output_dir / filename
    source = {
        "chart": filename,
        "title": title,
        "ylabel": ylabel,
        "unit_scale": unit_scale,
        "experiment_id": record.get("experiment_id"),
        "config_version": record.get("config_version"),
        "seed_count": len((record.get("config") or {}).get("seeds") or []),
        "provenance": "SIMULATED",
        "error_bars": "population standard deviation across seeds",
        "rows": source_rows,
        "unavailable_policies": unavailable,
        "note": note,
    }
    _save(fig, path, source)
    return {"path": str(path), "source": str(path.with_suffix(".json")), "data": source}


def _prediction_chart(record: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    overall = _overall_map(record)
    sam = overall.get("samanvay", {})
    horizons = (("1800", "30-minute forecast"), ("3600", "60-minute forecast"))
    rows = []
    for key, label in horizons:
        item = ((sam.get("prediction_error") or {}).get("horizons_s") or {}).get(key, {})
        rows.append(
            {
                "horizon_s": int(key),
                "label": label,
                "mae": item.get("mae"),
                "std": item.get("std"),
                "n_seeds": item.get("n_seeds", 0),
                "matched_samples": item.get("matched_samples", 0),
                "unmatched_samples": item.get("unmatched_samples", 0),
                "available": bool(item.get("available")),
            }
        )
    fig, ax = plt.subplots(figsize=(8, 5.2))
    xs = list(range(len(rows)))
    values = [row["mae"] if row["mae"] is not None else 0 for row in rows]
    errors = [row["std"] if row["std"] is not None else 0 for row in rows]
    ax.bar(
        xs,
        values,
        yerr=errors,
        capsize=6,
        color=[COLORS[2], COLORS[3]],
        alpha=0.9,
    )
    for index, row in enumerate(rows):
        if row["mae"] is None:
            ax.text(index, 0.02, "N/A", ha="center", va="bottom", color="#880000")
        else:
            ax.text(
                index,
                row["mae"],
                (
                    f" MAE {row['mae']:.3f} pp\n"
                    f"matched={row['matched_samples']}\n"
                    f"unmatched={row['unmatched_samples']}"
                ),
                ha="center",
                va="bottom",
                fontsize=8,
            )
    ax.set_xticks(xs)
    ax.set_xticklabels([row["label"] for row in rows])
    ax.set_ylabel("Mean absolute error (percentage points)")
    ax.set_title("S-17 prediction error by horizon — Samanvay only", fontweight="bold")
    ax.grid(axis="y", alpha=0.25)
    ax.text(
        0.5,
        0.88,
        "Fixed Timer, Equal Split and Threshold Only have no forecast model: N/A by design.",
        ha="center",
        transform=ax.transAxes,
        fontsize=8,
        color="#555555",
    )
    _footer(
        fig,
        record,
        (
            "Prediction error: S-17 exponential fallback within Samanvay runs; "
            "error bars are seed spread"
        ),
    )
    path = output_dir / "05-prediction-error-by-horizon.png"
    source = {
        "chart": path.name,
        "experiment_id": record.get("experiment_id"),
        "provenance": "SIMULATED",
        "model": "s17_exponential_decay",
        "version": "s17-benchmark-1.0.0",
        "metric": "MAE percentage points",
        "baseline_note": "BASELINE_POLICY_NO_FORECAST_MODEL",
        "rows": rows,
    }
    _save(fig, path, source)
    return {"path": str(path), "source": str(path.with_suffix(".json")), "data": source}


def _scenario_chart(record: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    rows = (record.get("aggregates") or {}).get("by_scenario_policy", [])
    scenarios = [str(item) for item in (record.get("config") or {}).get("scenarios", [])]
    panels = [
        ("water_used_l", "mean", "Water used (L)"),
        ("crop_stress_hours", "mean", "Crop-stress (farm-hours)"),
        ("jain_fairness", "mean", "Jain fairness (0-1)"),
        ("response_time_to_critical", "mean", "Mean response time (s)"),
    ]
    fig, axes = plt.subplots(2, 2, figsize=(14, 9))
    source_data: dict[str, Any] = {
        "chart": "06-scenario-policy-comparison.png",
        "experiment_id": record.get("experiment_id"),
        "provenance": "SIMULATED",
        "metric": "mean across seeds with population standard deviation error bars",
        "panels": [],
    }
    width = 0.2
    for ax, (metric, stat, ylabel) in zip(axes.flatten(), panels, strict=False):
        lookup = {(item["scenario"], item["policy"]): item.get(metric, {}) for item in rows}
        panel_rows: list[dict[str, Any]] = []
        panel_max = max(
            [
                float(lookup.get((scenario, policy), {}).get(stat) or 0.0)
                for scenario in scenarios
                for policy in POLICIES
            ]
            or [1.0]
        )
        for p_index, policy in enumerate(POLICIES):
            xs: list[int] = []
            means: list[float] = []
            errors: list[float] = []
            missing_xs: list[float] = []
            for s_index, scenario in enumerate(scenarios):
                item = lookup.get((scenario, policy), {})
                mean = item.get(stat) if isinstance(item, dict) else None
                std = item.get("std") if isinstance(item, dict) else None
                x = s_index + (p_index - 1.5) * width
                xs.append(x)
                if mean is None:
                    means.append(panel_max * 0.035)
                    errors.append(0.0)
                    missing_xs.append(x)
                else:
                    means.append(float(mean))
                    errors.append(float(std) if std is not None else 0.0)
                panel_rows.append(
                    {
                        "scenario": scenario,
                        "policy": policy,
                        "mean": mean,
                        "std": std,
                        "n": item.get("n", 0) if isinstance(item, dict) else 0,
                    }
                )
            ax.bar(
                xs,
                means,
                width=width,
                yerr=errors,
                capsize=2.5,
                label=POLICY_LABELS[policy],
                color=COLORS[p_index % len(COLORS)],
                alpha=0.9,
            )
            for mx in missing_xs:
                ax.bar(
                    mx,
                    panel_max * 0.035,
                    width=width,
                    color="#BBBBBB",
                    hatch="///",
                    edgecolor="#8A0000",
                    alpha=0.6,
                )
                ax.text(
                    mx,
                    panel_max * 0.045,
                    "N/A",
                    ha="center",
                    va="bottom",
                    fontsize=5.5,
                    rotation=90,
                    color="#8A0000",
                )
        ax.set_xticks(list(range(len(scenarios))))
        ax.set_xticklabels(scenarios, rotation=20, ha="right", fontsize=8)
        ax.set_title(ylabel, fontsize=10, fontweight="bold")
        ax.set_ylabel(ylabel)
        ax.grid(axis="y", alpha=0.25)
        ax.set_axisbelow(True)
        source_data["panels"].append({"metric": metric, "ylabel": ylabel, "rows": panel_rows})
    handles, labels = axes.flatten()[0].get_legend_handles_labels()
    fig.suptitle(
        "Scenario-by-policy comparison summary (SIMULATED, paired seeds)",
        fontsize=13,
        fontweight="bold",
        y=0.995,
    )
    fig.legend(
        handles,
        labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 0.955),
        ncol=4,
        frameon=False,
    )
    fig.tight_layout(rect=(0, 0.03, 1, 0.91))
    _footer(
        fig,
        record,
        (
            "Hatched small bars marked N/A denote unavailable values; "
            "see JSON source for exact availability"
        ),
    )
    path = output_dir / "06-scenario-policy-comparison.png"
    _save(fig, path, source_data)
    return {"path": str(path), "source": str(path.with_suffix(".json")), "data": source_data}


def generate_charts(
    record: dict[str, Any], output_dir: Path | str = EVIDENCE_DIR
) -> dict[str, Any]:
    """Generate the six required PNGs and matching JSON source data."""
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    charts: list[dict[str, Any]] = []
    charts.append(
        _simple_bar_chart(
            record,
            output_dir=target,
            filename="01-total-water-used-by-policy.png",
            metric_path=("water_used_l",),
            title="Total water used by policy",
            ylabel="Delivered water (litres)",
            note="Actual delivered farm litres; requested/dispatched totals are in benchmark JSON",
        )
    )
    charts.append(
        _simple_bar_chart(
            record,
            output_dir=target,
            filename="02-crop-stress-hours-by-policy.png",
            metric_path=("crop_stress_hours",),
            title="Crop-stress hours by policy",
            ylabel="Crop-stress (farm-hours, below critical or wilt)",
            note="Time-weighted ground-truth moisture integration",
        )
    )
    charts.append(
        _simple_bar_chart(
            record,
            output_dir=target,
            filename="03-jain-fairness-by-policy.png",
            metric_path=("jain_fairness",),
            title="Jain fairness index by policy",
            ylabel="Jain index (0-1, higher = more equal service ratios)",
            note="Demand-normalized service ratios; undefined runs excluded and reported",
        )
    )
    charts.append(
        _simple_bar_chart(
            record,
            output_dir=target,
            filename="04-response-time-to-critical-by-policy.png",
            metric_path=("response_time_to_critical",),
            title="Response time to critical conditions by policy",
            ylabel="Mean response time (seconds) — responders only",
            note=(
                "Crossing is ground-truth; response is first confirmed pump start; "
                "NO_RESPONSE kept in JSON"
            ),
        )
    )
    charts.append(_prediction_chart(record, target))
    charts.append(_scenario_chart(record, target))
    return {
        "output_dir": str(target),
        "count": len(charts),
        "charts": charts,
    }
