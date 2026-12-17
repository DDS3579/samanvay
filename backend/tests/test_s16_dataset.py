"""S-16 synthetic dataset generation, integrity and isolation tests."""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from sim.dataset import (
    DATASET_COLUMNS,
    PROVENANCE,
    DatasetCollector,
    DatasetError,
    generate_datasets,
    load_scenario,
    main,
    run_generation,
)


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _generate(tmp_path: Path, **overrides):
    values = {
        "days": 2,
        "farms": "all",
        "scenarios": ["normal_week"],
        "seeds": [101],
        "output_dir": tmp_path,
        "sample_interval_s": 1800,
        "step_s": 1800.0,
        "speed": 60.0,
        "irrigation_pattern": "mixed",
    }
    values.update(overrides)
    return generate_datasets(**values)


def test_sixy_day_generation_covers_every_configured_farm(tmp_path):
    manifest = _generate(tmp_path, days=60, scenarios=["normal_week"], seeds=[101])
    assert manifest["farms"] == ["farm_a", "farm_b"]
    dataset = tmp_path / manifest["datasets"][0]["dataset_file"]
    rows = _rows(dataset)
    assert {row["farm_id"] for row in rows} == {"farm_a", "farm_b"}
    for farm_id in ("farm_a", "farm_b"):
        farm_rows = [row for row in rows if row["farm_id"] == farm_id]
        elapsed = [float(row["simulated_elapsed_time_s"]) for row in farm_rows]
        assert max(elapsed) >= 60 * 86400.0 - 1e-6
        assert len(farm_rows) >= 60 * 24
    assert max(float(row["irrigation_volume_l"]) for row in rows) > 0.0


def test_generation_filenames_and_metadata_are_explicit(tmp_path):
    manifest = _generate(tmp_path, days=2, seeds=[101, 202])
    for item in manifest["datasets"]:
        assert item["dataset_file"].startswith("synthetic_")
        assert item["metadata_file"].startswith("synthetic_")
        assert (tmp_path / item["dataset_file"]).exists()
        metadata_path = tmp_path / item["metadata_file"]
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        assert metadata["provenance"] == PROVENANCE
        assert metadata["farm_ids"] == ["farm_a", "farm_b"]
        assert metadata["seeds"] == [item["seed"]]
        assert metadata["scenarios"] == ["normal_week"]
        assert metadata["simulation_duration_days"] == 2
        assert metadata["record_counts"]["total"] > 0
        assert metadata["active_model_parameters"]["farms"]["farm_a"]["soil"][
            "k_per_hour"
        ] == pytest.approx(0.08)
        assert metadata["active_model_parameters"]["farms"]["farm_a"]["sensor"][
            "noise_sigma_pct"
        ] == pytest.approx(0.8)
        assert "soil_moisture_pct" in metadata["units"]
        assert metadata["excluded_or_invalid_observations"]["count"] >= 0
        assert metadata["generation_timestamp"]
        assert metadata["simulator_version"]
    assert (tmp_path / "synthetic_manifest.json").exists()


def test_multiple_seeds_create_distinct_runs(tmp_path):
    manifest = _generate(tmp_path, days=1, seeds=[101, 202])
    assert len(manifest["datasets"]) == 2
    run_ids = {item["simulation_run_id"] for item in manifest["datasets"]}
    assert len(run_ids) == 2
    first = _rows(tmp_path / manifest["datasets"][0]["dataset_file"])
    second = _rows(tmp_path / manifest["datasets"][1]["dataset_file"])
    assert first[0]["seed"] != second[0]["seed"]
    assert first[-1]["soil_moisture_truth_pct"] != second[-1]["soil_moisture_truth_pct"]


def test_same_seed_and_config_reproduce_identical_csv(tmp_path):
    dir_a = tmp_path / "a"
    dir_b = tmp_path / "b"
    _generate(dir_a, days=1, seeds=[101])
    _generate(dir_b, days=1, seeds=[101])
    name = "synthetic_normal_week_seed101_1d.csv"
    assert (dir_a / name).read_bytes() == (dir_b / name).read_bytes()


def test_different_scenarios_produce_different_conditions(tmp_path):
    _generate(
        tmp_path,
        days=1,
        scenarios=["drought", "normal_week", "heatwave"],
        seeds=[101],
        step_s=900.0,
    )
    drought = _rows(tmp_path / "synthetic_drought_seed101_1d.csv")
    normal = _rows(tmp_path / "synthetic_normal_week_seed101_1d.csv")
    heatwave = _rows(tmp_path / "synthetic_heatwave_seed101_1d.csv")
    assert drought[0]["scenario"] == "drought"
    assert normal[0]["scenario"] == "normal_week"
    assert heatwave[0]["scenario"] == "heatwave"
    assert float(drought[0]["soil_moisture_truth_pct"]) < float(
        normal[0]["soil_moisture_truth_pct"]
    )
    assert max(float(row["air_temperature_c"]) for row in heatwave) >= max(
        float(row["air_temperature_c"]) for row in drought
    )


def test_generator_uses_accelerated_virtual_time(tmp_path):
    manifest = _generate(tmp_path, days=2, seeds=[101])
    assert manifest["speed"] == 60.0
    assert manifest["days"] == 2
    rows = _rows(tmp_path / manifest["datasets"][0]["dataset_file"])
    metadata = json.loads(
        (tmp_path / manifest["datasets"][0]["metadata_file"]).read_text(
            encoding="utf-8"
        )
    )
    assert metadata["simulation_duration_s"] == 2 * 86400.0
    assert max(float(row["simulated_elapsed_time_s"]) for row in rows) == (
        2 * 86400.0
    )


