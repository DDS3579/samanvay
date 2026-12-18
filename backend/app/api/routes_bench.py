"""S-21 benchmark API: isolated background runs and stored result queries."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query, Request

from backend.app.api.errors import api_error
from backend.app.api.models import BenchRunRequest
from sim.bench.metrics import aggregate_runs
from sim.bench.policies import normalize_policy
from sim.bench.runner import start_experiment_background
from sim.bench.storage import (
    BENCH_ROOT,
    BenchmarkValidationError,
    build_config,
    experiment_id_for,
    list_experiments,
    load_experiment,
    validate_scenarios,
)

LOG = logging.getLogger("samanvay.api.bench")
router = APIRouter(prefix="/api/bench", tags=["benchmark"])


def _root(request: Request) -> Path:
    override = getattr(request.app.state, "bench_root", None)
    if override:
        return Path(override)
    env = os.environ.get("BENCH_RUNS_DIR")
    return Path(env) if env else Path(BENCH_ROOT)


def _summary(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "experiment_id": record.get("experiment_id"),
        "status": record.get("status"),
        "config": record.get("config"),
        "config_version": record.get("config_version"),
        "started_at": record.get("started_at"),
        "ended_at": record.get("ended_at"),
        "expected_runs": record.get("expected_runs"),
        "completed_runs": record.get("completed_runs"),
        "failed_runs": record.get("failed_runs"),
        "provenance": record.get("provenance", "SIMULATED"),
    }


@router.post("/run", summary="Start an isolated benchmark experiment in the background")
def bench_run(request: Request, body: BenchRunRequest) -> dict[str, Any]:
    scenarios = (
        body.scenarios
        if body.scenarios is not None
        else ([body.scenario] if body.scenario else None)
    )
    policies = (
        body.policies if body.policies is not None else ([body.policy] if body.policy else None)
    )
    seeds: list[int] | None
    if body.seeds is not None:
        seeds = body.seeds
    elif body.seed is not None:
        seeds = [body.seed]
    else:
        seeds = None
    try:
        config = build_config(
            scenarios=scenarios,
            policies=policies,
            seeds=seeds,
            duration_s=body.duration_s,
            speed=body.speed,
        )
        experiment_id = body.experiment_id or experiment_id_for(config)
        record = start_experiment_background(
            scenarios=config["scenarios"],
            policies=config["policies"],
            seeds=config["seeds"],
            duration_s=config["duration_s"],
            speed=config["speed"],
            output_dir=_root(request),
            rerun=body.rerun,
            experiment_id=experiment_id,
        )
    except BenchmarkValidationError as exc:
        raise api_error(400, str(exc), "BENCH_VALIDATION_ERROR") from None
    except RuntimeError as exc:
        raise api_error(409, str(exc), "BENCH_ALREADY_RUNNING") from None
    except Exception:  # noqa: BLE001
        LOG.exception("Benchmark start failed")
        raise api_error(500, "Benchmark could not be started", "BENCH_ERROR") from None
    return {
        **_summary(record),
        "status": record.get("status") or "running",
        "non_blocking": True,
        "resource": f"/api/bench/results?experiment_id={experiment_id}",
    }


@router.get("/results", summary="Stored benchmark run-level and aggregated results")
def bench_results(
    request: Request,
    experiment_id: str | None = Query(default=None, max_length=80),
    scenario: str | None = Query(default=None, max_length=64),
    policy: str | None = Query(default=None, max_length=32),
    seed: int | None = Query(default=None),
) -> dict[str, Any]:
    root = _root(request)
    try:
        scenarios_filter = validate_scenarios([scenario]) if scenario else None
        policies_filter = [normalize_policy(policy)] if policy else None
    except (BenchmarkValidationError, ValueError) as exc:
        raise api_error(400, str(exc), "BENCH_VALIDATION_ERROR") from None

    try:
        if experiment_id:
            record = load_experiment(experiment_id, root)
        else:
            experiments = list_experiments(root)
            if not experiments:
                return {
                    "experiment_id": None,
                    "status": "unavailable",
                    "experiments": [],
                    "filters": {
                        "scenario": scenario,
                        "policy": policy,
                        "seed": seed,
                    },
                    "runs": [],
                    "run_count": 0,
                    "total_run_count": 0,
                    "aggregates": {"by_scenario_policy": [], "overall": []},
                    "provenance": "SIMULATED",
                }
            experiments.sort(key=lambda item: str(item.get("started_at") or ""))
            record = load_experiment(str(experiments[-1]["experiment_id"]), root)
    except FileNotFoundError:
        raise api_error(404, "Benchmark experiment not found", "BENCH_NOT_FOUND") from None
    except BenchmarkValidationError as exc:
        raise api_error(400, str(exc), "BENCH_VALIDATION_ERROR") from None

    runs = list(record.get("runs") or [])
    if scenarios_filter:
        runs = [item for item in runs if item.get("scenario") in scenarios_filter]
    if policies_filter:
        runs = [item for item in runs if item.get("policy") in policies_filter]
    if seed is not None:
        runs = [item for item in runs if item.get("seed") == seed]
    aggregates = (
        aggregate_runs(runs)
        if runs
        else {
            "by_scenario_policy": [],
            "overall": [],
        }
    )
    return {
        **_summary(record),
        "filters": {
            "scenario": scenario,
            "policy": policy,
            "seed": seed,
        },
        "runs": runs,
        "run_count": len(runs),
        "total_run_count": len(record.get("runs") or []),
        "aggregates": aggregates,
        "aggregates_scope": (
            "filtered_runs" if (scenario or policy or seed is not None) else "all_runs"
        ),
        "isolation": record.get("isolation"),
        "seeds": record.get("seeds"),
        "scenarios": record.get("scenarios"),
        "policies": record.get("policies"),
    }
