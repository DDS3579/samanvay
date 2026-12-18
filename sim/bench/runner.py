"""Benchmark orchestration: paired scenario/seed/policy runs."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sim.bench.harness import run_benchmark_run
from sim.bench.policies import PolicyConfig
from sim.bench.storage import (
    BENCH_ROOT,
    CONFIG_VERSION,
    build_config,
    experiment_id_for,
    load_experiment,
    recompute_aggregates,
    run_key,
    save_experiment,
)

LOG = logging.getLogger("samanvay.bench")
_ACTIVE_LOCK = threading.Lock()
_ACTIVE_EXPERIMENTS: set[str] = set()


def _iso() -> str:
    return datetime.now(UTC).isoformat()


def is_experiment_running(experiment_id: str) -> bool:
    with _ACTIVE_LOCK:
        return experiment_id in _ACTIVE_EXPERIMENTS


def run_experiment(
    *,
    scenarios: list[str] | tuple[str, ...] | None = None,
    policies: list[str] | tuple[str, ...] | None = None,
    seeds: str | list[int] | tuple[int, ...] | None = None,
    duration_s: float | int | None = None,
    speed: float | int | None = None,
    output_dir: Path | str = BENCH_ROOT,
    rerun: bool = False,
    resume: bool = True,
    progress: Callable[[dict[str, Any]], None] | None = None,
    policy_config: PolicyConfig | None = None,
    experiment_id: str | None = None,
    _reserved: bool = False,
) -> dict[str, Any]:
    """Run or reuse one deterministic experiment.

    The experiment ID is derived from the paired design. Existing completed
    results are reused unless ``rerun`` is true; partial runs resume only the
    missing/failed run keys so no run is silently counted twice.
    """
    config = build_config(
        scenarios=scenarios,
        policies=policies,
        seeds=seeds,
        duration_s=duration_s,
        speed=speed,
    )
    exp_id = experiment_id or experiment_id_for(config)
    expected_runs = len(config["scenarios"]) * len(config["policies"]) * len(config["seeds"])
    root = Path(output_dir)
    with _ACTIVE_LOCK:
        if exp_id in _ACTIVE_EXPERIMENTS and not _reserved:
            raise RuntimeError(f"Benchmark experiment {exp_id} is already running.")
        _ACTIVE_EXPERIMENTS.add(exp_id)
    try:
        existing: dict[str, Any] | None = None
        if not rerun:
            try:
                existing = load_experiment(exp_id, root)
            except FileNotFoundError:
                existing = None
        if existing is not None and existing.get("status") == "completed" and not rerun:
            if progress:
                progress(existing)
            return existing
        if existing is not None and not rerun and resume:
            previous_runs = {
                run_key(run): run
                for run in existing.get("runs", [])
                if run.get("status") == "completed"
            }
            record = existing
            record["config"] = config
            record["resumed_at"] = _iso()
        else:
            previous_runs = {}
            record = {
                "experiment_id": exp_id,
                "experiment_identifier": exp_id,
                "config": config,
                "config_version": CONFIG_VERSION,
                "started_at": _iso(),
                "ended_at": None,
                "seeds": list(config["seeds"]),
                "scenarios": list(config["scenarios"]),
                "policies": list(config["policies"]),
                "expected_runs": expected_runs,
                "completed_runs": 0,
                "failed_runs": 0,
                "status": "running",
                "provenance": "SIMULATED",
                "runs": [],
                "aggregates": {"by_scenario_policy": [], "overall": []},
                "isolation": {
                    "paired_design": True,
                    "fresh_world_per_policy_run": True,
                    "same_seed_for_scenario": True,
                    "shared_safety_gateway": "S-14 backend.app.engine.safety.evaluate",
                    "production_telemetry_touched": False,
                    "external_hardware_or_mqtt": False,
                },
            }
        done_keys = set(previous_runs)
        record["runs"] = sorted(previous_runs.values(), key=lambda item: run_key(item))
        record["status"] = "running"
        record["ended_at"] = None
        save_experiment(record, root)
        if progress:
            progress(record)
        completed_all: list[dict[str, Any]] = []
        for scenario in config["scenarios"]:
            for seed in config["seeds"]:
                for policy in config["policies"]:
                    candidate_key = f"{scenario}:{policy}:{seed}"
                    if candidate_key in done_keys:
                        continue
                    run = run_benchmark_run(
                        scenario,
                        policy,
                        seed,
                        duration_s=config["duration_s"],
                        policy_config=policy_config,
                    )
                    run["experiment_id"] = exp_id
                    run["run_id"] = f"{exp_id}-{scenario}-{policy}-{seed}"
                    run["config_version"] = CONFIG_VERSION
                    completed_all.append(run)
                    record["runs"].append(run)
                    recompute_aggregates(record, expected_runs=expected_runs)
                    save_experiment(record, root)
                    if progress:
                        progress(record)
        record["ended_at"] = _iso()
        recompute_aggregates(record, expected_runs=expected_runs)
        save_experiment(record, root)
        if progress:
            progress(record)
        return record
    except Exception:
        raise
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE_EXPERIMENTS.discard(exp_id)


def start_experiment_background(**kwargs: Any) -> dict[str, Any]:
    """Start one experiment in a daemon thread without blocking the API loop."""
    config = build_config(
        scenarios=kwargs.get("scenarios"),
        policies=kwargs.get("policies"),
        seeds=kwargs.get("seeds"),
        duration_s=kwargs.get("duration_s"),
        speed=kwargs.get("speed"),
    )
    exp_id = kwargs.get("experiment_id") or experiment_id_for(config)
    output_dir = Path(kwargs.get("output_dir") or BENCH_ROOT)
    with _ACTIVE_LOCK:
        if exp_id in _ACTIVE_EXPERIMENTS:
            try:
                existing = load_experiment(exp_id, output_dir)
            except FileNotFoundError:
                existing = {
                    "experiment_id": exp_id,
                    "status": "running",
                    "config": config,
                    "expected_runs": len(config["scenarios"])
                    * len(config["policies"])
                    * len(config["seeds"]),
                    "completed_runs": 0,
                    "failed_runs": 0,
                }
            return existing
    # Create the initial record synchronously so GET immediately sees it.
    existing: dict[str, Any] | None = None
    if not kwargs.get("rerun"):
        try:
            existing = load_experiment(exp_id, output_dir)
        except FileNotFoundError:
            existing = None
    if existing is not None and existing.get("status") == "completed" and not kwargs.get("rerun"):
        return existing
    initial = {
        "experiment_id": exp_id,
        "experiment_identifier": exp_id,
        "config": config,
        "config_version": CONFIG_VERSION,
        "started_at": _iso(),
        "ended_at": None,
        "seeds": list(config["seeds"]),
        "scenarios": list(config["scenarios"]),
        "policies": list(config["policies"]),
        "expected_runs": len(config["scenarios"]) * len(config["policies"]) * len(config["seeds"]),
        "completed_runs": 0,
        "failed_runs": 0,
        "status": "running",
        "provenance": "SIMULATED",
        "runs": [],
        "aggregates": {"by_scenario_policy": [], "overall": []},
    }
    save_experiment(initial, output_dir)
    with _ACTIVE_LOCK:
        _ACTIVE_EXPERIMENTS.add(exp_id)

    def _thread_main() -> None:
        try:
            run_experiment(
                **{**kwargs, "output_dir": output_dir, "experiment_id": exp_id, "_reserved": True}
            )
        except Exception as exc:  # noqa: BLE001 - persist explicit failed status
            LOG.exception("Benchmark background experiment failed")
            try:
                failed = load_experiment(exp_id, output_dir)
            except Exception:  # noqa: BLE001
                failed = {}
            failed.update(
                {
                    "experiment_id": exp_id,
                    "status": "failed",
                    "ended_at": _iso(),
                    "error": f"{exc.__class__.__name__}: {exc}",
                    "runs": failed.get("runs", []),
                    "aggregates": failed.get(
                        "aggregates", {"by_scenario_policy": [], "overall": []}
                    ),
                }
            )
            try:
                save_experiment(failed, output_dir)
            except Exception:  # noqa: BLE001
                LOG.exception("Could not persist failed benchmark status")
            finally:
                with _ACTIVE_LOCK:
                    _ACTIVE_EXPERIMENTS.discard(exp_id)

    thread = threading.Thread(
        target=_thread_main,
        name=f"samanvay-bench-{exp_id}",
        daemon=True,
    )
    thread.start()
    return initial