def test_schema_fields_have_consistent_units_and_provenance(tmp_path):
    manifest = _generate(tmp_path, days=1, seeds=[101])
    rows = _rows(tmp_path / manifest["datasets"][0]["dataset_file"])
    header = list(rows[0].keys())
    assert header == list(DATASET_COLUMNS)
    for row in rows:
        assert row["provenance"] == "SYNTHETIC"
        assert row["farm_id"] in ("farm_a", "farm_b")
        assert row["quality_state"] in {
            "valid",
            "uncalibrated",
            "stale",
            "missing",
            "out_of_range",
            "sensor_error",
        }
        assert row["raw_sensor_value"] != row["soil_moisture_pct"]
        datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).astimezone(
            UTC
        )
        float(row["irrigation_volume_l"])
        float(row["rainfall_mm_per_hour"])


def _collector_with_payload(payload: dict) -> dict:
    scenario = load_scenario("normal_week")
    start = scenario.start_epoch_s
    collector = DatasetCollector(
        scenario=scenario,
        run_id="test-run",
        seed=1,
        farms=["farm_a"],
        start_epoch_s=start,
    )
    farm = SimpleNamespace(
        last_weather=SimpleNamespace(rain_mm_per_hour=0.0),
        irrigated_litres=0.0,
        moisture_pct=40.0,
    )
    collector.runtime = SimpleNamespace(
        _virtual_now=start + 100.0,
        farms={"farm_a": farm},
        reservoir=SimpleNamespace(
            tank=SimpleNamespace(level_pct=50.0, volume_l=250.0)
        ),
        fault_timeline=SimpleNamespace(active=lambda elapsed: []),
    )
    collector.on_publish(
        "samanvay/irrigation/farm_a/telemetry", json.dumps(payload)
    )
    return collector.rows[0]


def test_collector_preserves_missing_invalid_and_calibrated_values():
    base = {
        "v": 1,
        "node_id": "farm_a",
        "seq": 0,
        "uptime_s": 100,
        "soil_raw": None,
        "soil_temp_c": 24.0,
        "air_temp_c": 25.0,
        "humidity_pct": 55.0,
        "pump_on": False,
        "rssi": -60,
        "fw": "1.0.0",
        "err": [],
    }
    missing = _collector_with_payload({**base, "soil_raw": None})
    assert missing["quality_state"] == "missing"
    assert missing["soil_moisture_pct"] is None
    assert missing["raw_sensor_value"] is None

    out_of_range = _collector_with_payload({**base, "soil_raw": 9999})
    assert out_of_range["quality_state"] == "out_of_range"

    error = _collector_with_payload({**base, "soil_raw": 2200, "err": ["soil_raw"]})
    assert error["quality_state"] == "sensor_error"

    valid = _collector_with_payload({**base, "soil_raw": 2200})
    assert valid["quality_state"] == "valid"
    assert valid["soil_moisture_pct"] is not None
    assert valid["raw_sensor_value"] == 2200
    assert valid["soil_moisture_truth_pct"] == 40.0


def test_generator_does_not_write_database_or_activate_reserved_farms(tmp_path):
    manifest = _generate(tmp_path, days=1, seeds=[101], step_s=900.0)
    assert not list(tmp_path.glob("*.db"))
    assert manifest["farms"] == ["farm_a", "farm_b"]
    assert load_scenario("normal_week").active_farms == ("farm_a", "farm_b")
    assert load_scenario("normal_week").duration_s == 604800.0
    with pytest.raises(DatasetError):
        _generate(tmp_path, days=1, seeds=[101], farms="farm_c")


def test_irrigation_patterns_change_volumes(tmp_path):
    none_manifest = _generate(
        tmp_path / "none",
        days=1,
        seeds=[101],
        irrigation_pattern="none",
        step_s=900.0,
    )
    daily_manifest = _generate(
        tmp_path / "daily",
        days=1,
        seeds=[102],
        irrigation_pattern="daily",
        step_s=900.0,
    )
    none_rows = _rows(tmp_path / "none" / none_manifest["datasets"][0]["dataset_file"])
    daily_rows = _rows(
        tmp_path / "daily" / daily_manifest["datasets"][0]["dataset_file"]
    )
    assert sum(float(row["irrigation_volume_l"]) for row in none_rows) == 0.0
    assert sum(float(row["irrigation_volume_l"]) for row in daily_rows) > 0.0


def test_cli_rejects_unknown_scenario_with_helpful_error(tmp_path, capsys):
    code = main(
        [
            "generate",
            "--days",
            "1",
            "--scenarios",
            "does_not_exist",
            "--output",
            str(tmp_path),
        ]
    )
    assert code == 2
    assert "Unknown scenario" in capsys.readouterr().err


def test_run_generation_is_deterministic_without_files(tmp_path):
    first = run_generation(
        scenario_id="normal_week",
        seed=7,
        days=1,
        farms="all",
        sample_interval_s=1800,
        step_s=1800.0,
        speed=60.0,
    )[0]
    second = run_generation(
        scenario_id="normal_week",
        seed=7,
        days=1,
        farms="all",
        sample_interval_s=1800,
        step_s=1800.0,
        speed=60.0,
    )[0]
    assert first == second
