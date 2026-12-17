"""S-16 reproducible drying-curve plots for docs/evidence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from sim.dataset import (  # noqa: E402
    REPO_ROOT,
    DatasetError,
    parse_seeds,
)
from sim.validation import (  # noqa: E402
    _find_real_csv_files,
    extract_drying_periods,
    load_real_datasets,
    load_synthetic_datasets,
)


def _periods_for_farm(
    datasets: list[tuple[Path, list[dict[str, Any]]]],
    *,
    farm_id: str,
    source: str,
    m_min: float,
    max_gap_s: float,
    min_duration_s: float,
    min_points: int,
) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
    output: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for _path, rows in datasets:
        farm_rows = [row for row in rows if row["farm_id"] == farm_id]
        if not farm_rows:
            continue
        periods = extract_drying_periods(
            farm_rows,
            source=source,
            m_min=m_min,
            max_gap_s=max_gap_s,
            min_duration_s=min_duration_s,
            min_points=min_points,
        )
        for period in periods:
            output.append((period, rows))
    return output


def _plot_segments(
    ax: plt.Axes,
    periods: list[dict[str, Any]],
    *,
    label: str,
    color: str | None = None,
    linestyle: str = "-",
    alpha: float = 0.9,
    show_legend: bool = True,
) -> None:
    first = True
    for period in periods:
        rows = period["rows"]
        start = float(rows[0]["time_s"])
        x = [(float(row["time_s"]) - start) / 3600.0 for row in rows]
        y = [float(row["soil_moisture_pct"]) for row in rows]
        ax.plot(
            x,
            y,
            label=label if first and show_legend else None,
            color=color,
            linestyle=linestyle,
            alpha=alpha,
            linewidth=1.4,
        )
        first = False


def _parameter_text(
    parameters: dict[str, Any], farm_id: str
) -> str:
    farm = parameters.get(farm_id, {})
    soil = farm.get("soil", {})
    sensor = farm.get("sensor", {})
    return (
        f"k={soil.get('k_per_hour', '—')} 1/h, "
        f"m_min={soil.get('m_min', '—')} %, "
        f"noise_sigma={sensor.get('noise_sigma_pct', '—')} %"
    )


def _load_model_parameters(synthetic_dir: Path, farm_id: str) -> dict[str, Any]:
    for path in sorted(synthetic_dir.glob("synthetic_*.metadata.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        farms = data.get("active_model_parameters", {}).get("farms", {})
        if farm_id in farms:
            return data.get("active_model_parameters", {})
    return {}


def _metadata_for_dataset(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {}
    scenario = rows[0].get("scenario") or "unknown"
    seed = rows[0].get("seed") or "unknown"
    return {"scenario": scenario, "seed": seed}


def plot_synthetic_multiseed(
    *,
    synthetic_dir: Path,
    output_dir: Path,
    farm_id: str,
    scenario: str,
    seeds: list[int],
    m_min: float,
    max_gap_s: float,
    min_duration_s: float,
    min_points: int,
) -> Path:
    datasets = load_synthetic_datasets(synthetic_dir, scenarios={scenario})
    if not datasets:
        raise DatasetError(
            f"No synthetic datasets found for scenario {scenario!r} in "
            f"{synthetic_dir}. Run `python -m sim.dataset generate` first."
        )
    fig, ax = plt.subplots(figsize=(10, 5.5))
    colors = ["#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e"]
    plotted = 0
    for index, seed in enumerate(seeds):
        seed_datasets = [
            (path, rows)
            for path, rows in datasets
            if rows and str(rows[0].get("seed")) == str(seed)
        ]
        if not seed_datasets:
            continue
        periods = _periods_for_farm(
            seed_datasets,
            farm_id=farm_id,
            source="synthetic",
            m_min=m_min,
            max_gap_s=max_gap_s,
            min_duration_s=min_duration_s,
            min_points=min_points,
        )
        if not periods:
            continue
        _plot_segments(
            ax,
            [period for period, _rows in periods],
            label=f"Synthetic seed {seed}",
            color=colors[index % len(colors)],
            alpha=0.85,
        )
        plotted += 1
    if plotted == 0:
        plt.close(fig)
        raise DatasetError(
            f"No valid synthetic drying periods found for {farm_id} in {scenario}."
        )
    ax.set_title(
        f"Synthetic drying curves — {farm_id}, scenario {scenario}, seeds {seeds}"
    )
    ax.set_xlabel("Elapsed time from drying-period start (hours)")
    ax.set_ylabel("Calibrated soil moisture (%)")
    ax.grid(True, alpha=0.25)
    ax.legend(loc="upper right", fontsize=8)
    params = _load_model_parameters(synthetic_dir, farm_id)
    ax.text(
        0.01,
        0.01,
        _parameter_text(params, farm_id),
        transform=ax.transAxes,
        fontsize=8,
        va="bottom",
        bbox={"facecolor": "white", "alpha": 0.8, "edgecolor": "none"},
    )
    fig.tight_layout()
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "s16_synthetic_drying_multiseed.png"
    fig.savefig(path, dpi=150, metadata={"Software": "Samanvay S-16"})
    plt.close(fig)
    return path


def plot_real_vs_simulated(
    *,
    synthetic_dir: Path,
    real_dirs: list[Path],
    output_dir: Path,
    farm_id: str,
    scenario: str,
    seeds: list[int],
    m_min: float,
    max_gap_s: float,
    min_duration_s: float,
    min_points: int,
) -> Path | None:
    real_files = _find_real_csv_files(real_dirs)
    if not real_files:
        return None
    real_datasets = load_real_datasets(real_dirs)
    real_periods = _periods_for_farm(
        real_datasets,
        farm_id=farm_id,
        source="real",
        m_min=m_min,
        max_gap_s=max_gap_s,
        min_duration_s=min_duration_s,
        min_points=min_points,
    )
    synthetic = load_synthetic_datasets(synthetic_dir, scenarios={scenario})
    seed_set = {str(item) for item in seeds}
    synthetic = [
        (path, rows)
        for path, rows in synthetic
        if rows and str(rows[0].get("seed")) in seed_set
    ]
    synthetic_periods = _periods_for_farm(
        synthetic,
        farm_id=farm_id,
        source="synthetic",
        m_min=m_min,
        max_gap_s=max_gap_s,
        min_duration_s=min_duration_s,
        min_points=min_points,
    )
    if not real_periods and not synthetic_periods:
        return None
    fig, ax = plt.subplots(figsize=(10, 5.5))
    if real_periods:
        _plot_segments(
            ax,
            [period for period, _rows in real_periods],
            label="Real H-11 calibrated observations",
            color="#111111",
            linestyle="-",
            alpha=0.9,
        )
    if synthetic_periods:
        _plot_segments(
            ax,
            [period for period, _rows in synthetic_periods],
            label="Synthetic S-13 observations",
            color="#1f77b4",
            linestyle="--",
            alpha=0.75,
        )
    ax.set_title(
        f"Real versus synthetic drying — {farm_id}, scenario {scenario}"
    )
    ax.set_xlabel("Elapsed time from drying-period start (hours)")
    ax.set_ylabel("Calibrated soil moisture (%)")
    ax.grid(True, alpha=0.25)
    ax.legend(loc="upper right", fontsize=8)
    params = _load_model_parameters(synthetic_dir, farm_id)
    ax.text(
        0.01,
        0.01,
        _parameter_text(params, farm_id),
        transform=ax.transAxes,
        fontsize=8,
        va="bottom",
        bbox={"facecolor": "white", "alpha": 0.8, "edgecolor": "none"},
    )
    fig.tight_layout()
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "s16_real_vs_simulated_drying.png"
    fig.savefig(path, dpi=150, metadata={"Software": "Samanvay S-16"})
    plt.close(fig)
    return path


def plot_generation_summary(*, synthetic_dir: Path, output_dir: Path) -> Path:
    manifest_path = synthetic_dir / "synthetic_manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        datasets = manifest.get("datasets", [])
    else:
        datasets = []
        for path in sorted(synthetic_dir.glob("synthetic_*.metadata.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            datasets.append(
                {
                    "dataset_file": data.get("dataset_file", path.name),
                    "record_counts": data.get("record_counts", {}),
                }
            )
    if not datasets:
        raise DatasetError(
            f"No synthetic metadata found in {synthetic_dir}. Run generation first."
        )
    labels = [str(item.get("dataset_file", "dataset")) for item in datasets]
    valid = [
        int(item.get("record_counts", {}).get("valid", 0)) for item in datasets
    ]
    invalid = [
        int(item.get("record_counts", {}).get("invalid_or_missing", 0))
        for item in datasets
    ]
    fig, ax = plt.subplots(figsize=(12, max(4.0, 0.35 * len(labels) + 1.5)))
    y_positions = list(range(len(labels)))
    ax.barh(y_positions, valid, color="#1f77b4", label="Valid calibrated rows")
    ax.barh(
        y_positions,
        invalid,
        left=valid,
        color="#d62728",
        label="Invalid or missing rows",
    )
    ax.set_yticks(y_positions)
    ax.set_yticklabels(labels, fontsize=7)
    ax.invert_yaxis()
    ax.set_xlabel("Synthetic records")
    ax.set_ylabel("Dataset file")
    ax.set_title("S-16 synthetic dataset generation summary")
    ax.grid(True, axis="x", alpha=0.25)
    ax.legend(loc="lower right", fontsize=8)
    fig.tight_layout()
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "s16_dataset_generation_summary.png"
    fig.savefig(path, dpi=150, metadata={"Software": "Samanvay S-16"})
    plt.close(fig)
    return path


def run_plot_cli(args: Any) -> int:
    synthetic_dir = Path(args.synthetic_dir)
    output_dir = Path(args.output_dir)
    real_dirs = (
        [Path(item) for item in args.real_dir]
        if getattr(args, "real_dir", None)
        else [REPO_ROOT / "docs" / "evidence", REPO_ROOT / "docs" / "hardware"]
    )
    seeds = parse_seeds(args.seeds)
    synthetic_path = plot_synthetic_multiseed(
        synthetic_dir=synthetic_dir,
        output_dir=output_dir,
        farm_id=args.farm,
        scenario=args.scenario,
        seeds=seeds,
        m_min=args.m_min,
        max_gap_s=args.max_gap_s,
        min_duration_s=args.min_duration_s,
        min_points=args.min_points,
    )
    summary_path = plot_generation_summary(
        synthetic_dir=synthetic_dir, output_dir=output_dir
    )
    real_path = plot_real_vs_simulated(
        synthetic_dir=synthetic_dir,
        real_dirs=real_dirs,
        output_dir=output_dir,
        farm_id=args.farm,
        scenario=args.scenario,
        seeds=seeds,
        m_min=args.m_min,
        max_gap_s=args.max_gap_s,
        min_duration_s=args.min_duration_s,
        min_points=args.min_points,
    )
    print(f"Synthetic drying chart: {synthetic_path}")
    print(f"Dataset generation summary: {summary_path}")
    if real_path is not None:
        print(f"Real-versus-simulated chart: {real_path}")
    else:
        print(
            "Real-versus-simulated chart skipped: no H-11 real drying CSV files "
            "were found."
        )
    return 0
