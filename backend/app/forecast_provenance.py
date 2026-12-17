"""S-16 training-data provenance for the future S-17 forecaster.

The forecaster does not exist yet. This service reads explicit training
metadata and synthetic dataset sidecars so the dashboard can show an honest
indicator when S-17 trains. The badge depends on the training manifest, not on
whether a real dataset happens to exist on disk.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

LOG = logging.getLogger("samanvay.forecast_provenance")

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SYNTHETIC_DIR = REPO_ROOT / "sim" / "data"
TRAINING_MANIFEST_NAME = "training_manifest.json"
SCHEMA_VERSION = "1.0.0"

SYNTHETIC_TOKENS = frozenset({"SYNTHETIC", "SIMULATED", "SIM"})
REAL_TOKENS = frozenset({"REAL", "MEASURED", "HARDWARE"})
MIXED_TOKENS = frozenset({"MIXED"})

INTEGRATION_POINT = (
    "S-17 must write sim/data/training_manifest.json with trained_at, "
    "forecaster_implemented and training_sources[{path, provenance, records}]. "
    "The dashboard reads GET /api/forecast/provenance. A real dataset on disk "
    "does not change the badge until the manifest records real training data."
)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _summarize_synthetic_metadata(synthetic_dir: Path) -> list[dict[str, Any]]:
    datasets: list[dict[str, Any]] = []
    for path in sorted(synthetic_dir.glob("synthetic_*.metadata.json")):
        data = _read_json(path)
        if data is None:
            continue
        counts = data.get("record_counts", {})
        if not isinstance(counts, dict):
            counts = {}
        datasets.append(
            {
                "metadata_file": path.name,
                "dataset_file": data.get("dataset_file", ""),
                "provenance": data.get("provenance", "unknown"),
                "farm_ids": data.get("farm_ids", []),
                "seeds": data.get("seeds", []),
                "scenarios": data.get("scenarios", []),
                "record_count": int(counts.get("total", 0) or 0),
                "valid_count": int(counts.get("valid", 0) or 0),
                "invalid_or_missing": int(
                    counts.get("invalid_or_missing", 0) or 0
                ),
                "simulation_duration_days": data.get("simulation_duration_days"),
                "generation_timestamp": data.get("generation_timestamp"),
            }
        )
    return datasets


def _classify_sources(sources: list[dict[str, Any]]) -> dict[str, int]:
    synthetic = 0
    real = 0
    mixed = 0
    unknown = 0
    for source in sources:
        raw = str(source.get("provenance", "")).strip().upper()
        if raw in SYNTHETIC_TOKENS:
            synthetic += 1
        elif raw in REAL_TOKENS:
            real += 1
        elif raw in MIXED_TOKENS:
            mixed += 1
        else:
            unknown += 1
    return {
        "synthetic": synthetic,
        "real": real,
        "mixed": mixed,
        "unknown": unknown,
    }


def build_forecast_provenance(
    *,
    synthetic_dir: Path | str = DEFAULT_SYNTHETIC_DIR,
    manifest_path: Path | str | None = None,
) -> dict[str, Any]:
    directory = Path(synthetic_dir)
    manifest_file = (
        Path(manifest_path)
        if manifest_path is not None
        else directory / TRAINING_MANIFEST_NAME
    )
    manifest = _read_json(manifest_file) if manifest_file.exists() else None
    synthetic_datasets = _summarize_synthetic_metadata(directory)
    synthetic_record_count = sum(
        int(item.get("record_count", 0)) for item in synthetic_datasets
    )
    unregistered_real_files = sorted(
        path.name for path in directory.glob("real_*.csv")
    )
    base: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "forecaster_implemented": False,
        "training_status": "not_trained",
        "badge": "not_trained",
        "label": "No forecaster trained",
        "requires_simulated_badge": False,
        "trained_on_simulated": False,
        "includes_simulated": False,
        "training_sources": [],
        "synthetic_dataset_count": len(synthetic_datasets),
        "synthetic_record_count": synthetic_record_count,
        "synthetic_datasets": synthetic_datasets,
        "unregistered_real_files": unregistered_real_files,
        "manifest_file": str(manifest_file),
        "manifest_present": manifest is not None,
        "integration_point": INTEGRATION_POINT,
        "source": "training_manifest",
    }
    if manifest is None:
        return base
    base["forecaster_implemented"] = bool(manifest.get("forecaster_implemented", False))
    base["model_name"] = manifest.get("model_name")
    base["trained_at"] = manifest.get("trained_at")
    sources = manifest.get("training_sources", [])
    if not isinstance(sources, list) or not sources or not manifest.get("trained_at"):
        return base
    clean_sources = [item for item in sources if isinstance(item, dict)]
    counts = _classify_sources(clean_sources)
    base["training_sources"] = clean_sources
    if counts["synthetic"] > 0 and (counts["real"] > 0 or counts["mixed"] > 0):
        base.update(
            {
                "training_status": "includes_simulated",
                "badge": "includes_simulated",
                "label": "Includes simulated training data",
                "requires_simulated_badge": True,
                "trained_on_simulated": False,
                "includes_simulated": True,
            }
        )
    elif counts["synthetic"] > 0:
        base.update(
            {
                "training_status": "trained_on_simulated",
                "badge": "trained_on_simulated",
                "label": "Trained on simulated data",
                "requires_simulated_badge": True,
                "trained_on_simulated": True,
                "includes_simulated": False,
            }
        )
    elif counts["real"] > 0 and counts["mixed"] == 0 and counts["unknown"] == 0:
        base.update(
            {
                "training_status": "trained_on_real",
                "badge": "trained_on_real",
                "label": "Trained on real data",
                "requires_simulated_badge": False,
                "trained_on_simulated": False,
                "includes_simulated": False,
            }
        )
    elif counts["mixed"] > 0:
        base.update(
            {
                "training_status": "includes_simulated",
                "badge": "includes_simulated",
                "label": "Includes simulated training data",
                "requires_simulated_badge": True,
                "trained_on_simulated": False,
                "includes_simulated": True,
            }
        )
    else:
        base.update(
            {
                "training_status": "unknown",
                "badge": "unknown",
                "label": "Training data provenance unknown",
                "requires_simulated_badge": False,
            }
        )
    return base
