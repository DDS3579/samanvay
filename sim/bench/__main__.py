"""Command-line interface for the S-21 benchmark harness.

Examples:
    python -m sim.bench run --all-scenarios --seeds 5
    python -m sim.bench run --scenarios normal_week,drought
        --policies fixed_timer,samanvay --seeds 101,202
    python -m sim.bench charts --experiment bench-...
    python -m sim.bench report --experiment bench-...
    python -m sim.bench run --all-scenarios --seeds 5 --rerun --output bench_runs --duration 172800
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from sim.bench.charts import generate_charts
from sim.bench.report import load_record_for_report, write_report
from sim.bench.runner import run_experiment
from sim.bench.storage import (
    BENCH_ROOT,
    EVIDENCE_DIR,
    REPORT_DIR,
    BenchmarkValidationError,
    build_config,
    experiment_id_for,
    list_experiments,
)


def _split(raw: list[str] | None) -> list[str] | None:
    if not raw:
        return None
    values: list[str] = []
    for item in raw:
        values.extend(part.strip() for part in str(item).split(",") if part.strip())
    return values or None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m sim.bench",
        description="Samanvay S-21 benchmark harness (isolated SIMULATED runs).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Run paired scenario/seed/policy experiments.")
    run.add_argument("--all-scenarios", action="store_true", help="Use all five scenarios.")
    run.add_argument("--scenario", action="append", dest="scenario_single")
    run.add_argument("--scenarios", action="append", dest="scenario_list")
    run.add_argument("--policy", action="append", dest="policy_single")
    run.add_argument("--policies", action="append", dest="policy_list")
    run.add_argument(
        "--seeds",
        help="Count (for example 5) or comma-separated seed list (for example 101,202).",
    )
    run.add_argument("--seed", action="append", dest="seed_single", help="Repeatable seed.")
    run.add_argument(
        "--duration", type=float, default=None, help="Override simulation duration in seconds."
    )
    run.add_argument("--speed", type=float, default=60.0, help="Recorded simulation speed (1..60).")
    run.add_argument("--output", default=str(BENCH_ROOT), help="Benchmark results directory.")
    run.add_argument("--experiment-id", default=None, help="Explicit experiment identifier.")
    run.add_argument(
        "--rerun", action="store_true", help="Re-run all runs even if stored complete."
    )
    run.add_argument("--no-charts", action="store_true", help="Skip report/chart generation.")
    run.add_argument(
        "--charts-dir", default=str(EVIDENCE_DIR), help="PNG and JSON chart output directory."
    )
    run.add_argument("--report-path", default=str(REPORT_DIR / "benchmark_report.md"))

    charts = sub.add_parser("charts", help="Regenerate PNG charts from stored results.")
    charts.add_argument("--experiment", default=None, help="Stored experiment identifier.")
    charts.add_argument("--input", default=None, help="Path to stored experiment.json.")
    charts.add_argument("--output-dir", default=str(EVIDENCE_DIR))
    charts.add_argument("--root", default=str(BENCH_ROOT))

    report = sub.add_parser("report", help="Regenerate Markdown report from stored results.")
    report.add_argument("--experiment", default=None)
    report.add_argument("--input", default=None)
    report.add_argument("--output", default=str(REPORT_DIR / "benchmark_report.md"))
    report.add_argument("--root", default=str(BENCH_ROOT))

    listing = sub.add_parser("list", help="List stored benchmark experiments.")
    listing.add_argument("--root", default=str(BENCH_ROOT))
    listing.add_argument("--json", action="store_true")
    return parser


def _preview(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "experiment_id": record.get("experiment_id"),
        "status": record.get("status"),
        "expected_runs": record.get("expected_runs"),
        "completed_runs": record.get("completed_runs"),
        "failed_runs": record.get("failed_runs"),
        "config": record.get("config"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            scenario_values = None
            if not args.all_scenarios:
                scenario_values = _split(args.scenario_list) or _split(args.scenario_single)
            policy_values = _split(args.policy_list) or _split(args.policy_single)
            if args.seed_single:
                seeds: Any = [int(item) for item in args.seed_single]
            else:
                seeds = args.seeds
            config = build_config(
                scenarios=scenario_values,
                policies=policy_values,
                seeds=seeds,
                duration_s=args.duration,
                speed=args.speed,
            )
            exp_id = args.experiment_id or experiment_id_for(config)
            record = run_experiment(
                scenarios=config["scenarios"],
                policies=config["policies"],
                seeds=config["seeds"],
                duration_s=config["duration_s"],
                speed=config["speed"],
                output_dir=Path(args.output),
                rerun=bool(args.rerun),
                experiment_id=exp_id,
            )
            outputs: dict[str, Any] = {}
            if not args.no_charts:
                outputs["charts"] = generate_charts(record, args.charts_dir)
                outputs["report"] = write_report(
                    record,
                    output_path=args.report_path,
                    evidence_dir=args.charts_dir,
                )
            print(json.dumps({**_preview(record), "outputs": outputs}, indent=2, default=str))
            return 0 if record.get("status") == "completed" else 1
        if args.command == "charts":
            record = load_record_for_report(args.experiment, root=args.root, input_path=args.input)
            result = generate_charts(record, args.output_dir)
            print(
                json.dumps(
                    {
                        "experiment_id": record.get("experiment_id"),
                        "chart_count": result["count"],
                        "charts": [
                            {"png": item["path"], "json": item["source"]}
                            for item in result["charts"]
                        ],
                    },
                    indent=2,
                )
            )
            return 0
        if args.command == "report":
            record = load_record_for_report(args.experiment, root=args.root, input_path=args.input)
            paths = write_report(record, output_path=args.output)
            print(json.dumps(paths, indent=2))
            return 0
        if args.command == "list":
            items = list_experiments(args.root)
            if args.json:
                print(json.dumps(items, indent=2))
            else:
                for item in items:
                    print(
                        f"{item['experiment_id']}  {item['status']}  "
                        f"{item['completed_runs']}/{item['expected_runs']}  "
                        f"failed={item['failed_runs']}"
                    )
            return 0
    except (BenchmarkValidationError, FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
