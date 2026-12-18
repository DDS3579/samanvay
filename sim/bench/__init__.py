"""S-21 benchmark harness, policies, metrics, reports and CLI."""

from sim.bench.harness import BenchmarkWorld, run_benchmark_run
from sim.bench.metrics import (
    aggregate_metric,
    aggregate_runs,
    crop_stress_hours,
    jain_fairness,
    prediction_error_metrics,
    response_time_stats,
)
from sim.bench.policies import POLICIES, DecisionContext, FarmView, decide
from sim.bench.runner import run_experiment, start_experiment_background

__all__ = [
    "BenchmarkWorld",
    "DecisionContext",
    "FarmView",
    "POLICIES",
    "aggregate_metric",
    "aggregate_runs",
    "crop_stress_hours",
    "decide",
    "jain_fairness",
    "prediction_error_metrics",
    "response_time_stats",
    "run_benchmark_run",
    "run_experiment",
    "start_experiment_background",
]
