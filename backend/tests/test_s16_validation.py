"""S-16 drying-curve validation, charting and missing-evidence tests."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from sim.dataset import DatasetError, generate_datasets
from sim.plotting import (
    plot_generation_summary,
    plot_real_vs_simulated,
    plot_synthetic_multiseed,
)
from sim.validation import (
    extract_drying_periods,
    load_real_datasets,
    load_synthetic_datasets,
    run_validation,
    write_validation_report,
)


def _row(
    *,
    farm_id: str = "farm_a",
    time_s: float = 0.0,
    moisture: float | None = 50.0,
    quality: str = "valid",
    irrigation: str = "off",
    rainfall: float | None = 0.0,
    temp: float = 25.0,
    provenance: str = "SYNTHETIC",
    faults: str = "",
    calibrated: bool | None = True,
    scenario: str = "normal_week",
    seed: str = "101",
    timestamp: str = "",
) -> dict:
    return {
        "farm_id": farm_id,
        "time_s": time_s,
        "soil_moisture_pct": moisture,
        "quality_state": quality,
        "irrigation_state": irrigation,
        "rainfall_mm_per_hour": rainfall,
        "air_temperature_c": temp,
        "provenance": provenance,
        "calibrated": calibrated,
        "simulated_faults": faults,
        "scenario": scenario,
        "seed": seed,
        "timestamp": timestamp,
    }


def _drying_rows(
    *,
    farm_id: str = "farm_a",
    start: float = 0.0,
    moisture: float = 50.0,
    provenance: str = "SYNTHETIC",
    scenario: str = "normal_week",
    seed: str = "101",
) -> list[dict]:
    return [
        _row(
            farm_id=farm_id,
            time_s=start + index * 1800.0,
            moisture=moisture - index * 2.0,
            provenance=provenance,
            scenario=scenario,
            seed=seed,
        )
        for index in range(5)
    ]


def test_extract_drying_periods_uses_valid_dry_continuous_rows():
    rows = _drying_rows()
    periods = extract_drying_periods(
        rows,
        source="synthetic",
        m_min=15.0,
        max_gap_s=7200.0,
        min_duration_s=7200.0,
        min_points=4,
    )
    assert len(periods) == 1
    period = periods[0]
    assert period["points"] == 5
    assert period["start_moisture_pct"] == 50.0
    assert period["mean_rate_pct_per_hour"] < 0
    assert period["k_eff_per_hour"] is not None
    assert period["k_eff_per_hour"] > 0


@pytest.mark.parametrize(
    "mutator",
    [
        lambda row: row.update({"quality_state": "missing"}),
        lambda row: row.update({"quality_state": "out_of_range"}),
        lambda row: row.update({"quality_state": "uncalibrated"}),
        lambda row: row.update({"irrigation_state": "on"}),
        lambda row: row.update({"rainfall_mm_per_hour": 1.0}),
        lambda row: row.update({"rainfall_mm_per_hour": None}),
        lambda row: row.update({"simulated_faults": "STUCK_SENSOR"}),
        lambda row: row.update({"soil_moisture_pct": None}),
        lambda row: row.update({"soil_moisture_pct": 15.0}),
    ],
)
def test_invalid_or_non_drying_rows_are_not_valid_drying_observations(mutator):
    rows = _drying_rows()
    for row in rows:
        mutator(row)
    periods = extract_drying_periods(
        rows,
        source="synthetic",
        m_min=15.0,
        max_gap_s=7200.0,
        min_duration_s=7200.0,
        min_points=4,
    )
    assert periods == []


def test_gap_breaks_a_drying_period_instead_of_joining_it():
    rows = _drying_rows()
    rows[2]["time_s"] = rows[2]["time_s"] + 20000.0
    rows[3]["time_s"] = rows[3]["time_s"] + 20000.0
    rows[4]["time_s"] = rows[4]["time_s"] + 20000.0
    periods = extract_drying_periods(
        rows,
        source="synthetic",
        m_min=15.0,
        max_gap_s=7200.0,
        min_duration_s=7200.0,
        min_points=4,
    )
    assert periods == []


def test_mixed_provenance_is_rejected():
    rows = _drying_rows()
    rows[2]["provenance"] = "REAL"
    with pytest.raises(DatasetError):
        extract_drying_periods(rows, source="synthetic")


def test_real_rows_must_be_calibrated_and_label_real():
    rows = _drying_rows(provenance="REAL")
    rows[1]["calibrated"] = False
    periods = extract_drying_periods(
        rows,
        source="real",
        m_min=15.0,
        max_gap_s=7200.0,
        min_duration_s=7200.0,
        min_points=4,
    )
    assert periods == []
    rows[1]["calibrated"] = True
    periods = extract_drying_periods(
        rows,
        source="real",
        m_min=15.0,
        max_gap_s=7200.0,
        min_duration_s=7200.0,
        min_points=4,
    )
    assert len(periods) == 1


def _write_real_fixture(directory: Path) -> Path:
    path = directory / "real_drying.csv"
    fieldnames = [
        "timestamp",
        "farm_id",
        "soil_moisture_pct",
        "quality_state",
        "irrigation_state",
        "rainfall_mm_per_hour",
        "air_temperature_c",
        "calibrated",
        "provenance",
    ]
    rows = []
    for farm_id in ("farm_a", "farm_b"):
        for period in range(2):
            start = 1767225600 + period * 86400
            for index in range(5):
                rows.append(
                    {
                        "timestamp": start + index * 1800,
                        "farm_id": farm_id,
                        "soil_moisture_pct": 46.0 - index * 1.2,
                        "quality_state": "valid",
                        "irrigation_state": "off",
                        "rainfall_mm_per_hour": 0.0,
                        "air_temperature_c": 25.0,
                        "calibrated": True,
                        "provenance": "REAL",
                    }
                )
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_missing_real_evidence_is_explicitly_blocked(tmp_path):
    synthetic_dir = tmp_path / "synthetic"
    generate_datasets(
        days=2,
        scenarios=["normal_week"],
        seeds=[9101],
        output_dir=synthetic_dir,
        sample_interval_s=1800,
        step_s=1800.0,
        speed=60.0,
    )
    empty_real = tmp_path / "real"
    empty_real.mkdir()
    report = run_validation(
        synthetic_dir=synthetic_dir,
        real_dirs=[empty_real],
        validation_seeds=[9101],
        validation_scenarios="normal_week",
        days=2,
    )
    assert report["status"] == "BLOCKED"
    assert "No H-11 real drying-curve CSV files found" in report["reason"]
    assert report["real_inputs"]["files"] == []
    assert list(empty_real.iterdir()) == []
    markdown, json_path = write_validation_report(
        report,
        markdown_path=tmp_path / "validation.md",
        json_path=tmp_path / "validation.json",
    )
    assert "**Status: BLOCKED**" in markdown.read_text(encoding="utf-8")
    assert json.loads(json_path.read_text(encoding="utf-8"))["status"] == "BLOCKED"


def test_real_and_simulated_datasets_can_be_loaded_and_compared(tmp_path):
    synthetic_dir = tmp_path / "synthetic"
    generate_datasets(
        days=2,
        scenarios=["normal_week"],
        seeds=[9101],
        output_dir=synthetic_dir,
        sample_interval_s=1800,
        step_s=1800.0,
        speed=60.0,
    )
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    _write_real_fixture(real_dir)
    real_datasets = load_real_datasets([real_dir])
    synthetic_datasets = load_synthetic_datasets(synthetic_dir, seeds={9101})
    assert real_datasets and synthetic_datasets
    assert all(row["provenance"] == "REAL" for _path, rows in real_datasets for row in rows)
    assert all(
        row["provenance"] == "SYNTHETIC"
        for _path, rows in synthetic_datasets
        for row in rows
    )
    report = run_validation(
        synthetic_dir=synthetic_dir,
        real_dirs=[real_dir],
        validation_seeds=[9101],
        validation_scenarios="normal_week",
        days=2,
        sample_interval_s=1800,
        step_s=1800.0,
        speed=60.0,
        max_gap_s=7200.0,
        min_duration_s=7200.0,
        min_points=4,
    )
    assert report["status"] in ("COMPARED", "BLOCKED")
    if report["status"] == "COMPARED":
        assert report["comparison"]["real"]["count"] >= 1
        assert report["comparison"]["simulated"]["count"] >= 1
        assert report["comparison"]["shape_rmse"] is not None
    assert report["comparison"] is not None


def test_plots_are_generated_and_reproducible(tmp_path):
    synthetic_dir = tmp_path / "synthetic"
    generate_datasets(
        days=2,
        scenarios=["normal_week"],
        seeds=[101, 202],
        output_dir=synthetic_dir,
        sample_interval_s=1800,
        step_s=1800.0,
        speed=60.0,
    )
    out_a = tmp_path / "plots_a"
    out_b = tmp_path / "plots_b"
    chart_a = plot_synthetic_multiseed(
        synthetic_dir=synthetic_dir,
        output_dir=out_a,
        farm_id="farm_a",
        scenario="normal_week",
        seeds=[101, 202],
        m_min=15.0,
        max_gap_s=7200.0,
        min_duration_s=7200.0,
        min_points=4,
    )
    chart_b = plot_synthetic_multiseed(
        synthetic_dir=synthetic_dir,
        output_dir=out_b,
        farm_id="farm_a",
        scenario="normal_week",
        seeds=[101, 202],
        m_min=15.0,
        max_gap_s=7200.0,
        min_duration_s=7200.0,
        min_points=4,
    )
    assert chart_a.exists() and chart_a.stat().st_size > 0
    assert chart_a.read_bytes() == chart_b.read_bytes()
    summary = plot_generation_summary(synthetic_dir=synthetic_dir, output_dir=out_a)
    assert summary.exists() and summary.stat().st_size > 0

    real_dir = tmp_path / "real"
    real_dir.mkdir()
    _write_real_fixture(real_dir)
    real_chart = plot_real_vs_simulated(
        synthetic_dir=synthetic_dir,
        real_dirs=[real_dir],
        output_dir=out_a,
        farm_id="farm_a",
        scenario="normal_week",
        seeds=[101],
        m_min=15.0,
        max_gap_s=7200.0,
        min_duration_s=7200.0,
        min_points=4,
    )
    assert real_chart is not None and real_chart.exists()
    assert real_chart.name == "s16_real_vs_simulated_drying.png"
