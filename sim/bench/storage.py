"""Benchmark experiment persistence, validation and aggregation."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from backend.app.config import REPO_ROOT
from sim.bench.metrics import aggregate_runs
from sim.bench.policies import POLICIES, normalize_policy
from sim.scenarios import ScenarioError, load_scenario

BENCH_ROOT = REPO_ROOT / "bench_runs"
EVIDENCE_DIR = REPO_ROOT / "docs" / "evidence" / "benchmarks"
REPORT_DIR = REPO_ROOT / "sim" / "reports"
SUPPORTED_SCENARIOS = (
    "normal_week",
    "drought",
    "heatwave",
    "rain_forecast",
    "sensor_failure",
)
DEFAULT_SEEDS = (101, 202, 303, 404, 505)
CONFIG_VERSION = "bench-1.0.0"
DECISION_INTERVAL_S = 1800.0
STEP_S = 10.0


class BenchmarkValidationError(ValueError):
    """Invalid benchmark selection or arguments."""


def validate_scenarios(values: list[str] | tuple[str, ...] | None) -> list[str]:
    if not values:
        return list(SUPPORTED_SCENARIOS)
    clean: list[str] = []
    for raw in values:
        scenario = str(raw).strip()
        if scenario not in SUPPORTED_SCENARIOS:
            raise BenchmarkValidationError(
                f"Unknown scenario {raw!r}. Supported: {', '.join(SUPPORTED_SCENARIOS)}."
            )
        try:
            load_scenario(scenario)
        except ScenarioError as exc:
            raise BenchmarkValidationError(str(exc)) from None
        if scenario not in clean:
            clean.append(scenario)
    return clean


def validate_policies(values: list[str] | tuple[str, ...] | None) -> list[str]:
    if not values:
        return list(POLICIES)
    clean: list[str] = []
    for raw in values:
        try:
            policy = normalize_policy(str(raw))
        except ValueError as exc:
            raise BenchmarkValidationError(str(exc)) from None
        if policy not in clean:
            clean.append(policy)
    return clean


def parse_seeds(raw: str | list[int] | tuple[int, ...] | None) -> list[int]:
    if raw is None:
        return list(DEFAULT_SEEDS)
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return list(DEFAULT_SEEDS)
        if text.isdigit() and int(text) <= 20:
            count = int(text)
            if count < 1:
                raise BenchmarkValidationError("--seeds count must be between 1 and 20.")
            return [101 + i * 101 for i in range(count)]
        try:
            values = [int(part.strip()) for part in text.split(",") if part.strip()]
        except ValueError:
            raise BenchmarkValidationError(
                f"Invalid seeds {raw!r}. Use a count (for example 5) or a comma-separated list."
            ) from None
    else:
        values = [int(item) for item in raw]
    if not values:
        raise BenchmarkValidationError("At least one seed is required.")
    if any(seed < 0 for seed in values):
        raise BenchmarkValidationError("Seeds must be non-negative integers.")
    if len(set(values)) != len(values):
        raise BenchmarkValidationError("Seeds must be distinct.")
    return values


def validate_duration(value: float | int | None) -> float | None:
    if value is None:
        return None
    try:
        duration = float(value)
    except TypeError, ValueError:
        raise BenchmarkValidationError("Duration must be a positive number of seconds.") from None
    if not duration > 0:
        raise BenchmarkValidationError("Duration must be a positive number of seconds.")
    if duration > 30 * 86400:
        raise BenchmarkValidationError("Duration must be 30 days or less.")
    return duration


def validate_speed(value: float | int | None) -> float:
    if value is None:
        return 60.0
    try:
        speed = float(value)
    except TypeError, ValueError:
        raise BenchmarkValidationError("Speed must be a number from 1 to 60.") from None
    if not 1.0 <= speed <= 60.0:
        raise BenchmarkValidationError("Speed must be from 1 to 60.")
    return speed


def build_config(
    *,
    scenarios: list[str] | tuple[str, ...] | None = None,
    policies: list[str] | tuple[str, ...] | None = None,
    seeds: str | list[int] | tuple[int, ...] | None = None,
    duration_s: float | int | None = None,
    speed: float | int | None = None,
) -> dict[str, Any]:
    selected_scenarios = validate_scenarios(scenarios)
    selected_policies = validate_policies(policies)
    selected_seeds = parse_seeds(seeds)
    return {
        "scenarios": selected_scenarios,
        "policies": selected_policies,
        "seeds": selected_seeds,
        "duration_s": validate_duration(duration_s),
        "speed": validate_speed(speed),
        "decision_interval_s": DECISION_INTERVAL_S,
        "step_s": STEP_S,
        "config_version": CONFIG_VERSION,
        "pack": "irrigation",
        "scenario_duration_mode": "override" if duration_s is not None else "scenario_default",
    }


def experiment_id_for(config: dict[str, Any]) -> str:
    canonical = json.dumps(config, sort_keys=True, separators=(",", ":"))
    return "bench-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def experiment_dir(root: Path | str, experiment_id: str) -> Path:
    if "/" in experiment_id or "\\" in experiment_id or ".." in experiment_id:
        raise BenchmarkValidationError("Invalid experiment ID.")
    return Path(root) / experiment_id


def run_key(run: dict[str, Any]) -> str:
    return f"{run['scenario']}:{run['policy']}:{run['seed']}"


def recompute_aggregates(
    record: dict[str, Any], *, expected_runs: int | None = None
) -> dict[str, Any]:
    runs = list(record.get("runs") or [])
    completed = sum(1 for run in runs if run.get("status") == "completed")
    failed = sum(1 for run in runs if run.get("status") != "completed")
    expected = int(
        expected_runs
        if expected_runs is not None
        else record.get("expected_runs")
        or (
            len(record.get("config", {}).get("scenarios", []))
            * len(record.get("config", {}).get("policies", []))
            * len(record.get("config", {}).get("seeds", []))
        )
    )
    if record.get("error"):
        status = "failed"
    elif completed == expected and failed == 0:
        status = "completed"
    elif completed + failed < expected or (completed == 0 and failed == 0):
        status = "running"
    elif completed == 0:
        status = "failed"
    else:
        status = "partial"
    record["expected_runs"] = expected
    record["completed_runs"] = completed
    record["failed_runs"] = failed
    record["status"] = status
    record["aggregates"] = (
        aggregate_runs(runs) if runs else {"by_scenario_policy": [], "overall": []}
    )
    return record


def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=False) + "\n"
    descriptor, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
        # Windows briefly locks a file that another thread is reading. Retry
        # the atomic replace instead of failing a running experiment.
        last_error: OSError | None = None
        for _ in range(50):
            try:
                os.replace(temp_name, path)
                break
            except PermissionError as exc:
                last_error = exc
                time.sleep(0.02)
        else:
            raise last_error or PermissionError(f"Could not replace {path}")
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def save_experiment(record: dict[str, Any], root: Path | str = BENCH_ROOT) -> Path:
    recompute_aggregates(record)
    directory = experiment_dir(root, str(record["experiment_id"]))
    path = directory / "experiment.json"
    atomic_write_json(path, record)
    # Preserve run-level records separately for easy inspection.
    runs_path = directory / "runs.jsonl"
    directory.mkdir(parents=True, exist_ok=True)
    runs_path.write_text(
        "".join(json.dumps(run, sort_keys=True) + "\n" for run in record.get("runs", [])),
        encoding="utf-8",
    )
    return path


def load_experiment(experiment_id: str, root: Path | str = BENCH_ROOT) -> dict[str, Any]:
    path = experiment_dir(root, experiment_id) / "experiment.json"
    if not path.is_file():
        raise FileNotFoundError(f"Benchmark experiment not found: {experiment_id}")
    last_error: OSError | None = None
    for _ in range(20):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except PermissionError as exc:
            last_error = exc
            time.sleep(0.02)
    raise last_error or PermissionError(f"Could not read {path}")


def list_experiments(root: Path | str = BENCH_ROOT) -> list[dict[str, Any]]:
    base = Path(root)
    if not base.is_dir():
        return []
    summaries: list[dict[str, Any]] = []
    for directory in sorted(base.iterdir()):
        if not directory.is_dir():
            continue
        path = directory / "experiment.json"
        if not path.is_file():
            continue
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            continue
        summaries.append(
            {
                "experiment_id": record.get("experiment_id"),
                "status": record.get("status"),
                "config_version": record.get("config_version"),
                "started_at": record.get("started_at"),
                "ended_at": record.get("ended_at"),
                "expected_runs": record.get("expected_runs"),
                "completed_runs": record.get("completed_runs"),
                "failed_runs": record.get("failed_runs"),
                "config": record.get("config"),
                "path": str(path),
            }
        )
    return summaries
