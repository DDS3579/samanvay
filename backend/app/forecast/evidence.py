"""Generate S-18 poster PNGs from a documented synthetic workflow.

The workflow uses S-16 synthetic telemetry (drought scenario, seed 101 for
training and seed 202 for the operating window), persists forecast snapshots,
matches later actual observations and exports PNG evidence. It is explicitly
labelled SIMULATED DATA and never represents hardware telemetry.
"""

from __future__ import annotations

import argparse
import csv
import json
import struct
import tempfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from backend.app.db import Database
from backend.app.forecast.export import export_filename, render_export
from backend.app.forecast.service import ForecastService
from backend.app.forecast.snapshot_store import (
    build_evaluation_payload,
    capture_snapshots,
    match_snapshots,
    offline_validation_for,
)
from backend.app.models import CommandRecord, Reading
from backend.app.state import WorldState

ROOT = Path(__file__).resolve().parents[3]
TRAINING_CSV = ROOT / "sim" / "data" / "synthetic_drought_seed101_60d.csv"
OPERATING_CSV = ROOT / "sim" / "data" / "synthetic_drought_seed202_60d.csv"


def _parse_ts(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None)


def _epoch(value: datetime) -> float:
    return float(value.replace(tzinfo=UTC).timestamp())


def _load_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _seed_rows(
    database: Database,
    rows: list[dict[str, str]],
    *,
    shift: timedelta = timedelta(0),
    only_timestamps: set[datetime] | None = None,
) -> None:
    with database.session() as session:
        for row in rows:
            ts = _parse_ts(row["timestamp"]) + shift
            if only_timestamps is not None and ts not in only_timestamps:
                continue
            farm_id = row["farm_id"]
            soil_text = (row.get("soil_moisture_pct") or "").strip()
            valid = (
                row.get("quality_state") == "valid"
                and not (row.get("simulated_faults") or "").strip()
                and soil_text != ""
            )
            if valid:
                value = float(soil_text)
                session.add(
                    Reading(
                        ts=ts,
                        node_id=farm_id,
                        metric="soil_raw",
                        raw=2400.0,
                        value=value,
                        unit="%",
                        quality="valid",
                        raw_unit="adc",
                        calibrated=True,
                        calibrated_value=value,
                        calibrated_unit="%",
                        calibration_id=f"cal-{farm_id}-soil_moisture-v1",
                        calibration_version=1,
                    )
                )
            for metric, column, unit in (
                ("air_temp_c", "air_temperature_c", "C"),
                ("humidity_pct", "humidity_pct", "%"),
                ("soil_temp_c", "soil_temperature_c", "C"),
            ):
                text = (row.get(column) or "").strip()
                if text:
                    env_value = float(text)
                    session.add(
                        Reading(
                            ts=ts,
                            node_id=farm_id,
                            metric=metric,
                            raw=env_value,
                            value=env_value,
                            unit=unit,
                            quality="valid",
                        )
                    )
            irrigation = float((row.get("irrigation_volume_l") or "0").strip() or 0)
            if irrigation > 0:
                session.add(
                    CommandRecord(
                        cmd_id=f"cmd-{farm_id}-{ts.isoformat()}",
                        ts=ts - timedelta(minutes=5),
                        node_id=farm_id,
                        actuator="pump",
                        command="on",
                        duration_s=60,
                        state="done",
                        updated=ts,
                    )
                )


def _png_size(png: bytes) -> tuple[int, int]:
    return struct.unpack(">II", png[16:24])


def _group_view(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "model_name": group.get("model_name"),
            "model_version": group.get("model_version"),
            "training_provenance": group.get("training_provenance"),
            "source": group.get("source"),
            "sample_count": group.get("sample_count"),
            "mae": group.get("mae"),
            "r2": group.get("r2"),
            "interval_start": group.get("interval_start"),
            "interval_end": group.get("interval_end"),
            "status": group.get("status"),
        }
        for group in payload.get("groups", [])
    ]


