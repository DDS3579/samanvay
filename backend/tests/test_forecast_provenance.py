"""S-16 forecast training-data provenance tests."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from backend.app.db import Database
from backend.app.forecast_provenance import build_forecast_provenance
from backend.app.main import create_app


def _write_synthetic_metadata(directory) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "synthetic_normal_week_seed101_60d.metadata.json").write_text(
        json.dumps(
            {
                "dataset_file": "synthetic_normal_week_seed101_60d.csv",
                "provenance": "SYNTHETIC",
                "farm_ids": ["farm_a", "farm_b"],
                "seeds": [101],
                "scenarios": ["normal_week"],
                "record_counts": {"total": 100, "valid": 90, "invalid_or_missing": 10},
                "simulation_duration_days": 60,
                "generation_timestamp": "2026-12-16T00:00:00Z",
            }
        ),
        encoding="utf-8",
    )


def test_no_forecaster_and_no_manifest_is_not_trained(tmp_path):
    _write_synthetic_metadata(tmp_path)
    payload = build_forecast_provenance(synthetic_dir=tmp_path)
    assert payload["forecaster_implemented"] is False
    assert payload["training_status"] == "not_trained"
    assert payload["badge"] == "not_trained"
    assert payload["requires_simulated_badge"] is False
    assert payload["synthetic_dataset_count"] == 1
    assert payload["synthetic_record_count"] == 100


def test_synthetic_training_manifest_requires_simulated_badge(tmp_path):
    _write_synthetic_metadata(tmp_path)
    manifest = {
        "forecaster_implemented": True,
        "trained_at": "2026-12-16T00:00:00Z",
        "model_name": "forecast-v1",
        "training_sources": [
            {
                "path": "synthetic_normal_week_seed101_60d.csv",
                "provenance": "SYNTHETIC",
                "records": 100,
            }
        ],
    }
    (tmp_path / "training_manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    payload = build_forecast_provenance(synthetic_dir=tmp_path)
    assert payload["badge"] == "trained_on_simulated"
    assert payload["label"] == "Trained on simulated data"
    assert payload["trained_on_simulated"] is True
    assert payload["requires_simulated_badge"] is True


def test_real_file_on_disk_does_not_remove_simulated_badge(tmp_path):
    _write_synthetic_metadata(tmp_path)
    (tmp_path / "real_drying.csv").write_text("timestamp,farm_id\n", encoding="utf-8")
    manifest = {
        "forecaster_implemented": True,
        "trained_at": "2026-12-16T00:00:00Z",
        "training_sources": [
            {"path": "synthetic_run.csv", "provenance": "SYNTHETIC", "records": 100}
        ],
    }
    (tmp_path / "training_manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    payload = build_forecast_provenance(synthetic_dir=tmp_path)
    assert payload["badge"] == "trained_on_simulated"
    assert payload["unregistered_real_files"] == ["real_drying.csv"]


def test_mixed_training_is_labelled_includes_simulated(tmp_path):
    _write_synthetic_metadata(tmp_path)
    manifest = {
        "forecaster_implemented": True,
        "trained_at": "2026-12-16T00:00:00Z",
        "training_sources": [
            {"path": "synthetic_run.csv", "provenance": "SYNTHETIC", "records": 100},
            {"path": "real_drying.csv", "provenance": "REAL", "records": 20},
        ],
    }
    (tmp_path / "training_manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    payload = build_forecast_provenance(synthetic_dir=tmp_path)
    assert payload["badge"] == "includes_simulated"
    assert payload["label"] == "Includes simulated training data"
    assert payload["requires_simulated_badge"] is True


def test_real_only_training_manifest_removes_simulated_badge(tmp_path):
    manifest = {
        "forecaster_implemented": True,
        "trained_at": "2026-12-16T00:00:00Z",
        "training_sources": [
            {"path": "real_drying.csv", "provenance": "REAL", "records": 20}
        ],
    }
    (tmp_path / "training_manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    payload = build_forecast_provenance(synthetic_dir=tmp_path)
    assert payload["badge"] == "trained_on_real"
    assert payload["requires_simulated_badge"] is False


class _Bridge:
    def start(self):
        self.connected = True

    def stop(self):
        self.connected = False


def test_forecast_provenance_api_endpoint(tmp_path, settings):
    _write_synthetic_metadata(tmp_path)
    app = create_app(
        settings=settings,
        database=Database(tmp_path / "provenance.db"),
        bridge_factory=lambda s, i: _Bridge(),
        alert_monitor_enabled=False,
    )
    with TestClient(app) as client:
        response = client.get("/api/forecast/provenance")
    assert response.status_code == 200
    body = response.json()
    assert body["badge"] == "not_trained"
    assert body["forecaster_implemented"] is False
    assert body["integration_point"].startswith("S-17")
