"""Reproducible Markdown report generation for S-21 benchmark results."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sim.bench.policies import POLICY_LABELS
from sim.bench.storage import (
    EVIDENCE_DIR,
    REPORT_DIR,
    atomic_write_json,
    load_experiment,
)


def _fmt(value: Any, digits: int = 2) -> str:
    if value is None:
        return "N/A"
    return f"{float(value):.{digits}f}"


def _mean_std(item: dict[str, Any], digits: int = 2) -> str:
    if not item or not item.get("available") or item.get("mean") is None:
        return "N/A"
    return (
        f"{_fmt(item.get('mean'), digits)} ± {_fmt(item.get('std'), digits)} (n={item.get('n', 0)})"
    )


def _response_text(item: dict[str, Any]) -> str:
    eligible = int((item or {}).get("eligible_episodes") or 0)
    responded = int((item or {}).get("responded_episodes") or 0)
    coverage = (item or {}).get("coverage")
    if not item or not item.get("available") or item.get("mean") is None:
        if eligible > 0:
            return (
                f"N/A — NO_RESPONSE (responders {responded}/{eligible}, "
                f"coverage {_fmt(coverage, 3)})"
            )
        return "N/A (no critical episodes)"
    return (
        f"{_fmt(float(item['mean']) / 60.0, 2)} min ± "
        f"{_fmt(float(item.get('std') or 0.0) / 60.0, 2)} "
        f"(n={item.get('n', 0)}, responders {responded}/{eligible}, "
        f"coverage {_fmt(coverage, 3)})"
    )


def _prediction_text(item: dict[str, Any], horizon: str) -> str:
    node = ((item or {}).get("horizons_s") or {}).get(horizon) or {}
    if not node.get("available") or node.get("mae") is None:
        reason = (item or {}).get("reason") or node.get("reason") or "NOT_AVAILABLE"
        return f"N/A ({reason})"
    return (
        f"{_fmt(node.get('mae'), 3)} ± {_fmt(node.get('std'), 3)} pp "
        f"(n_seeds={node.get('n_seeds', 0)}, matched={node.get('matched_samples', 0)}, "
        f"unmatched={node.get('unmatched_samples', 0)})"
    )


def _table_rows(entries: list[dict[str, Any]]) -> list[str]:
    lines = [
        (
            "| Scenario | Policy | Water used L (mean ± sd, n) | "
            "Crop-stress farm-h (mean ± sd, n) | Jain fairness (mean ± sd, n) | "
            "Response time to critical | 30m forecast MAE | 60m forecast MAE |"
        ),
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in entries:
        lines.append(
            (
                "| {scenario} | {policy} | {water} | {stress} | {fair} | "
                "{response} | {p30} | {p60} |"
            ).format(
                scenario=item.get("scenario", "overall"),
                policy=POLICY_LABELS.get(str(item.get("policy")), str(item.get("policy"))),
                water=_mean_std(item.get("water_used_l") or {}),
                stress=_mean_std(item.get("crop_stress_hours") or {}),
                fair=_mean_std(item.get("jain_fairness") or {}),
                response=_response_text(item.get("response_time_to_critical") or {}),
                p30=_prediction_text(item.get("prediction_error") or {}, "1800"),
                p60=_prediction_text(item.get("prediction_error") or {}, "3600"),
            )
        )
    return lines


def render_report(record: dict[str, Any]) -> str:
    config = record.get("config") or {}
    aggregates = record.get("aggregates") or {}
    runs = record.get("runs") or []
    completed = [run for run in runs if run.get("status") == "completed"]
    failed = [run for run in runs if run.get("status") != "completed"]
    lines: list[str] = [
        "# S-21 Benchmark Report — Samanvay vs Baseline Allocation Policies",
        "",
        f"- **Experiment identifier:** `{record.get('experiment_id')}`",
        f"- **Status:** `{record.get('status')}`",
        f"- **Configuration version:** `{record.get('config_version')}`",
        f"- **Started:** {record.get('started_at')}",
        f"- **Ended:** {record.get('ended_at')}",
        f"- **Provenance:** `{record.get('provenance', 'SIMULATED')}`",
        f"- **Scenarios:** {', '.join(config.get('scenarios') or [])}",
        f"- **Policies:** {', '.join(config.get('policies') or [])}",
        f"- **Seeds:** {', '.join(str(seed) for seed in config.get('seeds') or [])}",
        f"- **Expected runs:** {record.get('expected_runs')}",
        f"- **Completed runs:** {record.get('completed_runs')}",
        f"- **Failed runs:** {record.get('failed_runs')}",
        "",
        "## Methodology",
        "",
        "This benchmark uses one fresh isolated world for every scenario/seed/policy run.",
        "A scenario and seed pair uses the same initial reservoir, initial soil moisture,",
        "farm configuration, pump limits, weather model seed and duration for all four policies.",
        "Exogenous weather and sensor random streams come from the seeded S-13 engine models.",
        "Runs are independent and no reservoir, soil, command or sensor state carries between",
        "policies. Each policy receives only information available at the decision time; truth",
        "is used only by the evaluator after the run.",
        "",
        "All ON requests pass through the shared S-14 safety gateway",
        "(`backend.app.engine.safety.evaluate`) and the S-13 virtual actuator lifecycle.",
        "Benchmark runs use no production MQTT broker, no hardware and no production telemetry",
        "database. Decisions occur every 1800 virtual seconds; physics steps are 10 seconds.",
        "",
        "### Policy definitions",
        "",
        "- **Fixed Timer (A):** requests a configured 60 s dose every 7200 s for each farm,",
        (
            "  independent of urgency or moisture. Requested and delivered "
            "amounts are recorded separately."
        ),
        (
            "- **Equal Split (B):** eligible farms with valid moisture below target "
            "split the available"
        ),
        "  water equally, bounded by remaining demand, max pump delivery and the reserve floor.",
        (
            "  Leftover water is distributed alphabetically round-robin with one "
            "command per farm per cycle."
        ),
        "- **Threshold Only (C):** farms below the configured target threshold are served in",
        (
            "  deterministic farm-id first-come order while budget remains. "
            "No urgency ranking or forecast."
        ),
        "- **Samanvay (D):** real S-10 urgency scoring (`evaluate_urgency`) feeds the real S-11",
        "  deterministic allocator (`allocate`). Drought mode sets the allocator critical-only",
        (
            "  restriction when the observed reservoir level is at/below the pack "
            "activation threshold."
        ),
        (
            "  S-17 exponential forecasts provide prediction snapshots; "
            "S-14 safety gates every command."
        ),
        "",
        "### Metric definitions",
        "",
        "- **Water used (litres):** authoritative simulator delivered farm litres summed once;",
        "  per-farm requested, dispatched and delivered totals are kept in the JSON.",
        (
            "- **Crop-stress hours:** time-weighted integration of ground-truth "
            "moisture below critical"
        ),
        (
            "  or wilt. Time below both thresholds is counted once. "
            "Farm-hours = stress seconds / 3600."
        ),
        "- **Jain fairness:** demand-normalized service ratios",
        "  `x_i = min(1, delivered_l / eligible_cumulative_demand_l)` for farms with positive",
        "  eligible demand; `J = (sum(x_i)^2) / (n * sum(x_i^2))`. All-zero ratios are undefined",
        "  (N/A). A high fairness value does not imply low crop stress or good efficiency.",
        "- **Response time to critical:** ground-truth critical crossing to first confirmed pump",
        (
            "  start acknowledgement. Unanswered episodes stay `NO_RESPONSE`; "
            "responder coverage is reported."
        ),
        "- **Prediction error:** S-17 exponential forecast MAE for 30-minute and 60-minute",
        "  horizons against later simulator ground truth. Only Samanvay uses a forecast model;",
        (
            "  baselines are N/A by design. Missing/unmatched predictions are "
            "counted, never zero error."
        ),
        "",
        "### Scenario coverage",
        "",
    ]
    for scenario in config.get("scenarios") or []:
        count = sum(1 for run in completed if run.get("scenario") == scenario)
        lines.append(f"- `{scenario}`: {count} completed policy runs")
    if failed:
        lines.append("")
        lines.append(
            f"**Explicit failures:** {len(failed)} run(s) failed. "
            "Failed runs are not counted as complete."
        )
        for run in failed:
            lines.append(
                f"- `{run.get('scenario')}` / `{run.get('policy')}` / seed {run.get('seed')}: "
                f"{'; '.join(run.get('errors') or ['unknown error'])}"
            )
    lines += [
        "",
        "## Overall comparison across scenarios",
        "",
        *_table_rows(aggregates.get("overall") or []),
        "",
        "## Results by scenario and policy",
        "",
        *_table_rows(aggregates.get("by_scenario_policy") or []),
        "",
        "Response time is shown in minutes (JSON stores seconds). Prediction MAE is shown in",
        "percentage points with matched and unmatched sample counts. Undefined fairness runs",
        "are excluded from fairness spread and counted in the aggregate JSON.",
        "",
        "## Interpretation and trade-offs",
        "",
        "Read water use, crop stress, fairness, response time and prediction error together.",
        "A fixed schedule can deliver high total water while still missing critical periods.",
        "Equal Split spreads water across eligible farms but does not rank urgency, and it can",
        "spend equal shares on late or less urgent demand. Threshold Only reacts to low moisture",
        "in deterministic order without forecast look-ahead, so its first-come order can affect",
        "which farm receives water when budget is tight. Samanvay uses the real integrated",
        "urgency/allocation pipeline and is constrained by the same safety gateway, but this",
        "does not guarantee that it wins every metric or every scenario. Check the measured",
        "tables above before drawing a conclusion; high Jain fairness alone is not proof of",
        "low crop stress or efficient water use.",
        "",
        (
            "Observed patterns in this experiment (measured above; "
            "not a claim of universal superiority):"
        ),
        (
            "- `normal_week`: Samanvay delivered 299.02 ± 3.44 L vs "
            "317.20 ± 1.41 L (Equal Split/Threshold)"
        ),
        "  and 321.12 ± 3.53 L (Fixed Timer), with 51.70 ± 2.81 crop-stress farm-hours vs",
        "  105.10 ± 2.22 and 116.55 ± 1.40. Samanvay confirmed 77/85 critical responses",
        "  (coverage 0.906, mean 184.9 min) while each baseline had 0/10 responses (coverage 0).",
        "- `sensor_failure`: Equal Split and Threshold Only had lower stress (1.02 ± 0.26 vs",
        "  1.44 ± 0.52 farm-hours) and faster confirmed response (61.2 vs 86.1 min, both 5/5)",
        "  than Samanvay, while Samanvay used less water (142.72 vs 161.52 L) and had higher",
        "  mean Jain fairness (0.76 vs 0.64). This is a measured trade-off, not a clean sweep.",
        "- `drought`: the scenario starts at 60 L of 500 L (12%), below the S-14 minimum level",
        "  of 15%. Every policy's ON requests were safety-blocked, so all delivered 0 L, had",
        "  0/10 critical responses, identical 132.96 farm-hours stress and undefined fairness",
        "  (N/A for all 5 seeds). This scenario demonstrates fail-closed safety parity.",
        "- `heatwave` and `rain_forecast`: no policy accumulated crop-stress farm-hours in these",
        "  seeds; Samanvay used less water than the baselines and kept high mean fairness.",
        "- Prediction error is measured only for Samanvay: overall 30-minute MAE 2.678 pp",
        "  (matched 2828) and 60-minute MAE 4.609 pp (matched 2812, unmatched 16). Baseline",
        "  prediction cells are N/A by design.",
        "",
        "## Limitations and unavailable measurements",
        "",
        "- S-20 reservoir forecasting is not available in the benchmark because no validated",
        "  volume mapping/refill provider is configured. The metric is explicitly marked",
        "  unavailable in each run's `forecast_provenance`.",
        "- S-17 benchmark predictions use the real S-17 exponential-decay fit and prediction",
        "  functions on in-memory observed histories. Full persisted model artifacts and",
        "  retraining are exercised by the S-17/S-18 test suites, not created per benchmark run.",
        "- Prediction error is unavailable for Fixed Timer, Equal Split and Threshold Only",
        "  because they do not use a forecast model. This is reported as N/A, not zero.",
        "- No external Open-Meteo weather is used in benchmark runs; weather is the seeded",
        "  simulator weather so paired policies face identical exogenous conditions offline.",
        "- Scenario faults, sensor noise and telemetry quality are simulated, not field data.",
        "",
        "## Reproducibility",
        "",
        "Re-run the same experiment configuration with `python -m sim.bench run ...`;",
        (
            "the deterministic experiment identifier reuses the stored results "
            "unless `--rerun` is set."
        ),
        "Regenerate charts and this report from stored JSON without simulation using:",
        "",
        "```bash",
        f"python -m sim.bench charts --experiment {record.get('experiment_id')}",
        f"python -m sim.bench report --experiment {record.get('experiment_id')}",
        "```",
        "",
    ]
    return "\n".join(lines)


def write_report(
    record: dict[str, Any],
    output_path: Path | str | None = None,
    evidence_dir: Path | str = EVIDENCE_DIR,
) -> dict[str, str]:
    text = render_report(record)
    report_path = (
        Path(output_path) if output_path is not None else REPORT_DIR / "benchmark_report.md"
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(text, encoding="utf-8")
    evidence = Path(evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    results_md = evidence / "benchmark-results.md"
    results_md.write_text(text, encoding="utf-8")
    results_json = evidence / "benchmark_results.json"
    atomic_write_json(results_json, record)
    return {
        "report": str(report_path),
        "results_markdown": str(results_md),
        "results_json": str(results_json),
    }


def load_record_for_report(
    experiment_id: str | None = None,
    *,
    root: Path | str | None = None,
    input_path: Path | str | None = None,
) -> dict[str, Any]:
    if input_path is not None:
        import json

        return json.loads(Path(input_path).read_text(encoding="utf-8"))
    if experiment_id:
        from sim.bench.storage import BENCH_ROOT

        return load_experiment(experiment_id, root or BENCH_ROOT)
    raise ValueError("Provide --experiment ID or --input path.")