def generate(output_dir: Path, *, export_date: str | None = None) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    day = export_date or date.today().isoformat()
    training_rows = _load_rows(TRAINING_CSV)
    operating_rows = _load_rows(OPERATING_CSV)
    train_end = max(_parse_ts(row["timestamp"]) for row in training_rows)
    train_start = train_end - timedelta(hours=72)
    train_slice = [
        row for row in training_rows if train_start <= _parse_ts(row["timestamp"]) <= train_end
    ]
    op_end_raw = max(_parse_ts(row["timestamp"]) for row in operating_rows)
    op_times_raw = sorted({_parse_ts(row["timestamp"]) for row in operating_rows})
    op_start_raw = op_times_raw[-24]
    op_slice = [
        row for row in operating_rows if op_start_raw <= _parse_ts(row["timestamp"]) <= op_end_raw
    ]
    shift = (train_end - op_end_raw) + timedelta(days=1)
    op_times = [timestamp + shift for timestamp in op_times_raw[-24:]]
    op_end = op_times[-1]
    cycles = op_times[-8:-3]
    last_cycle = cycles[-1]

    files: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="samanvay-s18-") as temp_text:
        temp = Path(temp_text)
        database = Database(temp / "s18_evidence.db")
        database.initialize()
        _seed_rows(database, train_slice)
        service = ForecastService(
            database,
            WorldState(clock=lambda: train_end),
            clock=lambda: train_end,
            artifact_dir=temp / "models",
            manifest_path=temp / "training_manifest.json",
            hardware="sim",
        )
        attempt = service.retrain(now=_epoch(train_end))
        if attempt.get("status") != "success":
            raise RuntimeError(f"Synthetic training failed: {attempt}")

        added: set[datetime] = set()
        for cycle in cycles:
            cycle_rows = [
                row
                for row in op_slice
                if _parse_ts(row["timestamp"]) + shift <= cycle
                and _parse_ts(row["timestamp"]) + shift not in added
            ]
            _seed_rows(database, cycle_rows, shift=shift)
            for row in cycle_rows:
                added.add(_parse_ts(row["timestamp"]) + shift)
            result = capture_snapshots(database, service, now=_epoch(cycle), force=True)
            if not result.get("captured"):
                raise RuntimeError(f"No snapshots captured at cycle {cycle}: {result}")

        # Overlay exports happen while the latest operational input is fresh.
        for farm_id in ("farm_a", "farm_b"):
            png = render_export(
                "overlay",
                database=database,
                forecast_service=service,
                farm_id=farm_id,
                now=_epoch(last_cycle),
                export_date=day,
            )
            filename = export_filename("overlay", farm_id, None, day)
            (output_dir / filename).write_bytes(png)
            width, height = _png_size(png)
            files.append(
                {
                    "filename": filename,
                    "kind": "overlay",
                    "farm_id": farm_id,
                    "horizon_minutes": None,
                    "width": width,
                    "height": height,
                    "bytes": len(png),
                    "as_of": last_cycle.isoformat() + "Z",
                }
            )

        # Seed later actual observations and match persisted snapshots.
        remaining = [row for row in op_slice if _parse_ts(row["timestamp"]) + shift not in added]
        _seed_rows(database, remaining, shift=shift)
        as_of = op_end + timedelta(minutes=10)
        matching = match_snapshots(database, now=_epoch(as_of), tolerance_s=300.0)

        metrics: dict[str, Any] = {}
        offline: dict[str, list[dict[str, Any]]] = {}
        for farm_id in ("farm_a", "farm_b"):
            metrics[farm_id] = {}
            offline[farm_id] = []
            for horizon_minutes in (30, 60):
                payload = build_evaluation_payload(
                    database,
                    farm_id=farm_id,
                    horizon_s=horizon_minutes * 60,
                    now=_epoch(as_of),
                    tolerance_s=300.0,
                    match=False,
                )
                offline_items = offline_validation_for(
                    service, farm_id=farm_id, horizon_s=horizon_minutes * 60
                )
                offline[farm_id].extend(offline_items)
                metrics[farm_id][str(horizon_minutes)] = {
                    "status": payload["status"],
                    "reason": payload["reason"],
                    "counts": payload["counts"],
                    "groups": _group_view(payload),
                    "matching_tolerance_s": 300.0,
                }
                if payload["status"] != "available":
                    continue
                if farm_id == "farm_a":
                    for kind in ("accuracy", "summary"):
                        png = render_export(
                            kind,
                            database=database,
                            forecast_service=service,
                            farm_id=farm_id,
                            horizon_minutes=horizon_minutes,
                            now=_epoch(as_of),
                            tolerance_s=300.0,
                            export_date=day,
                        )
                        filename = export_filename(kind, farm_id, horizon_minutes, day)
                        (output_dir / filename).write_bytes(png)
                        width, height = _png_size(png)
                        files.append(
                            {
                                "filename": filename,
                                "kind": kind,
                                "farm_id": farm_id,
                                "horizon_minutes": horizon_minutes,
                                "width": width,
                                "height": height,
                                "bytes": len(png),
                                "as_of": as_of.isoformat() + "Z",
                            }
                        )

        manifest = {
            "schema": "samanvay.s18.evidence.v1",
            "export_date": day,
            "generated_at": datetime.now(UTC).replace(tzinfo=None).isoformat() + "Z",
            "provenance": "SIMULATED DATA — S-16 synthetic telemetry",
            "data_source": {
                "training_dataset": TRAINING_CSV.name,
                "operating_dataset": OPERATING_CSV.name,
                "training_provenance": "SIMULATED",
                "source": "simulation",
                "training_window_start": train_start.isoformat() + "Z",
                "training_window_end": train_end.isoformat() + "Z",
                "operating_window_end": op_end.isoformat() + "Z",
                "snapshot_cycle_count": len(cycles),
                "matching_tolerance_s": 300.0,
            },
            "matching": matching,
            "operational_metrics": metrics,
            "offline_validation": offline,
            "files": files,
        }
        (output_dir / "s18_export_manifest.json").write_text(
            json.dumps(manifest, indent=2, default=str) + "\n", encoding="utf-8"
        )
        database.dispose()
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate S-18 synthetic evidence PNGs")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "docs" / "evidence",
        help="Directory for PNG files and manifest",
    )
    parser.add_argument("--date", default=None, help="Export date (YYYY-MM-DD)")
    args = parser.parse_args()
    manifest = generate(args.output_dir, export_date=args.date)
    print(json.dumps(manifest, indent=2, default=str))


if __name__ == "__main__":
    main()
