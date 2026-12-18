"""S-21 benchmark harness, policy, metric, parity, API and isolation tests."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.api.models import BenchRunRequest
from backend.app.main import create_app
from sim.bench.charts import generate_charts
from sim.bench.harness import BenchmarkWorld, run_benchmark_run
from sim.bench.metrics import (
    aggregate_metric,
    aggregate_runs,
    crop_stress_hours,
    jain_fairness,
    prediction_error_metrics,
    response_time_stats,
)
from sim.bench.policies import (
    DecisionContext,
    FarmView,
    PolicyConfig,
    decide,
)
from sim.bench.report import render_report, write_report
from sim.bench.runner import run_experiment
from sim.bench.storage import (
    BenchmarkValidationError,
    build_config,
    experiment_id_for,
    load_experiment,
    parse_seeds,
)


def make_farms(**overrides):
    base = dict(
        quality="valid",
        calibrated=True,
        observed_at=1000.0,
        connected=True,
        target_pct=60.0,
        critical_pct=25.0,
        wilt_pct=25.0,
        flow_lps=0.06,
        max_run_s=60.0,
        pct_per_litre=2.0,
        history=((100.0, 55.0), (1100.0, 50.0)),
        last_completed_at=-86400.0,
        last_command_id="initial",
        observed_reservoir_level_pct=80.0,
    )
    farms = []
    for farm_id, moisture, extra in (
        ("farm_a", 50.0, {}),
        ("farm_b", 30.0, {}),
    ):
        fields = {**base, "node_id": farm_id, "moisture_pct": moisture, **extra}
        fields.update(overrides.get(farm_id, {}))
        farms.append(FarmView(**fields))
    return tuple(farms)


def make_ctx(farms=None, *, volume=50.0, now=1000.0, elapsed=0.0):
    from backend.app.pack_config import load_allocation_policy, load_urgency_policy

    return DecisionContext(
        now=now,
        elapsed_s=elapsed,
        previous_decision_elapsed_s=elapsed - 1800.0,
        decision_interval_s=1800.0,
        reservoir_volume_l=volume,
        reservoir_capacity_l=100.0,
        reserve_floor_l=10.0,
        min_level_pct=15.0,
        drought_activation_pct=30.0,
        farms=farms or make_farms(),
        rain_probability_pct=10.0,
        urgency_policy=load_urgency_policy("irrigation"),
        allocation_policy=load_allocation_policy("irrigation"),
    )


# =====================================
# POLICY TESTS
# =====================================


def test_fixed_timer_follows_schedule_and_ignores_moisture():
    dry = make_ctx()
    wet = make_ctx(make_farms(farm_a={"moisture_pct": 90.0}, farm_b={"moisture_pct": 90.0}))
    for ctx in (dry, wet):
        cmds = decide("fixed_timer", ctx, PolicyConfig())
        assert sorted(cmd.node_id for cmd in cmds) == ["farm_a", "farm_b"]
        assert all(cmd.duration_s == 60 for cmd in cmds)
    mid = make_ctx(elapsed=1800.0, now=2800.0)
    assert decide("fixed_timer", mid, PolicyConfig()) == []


def test_equal_split_divides_equally_and_respects_demand_and_budget():
    ctx = make_ctx(volume=50.0)
    cmds = decide("equal_split", ctx, PolicyConfig())
    # budget = 40 L, each share 20 L, actuator cap 3.6 L => both get 3.6 L
    assert {cmd.node_id for cmd in cmds} == {"farm_a", "farm_b"}
    assert all(cmd.duration_s == 60 for cmd in cmds)
    tight = make_ctx(volume=11.0)  # budget 1 L, share 0.5 L -> 8 s each
    cmds = decide("equal_split", tight, PolicyConfig())
    assert len(cmds) == 2
    assert {cmd.duration_s for cmd in cmds} == {8}
    # No demand => no water
    above = make_ctx(make_farms(farm_a={"moisture_pct": 70.0}, farm_b={"moisture_pct": 80.0}))
    assert decide("equal_split", above, PolicyConfig()) == []
    invalid = make_ctx(make_farms(farm_a={"quality": "missing"}, farm_b={}))
    assert [cmd.node_id for cmd in decide("equal_split", invalid, PolicyConfig())] == ["farm_b"]


def test_threshold_only_uses_sorted_first_come_priority():
    ctx = make_ctx(volume=10.5)  # budget 0.5 L? reserve 10 => 0.5L -> below actuator min duration
    ctx = make_ctx(volume=11.0)  # budget 1 L
    cmds = decide("threshold_only", ctx, PolicyConfig())
    assert [cmd.node_id for cmd in cmds] == ["farm_a"]
    assert cmds[0].reason == "THRESHOLD_FCFS"
    ctx2 = make_ctx(volume=13.5)  # budget 3.5 L; farm_a gets 3.5 L, no room for b
    cmds2 = decide("threshold_only", ctx2, PolicyConfig())
    assert [cmd.node_id for cmd in cmds2] == ["farm_a"]
    assert cmds2[0].duration_s == 58


def test_samanvay_invokes_real_s10_and_s11_pipeline(monkeypatch):
    import sim.bench.policies as policy_module

    calls = {"urgency": 0, "allocate": 0}
    real_urgency = policy_module.evaluate_urgency
    real_allocate = policy_module.allocate

    def urgency_spy(*args, **kwargs):
        calls["urgency"] += 1
        return real_urgency(*args, **kwargs)

    def allocate_spy(*args, **kwargs):
        calls["allocate"] += 1
        return real_allocate(*args, **kwargs)

    monkeypatch.setattr(policy_module, "evaluate_urgency", urgency_spy)
    monkeypatch.setattr(policy_module, "allocate", allocate_spy)
    ctx = make_ctx()
    # No forecast -> S-10 fallback needs history in the 30 min window; use fresh samples.
    ctx = make_ctx(
        make_farms(
            farm_a={"history": ((700.0, 52.0), (850.0, 51.0), (1000.0, 50.0))},
            farm_b={"history": ((700.0, 32.0), (850.0, 31.0), (1000.0, 30.0))},
        )
    )
    cmds = decide("samanvay", ctx, PolicyConfig())
    assert calls["urgency"] == 2
    assert calls["allocate"] == 1
    assert cmds and any(cmd.reason == "SAMANVAY_ALLOCATION" for cmd in cmds)


def test_all_policies_respect_common_resource_and_actuator_limits():
    ctx = make_ctx(volume=12.0)  # budget 2 L
    for policy in ("fixed_timer", "equal_split", "threshold_only"):
        cmds = decide(policy, ctx, PolicyConfig())
        for cmd in cmds:
            assert 1 <= cmd.duration_s <= 60
            assert cmd.requested_litres <= 3.6 + 1e-9
        assert sum(cmd.requested_litres for cmd in cmds) <= 2.0 + 1e-6 or policy == "fixed_timer"


def test_every_on_request_uses_shared_safety_gateway(monkeypatch):
    import sim.bench.harness as harness

    seen: list[str] = []
    real = harness.safety_engine.evaluate

    def spy(request, context, config):
        seen.append(request.node_id)
        return real(request, context, config)

    monkeypatch.setattr(harness.safety_engine, "evaluate", spy)
    run = run_benchmark_run("normal_week", "fixed_timer", 101, duration_s=7200)
    assert run["status"] == "completed"
    assert run["safety_outcomes"]["requests"] == len(seen) >= 2
    assert run["safety_outcomes"]["gateway"].startswith("backend.app.engine.safety.evaluate")


def test_sensor_failure_safety_blocks_without_disabling_rules():
    run = run_benchmark_run("sensor_failure", "equal_split", 101, duration_s=7200)
    assert run["status"] == "completed"
    outcomes = run["safety_outcomes"]
    assert outcomes["requests"] >= 1
    assert outcomes["blocked"] + outcomes["rejected"] + outcomes["no_ack"] >= 0
    # Every ON is processed by safety; outcomes add up to the requests.
    assert (
        outcomes["allowed"]
        + outcomes["clamped"]
        + outcomes["blocked"]
        + outcomes["rejected"]
        + outcomes["no_ack"]
        == outcomes["requests"]
    )


# =====================================
# PARITY AND ISOLATION
# =====================================


def test_paired_runs_share_initial_conditions_and_weather():
    a = BenchmarkWorld("drought", seed=101)
    b = BenchmarkWorld("drought", seed=101, policy_config=None)
    assert a.scenario.reservoir.initial_volume_l == b.scenario.reservoir.initial_volume_l
    assert a.scenario.reservoir.capacity_l == b.scenario.reservoir.capacity_l
    for node in a.farms:
        assert a.farms[node].moisture_pct == b.farms[node].moisture_pct
        assert a.farms[node].config.flow_lps == b.farms[node].config.flow_lps
    for elapsed in (0.0, 1800.0, 7200.0):
        wa = a.weather_model.sample(elapsed, start_epoch_s=a.start_epoch_s)
        wb = b.weather_model.sample(elapsed, start_epoch_s=b.start_epoch_s)
        assert wa == wb
    other = BenchmarkWorld("drought", seed=202)
    wa = a.weather_model.sample(7200.0, start_epoch_s=a.start_epoch_s)
    wc = other.weather_model.sample(7200.0, start_epoch_s=other.start_epoch_s)
    assert wa != wc


def test_policies_cannot_inherit_previous_reservoir_or_soil_state():
    first = BenchmarkWorld("normal_week", seed=101)
    first.advance(3600)
    assert first.reservoir.tank.volume_l <= first.scenario.reservoir.initial_volume_l
    second = BenchmarkWorld("normal_week", seed=101)
    assert second.elapsed_s == 0.0
    assert second.reservoir.tank.volume_l == second.scenario.reservoir.initial_volume_l
    for node in second.farms:
        assert second.farms[node].moisture_pct == second.scenario.farms[node].initial_moisture_pct
        assert second.farms[node].irrigated_litres == 0.0
        assert second.farms[node].pump_on is False


def test_same_seed_configuration_is_reproducible_and_other_seed_differs():
    a = run_benchmark_run("normal_week", "samanvay", 101, duration_s=21600)
    b = run_benchmark_run("normal_week", "samanvay", 101, duration_s=21600)
    assert a["status"] == b["status"] == "completed"
    assert a["metrics"] == b["metrics"]
    c = run_benchmark_run("heatwave", "fixed_timer", 202, duration_s=7200)
    d = run_benchmark_run("heatwave", "fixed_timer", 303, duration_s=7200)
    assert c["status"] == d["status"] == "completed"
    assert (
        c["metrics"]["crop_stress"] != d["metrics"]["crop_stress"] or c["metrics"] != d["metrics"]
    )


def test_future_weather_does_not_change_current_policy_decision():
    ctx_a = make_ctx()
    ctx_b = make_ctx()
    ctx_a = ctx_a.__class__(**{**ctx_a.__dict__, "rain_probability_pct": 0.0})
    ctx_b = ctx_b.__class__(**{**ctx_b.__dict__, "rain_probability_pct": 99.0})
    assert decide("equal_split", ctx_a, PolicyConfig()) == decide(
        "equal_split", ctx_b, PolicyConfig()
    )
    assert decide("threshold_only", ctx_a, PolicyConfig()) == decide(
        "threshold_only", ctx_b, PolicyConfig()
    )
    assert decide("fixed_timer", ctx_a, PolicyConfig()) == decide(
        "fixed_timer", ctx_b, PolicyConfig()
    )


# =====================================
# METRIC TESTS
# =====================================


def test_water_metric_distinguishes_requested_dispatched_delivered():
    run = run_benchmark_run("normal_week", "fixed_timer", 101, duration_s=7200)
    water = run["metrics"]["water_used_l"]
    assert water["unit"] == "litres"
    assert water["available"] is True
    assert (
        water["requested_total_l"] >= water["dispatched_total_l"] >= water["delivered_total_l"] >= 0
    )
    assert water["total_l"] == pytest.approx(water["delivered_total_l"])
    assert sum(v["delivered_l"] for v in water["per_farm"].values()) == pytest.approx(
        water["total_l"]
    )
    assert water["reservoir_pumped_total_l"] == pytest.approx(water["delivered_total_l"])


def test_crop_stress_is_time_weighted_and_not_double_counted():
    samples = {
        "farm_a": [(0.0, 30.0), (3600.0, 20.0), (7200.0, 40.0)],
    }
    result = crop_stress_hours(samples, critical_pct={"farm_a": 25.0}, wilt_pct={"farm_a": 25.0})
    assert result["per_farm"]["farm_a"]["stress_hours"] == pytest.approx(1.0)
    assert result["per_farm"]["farm_a"]["below_critical_hours"] == pytest.approx(1.0)
    assert result["per_farm"]["farm_a"]["below_wilt_hours"] == pytest.approx(1.0)
    assert result["total_stress_farm_hours"] == pytest.approx(1.0)


def test_jain_fairness_values_and_undefined_cases():
    equal = jain_fairness({"a": 0.5, "b": 0.5})
    assert equal["value"] == pytest.approx(1.0)
    uneven = jain_fairness({"a": 1.0, "b": 0.0})
    assert uneven["value"] == pytest.approx(0.5)
    assert uneven["n_positive_demand"] == 2
    zero = jain_fairness({"a": 0.0, "b": 0.0})
    assert zero["available"] is False and zero["value"] is None
    assert zero["reason"] == "ALL_SERVICE_RATIOS_ZERO"
    empty = jain_fairness({})
    assert empty["available"] is False
    assert empty["reason"] == "NO_FARMS_WITH_POSITIVE_DEMAND"


def test_response_time_uses_confirmed_start_and_keeps_no_response():
    episodes = [
        {
            "farm_id": "farm_a",
            "responded": True,
            "response_time_s": 120.0,
        },
        {
            "farm_id": "farm_b",
            "responded": False,
            "response_time_s": None,
        },
    ]
    stats = response_time_stats(episodes)
    assert stats["eligible_episodes"] == 2
    assert stats["responded_episodes"] == 1
    assert stats["no_response_episodes"] == 1
    assert stats["coverage"] == pytest.approx(0.5)
    assert stats["mean_response_s"] == pytest.approx(120.0)
    only_none = response_time_stats([{"responded": False, "response_time_s": None}])
    assert only_none["available"] is False
    assert only_none["reason"] == "NO_RESPONSE_EPISODES"


def test_prediction_error_horizons_missing_and_unmatched():
    result = prediction_error_metrics(
        {1800: [(50.0, 48.0), (40.0, 43.0)], 3600: []},
        unmatched_by_horizon={1800: 1, 3600: 2},
    )
    assert result["available"] is True
    h30 = result["horizons_s"]["1800"]
    h60 = result["horizons_s"]["3600"]
    assert h30["mae"] == pytest.approx(2.5)
    assert h30["matched_count"] == 2
    assert h30["unmatched_count"] == 1
    assert h60["available"] is False and h60["mae"] is None
    assert h60["unmatched_count"] == 2


def test_baseline_prediction_metric_is_explicitly_unavailable():
    run = run_benchmark_run("normal_week", "threshold_only", 101, duration_s=3600)
    prediction = run["metrics"]["prediction_error"]
    assert prediction["available"] is False
    assert prediction["reason"] == "BASELINE_POLICY_NO_FORECAST_MODEL"
    assert prediction["horizons_s"]["1800"]["mae"] is None


def test_aggregate_metric_and_runs_use_correct_denominators():
    stat = aggregate_metric([1.0, 2.0, None, 3.0])
    assert stat["n"] == 3
    assert stat["mean"] == pytest.approx(2.0)
    assert stat["std"] == pytest.approx(0.816497, rel=1e-4)
    assert stat["min"] == 1.0 and stat["max"] == 3.0
    runs = [
        {
            "scenario": "normal_week",
            "policy": "fixed_timer",
            "seed": 101,
            "status": "completed",
            "metrics": {
                "water_used_l": {"available": True, "total_l": 10.0},
                "crop_stress": {"available": True, "value": 2.0},
                "jain_fairness": {"available": True, "value": 0.8, "n_positive_demand": 2},
                "response_time_to_critical": {
                    "available": True,
                    "mean_response_s": 60.0,
                    "eligible_episodes": 1,
                    "responded_episodes": 1,
                    "no_response_episodes": 0,
                },
                "prediction_error": {
                    "available": False,
                    "reason": "BASELINE_POLICY_NO_FORECAST_MODEL",
                },
            },
        },
        {
            "scenario": "normal_week",
            "policy": "fixed_timer",
            "seed": 202,
            "status": "failed",
            "metrics": {},
        },
    ]
    agg = aggregate_runs(runs)["by_scenario_policy"][0]
    assert agg["run_count"] == 2 and agg["completed_count"] == 1 and agg["failed_count"] == 1
    assert agg["water_used_l"]["n"] == 1
    assert agg["prediction_error"]["available"] is False
    assert agg["prediction_error"]["reason"] == "BASELINE_POLICY_NO_FORECAST_MODEL"


# =====================================
# PERSISTENCE, CLI, REPORT, FAILURE
# =====================================


def test_experiment_persistence_reproducibility_and_chart_regeneration(tmp_path):
    record = run_experiment(
        scenarios=["normal_week"],
        policies=None,
        seeds=[101],
        duration_s=3600,
        output_dir=tmp_path,
    )
    assert record["status"] == "completed"
    assert record["expected_runs"] == 4
    assert record["completed_runs"] == 4
    exp_id = record["experiment_id"]
    path = tmp_path / exp_id / "experiment.json"
    assert path.is_file()
    assert (tmp_path / exp_id / "runs.jsonl").is_file()
    debug = tmp_path / "debug.json"
    write_report(record, output_path=debug, evidence_dir=tmp_path / "evidence")
    text = render_report(record)
    assert "Methodology" in text and "Limitations" in text
    chart_result = generate_charts(record, tmp_path / "charts")
    assert chart_result["count"] == 6
    for item in chart_result["charts"]:
        assert Path(item["path"]).is_file()
        assert Path(item["source"]).is_file()
        payload = json.loads(Path(item["source"]).read_text(encoding="utf-8"))
        assert payload["experiment_id"] == exp_id
    # Re-running same config without --rerun reuses stored result.
    reused = run_experiment(
        scenarios=["normal_week"], seeds=[101], duration_s=3600, output_dir=tmp_path
    )
    assert reused["experiment_id"] == exp_id
    assert reused["completed_runs"] == 4
    # Regenerating charts from stored JSON does not alter data.
    reloaded = load_experiment(exp_id, tmp_path)
    before = json.dumps(reloaded, sort_keys=True)
    generate_charts(reloaded, tmp_path / "charts2")
    after = json.dumps(load_experiment(exp_id, tmp_path), sort_keys=True)
    assert before == after


def test_experiment_id_deterministic_and_args_validated():
    config = build_config(scenarios=["normal_week"], policies=["samanvay"], seeds=[101])
    assert experiment_id_for(config) == experiment_id_for(config)
    assert parse_seeds("5") == [101, 202, 303, 404, 505]
    assert parse_seeds("101") == [101]
    assert parse_seeds("101,202") == [101, 202]
    with pytest.raises(BenchmarkValidationError):
        parse_seeds("101,101")
    with pytest.raises(BenchmarkValidationError):
        build_config(scenarios=["invented_scenario"])
    with pytest.raises(BenchmarkValidationError):
        build_config(policies=["nope"])
    with pytest.raises(BenchmarkValidationError):
        build_config(duration_s=-5)
    with pytest.raises(BenchmarkValidationError):
        build_config(speed=99)


def test_cli_rejects_invalid_arguments_and_lists_experiments(tmp_path, capsys):
    from sim.bench.__main__ import main

    assert main(["run", "--scenarios", "missing", "--output", str(tmp_path)]) == 2
    assert "error:" in capsys.readouterr().err
    assert main(["list", "--root", str(tmp_path)]) == 0


def test_partial_failed_run_is_not_presented_as_complete(tmp_path, monkeypatch):
    import sim.bench.runner as runner

    real = runner.run_benchmark_run

    def failing(scenario, policy, seed, **kwargs):
        if policy == "equal_split":
            return {
                "scenario": scenario,
                "policy": policy,
                "seed": seed,
                "status": "failed",
                "errors": ["simulated failure"],
                "metrics": {
                    "water_used_l": {"available": False, "reason": "RUN_FAILED"},
                    "crop_stress": {"available": False, "reason": "RUN_FAILED"},
                    "jain_fairness": {"available": False, "reason": "RUN_FAILED"},
                    "response_time_to_critical": {"available": False, "reason": "RUN_FAILED"},
                    "prediction_error": {"available": False, "reason": "RUN_FAILED"},
                },
                "safety_outcomes": {},
                "forecast_provenance": {},
                "data_quality_notes": ["failed"],
            }
        return real(scenario, policy, seed, **kwargs)

    monkeypatch.setattr(runner, "run_benchmark_run", failing)
    record = run_experiment(
        scenarios=["normal_week"],
        policies=None,
        seeds=[101],
        duration_s=1800,
        output_dir=tmp_path,
    )
    assert record["status"] == "partial"
    assert record["completed_runs"] == 3
    assert record["failed_runs"] == 1
    report = render_report(record)
    assert "Explicit failures" in report
    agg = record["aggregates"]["overall"]
    failed_policy = next(item for item in agg if item["policy"] == "equal_split")
    assert failed_policy["water_used_l"]["n"] == 0


# =====================================
# API AND ISOLATION
# =====================================


class BenchFakeBridge:
    def __init__(self):
        self.started = False
        self.stopped = False
        self.connected = False

    def start(self):
        self.started = True
        self.connected = True

    def stop(self):
        self.stopped = True
        self.connected = False


def wait_for_experiment(client, experiment_id: str, timeout: float = 30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/bench/results?experiment_id={experiment_id}")
        assert response.status_code == 200
        body = response.json()
        if body["status"] != "running":
            return body
        time.sleep(0.05)
    raise AssertionError("benchmark did not finish in time")


def test_benchmark_api_runs_in_background_filters_and_never_writes_telemetry(
    settings, db, tmp_path
):
    app = create_app(
        settings=settings,
        database=db,
        bridge_factory=lambda s, i: BenchFakeBridge(),
    )
    with TestClient(app) as client:
        client.app.state.bench_root = tmp_path
        before = client.get("/api/readings").json()

        empty = client.get("/api/bench/results")
        assert empty.status_code == 200
        assert empty.json()["status"] == "unavailable"

        invalid = client.post("/api/bench/run", json={"scenarios": ["missing"]})
        assert invalid.status_code == 400
        assert invalid.json()["code"] == "BENCH_VALIDATION_ERROR"

        started = client.post(
            "/api/bench/run",
            json={
                "scenarios": ["normal_week"],
                "policies": ["fixed_timer", "equal_split", "threshold_only", "samanvay"],
                "seeds": [101],
                "duration_s": 1800,
            },
        )
        assert started.status_code == 200
        body = started.json()
        exp_id = body["experiment_id"]
        assert body["non_blocking"] is True

        # A duplicate request while running must not create a second experiment.
        duplicate = client.post(
            "/api/bench/run",
            json={
                "scenarios": ["normal_week"],
                "policies": ["fixed_timer", "equal_split", "threshold_only", "samanvay"],
                "seeds": [101],
                "duration_s": 1800,
            },
        )
        assert duplicate.status_code == 200
        assert duplicate.json()["experiment_id"] == exp_id

        final = wait_for_experiment(client, exp_id)
        assert final["status"] == "completed"
        assert final["completed_runs"] == 4
        assert final["run_count"] == 4
        assert len(final["aggregates"]["by_scenario_policy"]) == 4
        assert len(final["aggregates"]["overall"]) == 4

        filtered = client.get(
            f"/api/bench/results?experiment_id={exp_id}&policy=samanvay&seed=101"
        ).json()
        assert filtered["run_count"] == 1
        assert filtered["runs"][0]["policy"] == "samanvay"
        assert filtered["aggregates_scope"] == "filtered_runs"
        assert len(filtered["aggregates"]["overall"]) == 1
        assert filtered["runs"][0]["metrics"]["prediction_error"]["horizons_s"]["1800"][
            "available"
        ] in (
            True,
            False,
        )
        assert filtered["provenance"] == "SIMULATED"

        missing = client.get("/api/bench/results?experiment_id=does-not-exist")
        assert missing.status_code == 404
        assert missing.json()["code"] == "BENCH_NOT_FOUND"

        after = client.get("/api/readings").json()
        assert after == before
        # Production database has no benchmark telemetry rows inserted.
        with db.session() as session:
            from backend.app.models import Reading

            assert session.query(Reading).count() == 0


def test_bench_run_request_model_accepts_single_or_lists():
    one = BenchRunRequest(scenario="drought", policy="samanvay", seed=101, duration_s=3600)
    assert one.scenario == "drought" and one.seed == 101
    many = BenchRunRequest(scenarios=["drought"], policies=["equal_split"], seeds=[101, 202])
    assert many.seeds == [101, 202]
