"""S-13 sandbox: physics, reservoir, weather, sensor, clock and determinism."""

from __future__ import annotations

import math

import yaml

from sim.engine.clock import ClockError, SimulationClock, validate_speed
from sim.engine.farm import FarmConfig, FarmSimulator
from sim.engine.faults import FaultError, FaultSpec, FaultTimeline
from sim.engine.random import derive_seed, stream
from sim.engine.reservoir import ReservoirConfig, ReservoirSimulator
from sim.engine.sensor import ReservoirSensorConfig, SoilSensor, SoilSensorConfig
from sim.engine.soil import SoilModel, SoilModelError
from sim.engine.tank import RefillEvent, ReservoirTank, TankError
from sim.engine.weather import Heatwave, RainEvent, RainForecast, WeatherConfig, WeatherModel
from sim.runtime import SimulationRuntime
from sim.scenarios import SCENARIO_DIR, Scenario, ScenarioSettings, list_scenarios, load_scenario


def make_scenario(base: str = "heatwave", **overrides) -> Scenario:
    data = yaml.safe_load((SCENARIO_DIR / f"{base}.yaml").read_text(encoding="utf-8"))
    data.update(overrides)
    return Scenario(ScenarioSettings.model_validate(data))


# =====================================
# SOIL PHYSICS
# =====================================


def test_soil_drying_one_hour_matches_equation():
    model = SoilModel(k_per_hour=0.1, m_min=15.0)
    # dm/dt = -0.1 * (1 + 0.04*(25-25)) * (50-15) = -3.5 pct/h
    assert model.derivative(50.0, 25.0) == -3.5
    assert model.step(50.0, dt_seconds=3600.0, air_temp_c=25.0) == 46.5


def test_higher_temperature_dries_faster_and_lower_bound_applies():
    model = SoilModel(k_per_hour=0.08, m_min=15.0)
    cool = model.temperature_factor(20.0)
    warm = model.temperature_factor(35.0)
    assert cool < 1.0 < warm
    assert warm == 1.0 + 0.04 * (35.0 - 25.0)
    # Extreme cold is bounded at the documented lower limit.
    assert model.temperature_factor(-200.0) == model.min_temp_factor
    assert model.drying_rate(40.0, -200.0) < 0.0


def test_lower_equilibrium_stops_drying():
    model = SoilModel(k_per_hour=0.08, m_min=15.0)
    assert model.derivative(15.0, 25.0) == 0.0
    below = model.step(10.0, dt_seconds=60.0, air_temp_c=25.0)
    # Below m_min the term is positive: soil relaxes toward m_min, not down.
    assert below > 10.0


def test_moisture_bounds_are_enforced():
    model = SoilModel(k_per_hour=0.1, m_min=15.0, flow_lps=10.0, pct_per_litre=5.0)
    wet = model.step(50.0, dt_seconds=3600.0, air_temp_c=25.0, pump_on=True)
    assert wet == 100.0
    dry_model = SoilModel(k_per_hour=5.0, m_min=0.0)
    moisture = 1.0
    for _ in range(3600):
        moisture = dry_model.step(moisture, dt_seconds=1.0, air_temp_c=25.0)
        assert 0.0 <= moisture <= 100.0 and math.isfinite(moisture)
    assert 0.0 <= moisture < 0.01


def test_irrigation_gain_matches_units_and_stops_with_pump():
    model = SoilModel(k_per_hour=0.08, m_min=15.0, flow_lps=0.06, pct_per_litre=2.0)
    assert model.irrigation_gain_pct_per_hour == 0.06 * 2.0 * 3600.0
    # 60 s of pumping adds flow * pct_per_litre * 60 = 7.2 percentage points.
    off = model.step(40.0, dt_seconds=60.0, air_temp_c=25.0, pump_on=False)
    on = model.step(40.0, dt_seconds=60.0, air_temp_c=25.0, pump_on=True)
    assert math.isclose(on - off, 0.06 * 2.0 * 60.0, rel_tol=1e-9)


def test_partial_pump_step_uses_active_seconds():
    model = SoilModel(k_per_hour=0.08, m_min=15.0, flow_lps=0.06, pct_per_litre=2.0)
    full = model.step(
        40.0, dt_seconds=10.0, air_temp_c=25.0, pump_on=True, pump_active_seconds=10.0
    )
    half = model.step(
        40.0, dt_seconds=10.0, air_temp_c=25.0, pump_on=True, pump_active_seconds=5.0
    )
    off = model.step(40.0, dt_seconds=10.0, air_temp_c=25.0, pump_on=False)
    assert off < half < full


def test_rain_increases_moisture_by_configured_assumption():
    model = SoilModel(k_per_hour=0.08, m_min=15.0, rain_gain_pct_per_hour_per_mm=2.0)
    dry = model.step(40.0, dt_seconds=3600.0, air_temp_c=25.0, rain_mm_per_hour=0.0)
    wet = model.step(40.0, dt_seconds=3600.0, air_temp_c=25.0, rain_mm_per_hour=3.0)
    assert wet > dry
    assert math.isclose(wet - dry, 3.0 * 2.0, rel_tol=1e-9)


def test_invalid_soil_configuration_is_rejected():
    for kwargs in (
        {"k_per_hour": 0.0},
        {"m_min": 100.0},
        {"flow_lps": -1.0},
        {"pct_per_litre": -1.0},
        {"min_temp_factor": 0.0},
    ):
        try:
            SoilModel(**kwargs)
        except SoilModelError:
            continue
        raise AssertionError(f"expected SoilModelError for {kwargs}")


def test_different_farms_keep_independent_state():
    weather = WeatherModel().sample(0.0)
    a = FarmSimulator(FarmConfig("farm_a", initial_moisture_pct=40.0), seed=1)
    b = FarmSimulator(FarmConfig("farm_b", initial_moisture_pct=70.0), seed=1)
    for _ in range(60):
        a.step(
            now=100.0,
            elapsed_s=1.0,
            dt_s=1.0,
            weather=weather,
            reservoir_volume_l=100.0,
            reservoir_capacity_l=500.0,
        )
        b.step(
            now=100.0,
            elapsed_s=1.0,
            dt_s=1.0,
            weather=weather,
            reservoir_volume_l=100.0,
            reservoir_capacity_l=500.0,
        )
    assert a.moisture_pct != b.moisture_pct
    assert a.moisture_pct < 40.0 < 70.0
    assert b.moisture_pct < 70.0


def test_runtime_irrigation_raises_moisture_and_stops_after_done():
    scenario = make_scenario(
        "heatwave",
        duration_s=200.0,
        active_farms=["farm_a"],
        farms={"farm_a": yaml.safe_load(
            (SCENARIO_DIR / "heatwave.yaml").read_text(encoding="utf-8")
        )["farms"]["farm_a"]},
        faults=[],
    )
    rt = SimulationRuntime(scenario, speed=1)
    rt.start()
    rt.advance_virtual(10)
    farm = rt.farms["farm_a"]
    before = farm.moisture_pct
    rt.deliver(
        "samanvay/irrigation/farm_a/cmd",
        '{"v":1,"cmd_id":"c-1","node_id":"farm_a","actuator":"pump",'
        '"command":"on","duration_s":30}',
    )
    rt.advance_virtual(25)
    pumped_moisture = farm.moisture_pct
    assert pumped_moisture > before
    rt.advance_virtual(10)
    assert farm.pump_on is False
    after_done = farm.moisture_pct
    rt.advance_virtual(10)
    # After completion the pump is off: irrigation gain stops, drying resumes.
    assert farm.moisture_pct < after_done
    acks = [m for m in rt.published if m["topic"].endswith("/ack")]
    assert any('"state":"done"' in m["payload"] for m in acks)
    assert farm.irrigated_litres > 0.0


# =====================================
# RESERVOIR
# =====================================


def test_pumped_volume_decreases_tank_and_refill_increases():
    tank = ReservoirTank(capacity_l=100.0, volume_l=50.0)
    before = tank.volume_l
    tank.step(dt_seconds=60.0, elapsed_s=0.0, pumped_lps=0.5)
    assert math.isclose(tank.volume_l, before - 30.0)

    tank2 = ReservoirTank(capacity_l=100.0, volume_l=50.0, constant_refill_lps=0.5)
    tank2.step(dt_seconds=60.0, elapsed_s=0.0)
    assert math.isclose(tank2.volume_l, 80.0)


def test_scheduled_refill_and_rain_refill_work():
    tank = ReservoirTank(
        capacity_l=100.0,
        volume_l=10.0,
        refill_events=(RefillEvent(start_s=10.0, duration_s=20.0, rate_lps=1.0),),
        rain_litres_per_mm=10.0,
    )
    tank.step(dt_seconds=15.0, elapsed_s=10.0)  # inside refill window
    assert math.isclose(tank.volume_l, 25.0)
    tank.step(dt_seconds=3600.0, elapsed_s=100.0, rain_mm_per_hour=10.0)
    assert math.isclose(tank.volume_l, 100.0)  # capped at capacity
    assert tank.spilled_total_l > 0.0
    assert tank.rain_total_l == 100.0


def test_empty_tank_stays_zero_and_full_never_exceeds_capacity():
    empty = ReservoirTank(capacity_l=100.0, volume_l=1.0)
    result = empty.step(dt_seconds=60.0, elapsed_s=0.0, pumped_lps=1.0)
    assert empty.volume_l == 0.0
    assert math.isclose(result["shortfall_l"], 59.0)
    assert math.isclose(empty.shortfall_total_l, 59.0)

    full = ReservoirTank(capacity_l=100.0, volume_l=99.0, constant_refill_lps=10.0)
    full.step(dt_seconds=60.0, elapsed_s=0.0)
    assert full.volume_l == 100.0
    assert full.spilled_total_l > 0.0


def test_simultaneous_pumps_and_mass_balance_reconcile():
    tank = ReservoirTank(capacity_l=500.0, volume_l=200.0, constant_refill_lps=0.01)
    for second in range(120):
        tank.step(dt_seconds=1.0, elapsed_s=second, pumped_lps=0.06 + 0.06)
    balance = tank.mass_balance()
    assert balance["pumped_total_l"] > 0.0
    assert abs(balance["residual_l"]) < 1e-6
    assert math.isclose(balance["expected_volume_l"], balance["actual_volume_l"])


def test_invalid_tank_and_flow_configuration_rejected():
    for kwargs in (
        {"capacity_l": 0.0},
        {"capacity_l": 100.0, "volume_l": 101.0},
        {"constant_refill_lps": -1.0},
        {"capacity_l": 100.0, "rain_litres_per_mm": -1.0},
    ):
        try:
            ReservoirTank(**kwargs)
        except TankError:
            continue
        raise AssertionError(f"expected TankError for {kwargs}")
    tank = ReservoirTank()
    try:
        tank.step(dt_seconds=1.0, elapsed_s=0.0, pumped_lps=-1.0)
    except TankError:
        return
    raise AssertionError("negative pumped flow must be rejected")


# =====================================
# WEATHER
# =====================================


def test_daily_temperature_curve_has_configured_range():
    cfg = WeatherConfig(
        min_temp_c=18.0, max_temp_c=32.0, min_hour=4.0, daily_variation_c=0.0
    )
    model = WeatherModel(cfg, seed=1)
    temps = [model.sample(h * 3600.0).air_temp_c for h in range(24)]
    assert max(temps) == 32.0
    assert min(temps) == 18.0
    assert temps[4] == 18.0
    assert temps[16] == 32.0


def test_heatwave_increases_temperature_and_rain_events_are_actual():
    cfg = WeatherConfig(
        min_temp_c=20.0,
        max_temp_c=30.0,
        min_hour=4.0,
        daily_variation_c=0.0,
        heatwaves=(Heatwave(start_s=3600.0, duration_s=7200.0, temp_delta_c=10.0),),
        rain_events=(RainEvent(start_s=0.0, duration_s=600.0, intensity_mm_per_hour=5.0),),
        forecasts=(RainForecast(start_s=0.0, duration_s=3600.0, probability_pct=80.0),),
    )
    model = WeatherModel(cfg, seed=1)
    baseline = model.sample(20000.0)
    hot = model.sample(4000.0)
    assert hot.heatwave is True
    assert hot.air_temp_c >= baseline.air_temp_c + 8.0
    rain = model.sample(300.0)
    assert rain.rain_mm_per_hour == 5.0
    assert rain.forecast_probability_pct == 80.0
    # Forecast window overlaps, but outside the rain event there is no rain.
    dry = model.sample(1200.0)
    assert dry.forecast_probability_pct == 80.0
    assert dry.rain_mm_per_hour == 0.0


def test_weather_is_reproducible_and_seed_sensitive():
    cfg = WeatherConfig(daily_variation_c=2.0, min_temp_c=18.0, max_temp_c=32.0)
    a = WeatherModel(cfg, seed=7)
    b = WeatherModel(cfg, seed=7)
    c = WeatherModel(cfg, seed=8)
    samples_a = [a.sample(day * 86400.0 + 43200.0).air_temp_c for day in range(5)]
    samples_b = [b.sample(day * 86400.0 + 43200.0).air_temp_c for day in range(5)]
    samples_c = [c.sample(day * 86400.0 + 43200.0).air_temp_c for day in range(5)]
    assert samples_a == samples_b
    assert samples_a != samples_c


# =====================================
# SENSORS
# =====================================


def test_soil_sensor_raw_response_and_reverse_conversion():
    cfg = SoilSensorConfig(
        dry_reference_raw=3200, wet_reference_raw=1200, noise_sigma_pct=0.0
    )
    sensor = SoilSensor(node_id="farm_a", config=cfg, seed=1)
    assert cfg.moisture_to_raw(0.0) == 3200
    assert cfg.moisture_to_raw(100.0) == 1200
    mid = cfg.moisture_to_raw(42.0)
    assert math.isclose(cfg.raw_to_moisture(mid), 42.0, abs_tol=0.1)
    assert sensor.read(42.0, elapsed_s=0.0) == mid


def test_soil_sensor_noise_is_seeded_and_different_seeds_differ():
    cfg = SoilSensorConfig(noise_sigma_pct=1.0)
    a = SoilSensor("farm_a", cfg, seed=11)
    b = SoilSensor("farm_a", cfg, seed=11)
    c = SoilSensor("farm_a", cfg, seed=12)
    values_a = [a.read(50.0, elapsed_s=0.0, sample_index=i) for i in range(5)]
    values_b = [b.read(50.0, elapsed_s=0.0, sample_index=i) for i in range(5)]
    values_c = [c.read(50.0, elapsed_s=0.0, sample_index=i) for i in range(5)]
    assert values_a == values_b
    assert values_a != values_c


def test_sensor_drift_moves_reading_away_from_truth():
    cfg = SoilSensorConfig(noise_sigma_pct=0.0, drift_pct_per_hour=2.0)
    sensor = SoilSensor("farm_a", cfg, seed=1)
    fresh = sensor.read(50.0, elapsed_s=0.0)
    later = sensor.read(50.0, elapsed_s=3600.0 * 5)
    fresh_pct = cfg.raw_to_moisture(fresh)
    later_pct = cfg.raw_to_moisture(later)
    assert math.isclose(fresh_pct, 50.0, abs_tol=0.1)
    assert math.isclose(later_pct, 60.0, abs_tol=0.1)


def test_stuck_sensor_holds_emitted_value_while_truth_changes():
    scenario = make_scenario(
        "sensor_failure",
        duration_s=1800.0,
        faults=[{
            "id": "stuck",
            "type": "STUCK_SENSOR",
            "node_id": "farm_a",
            "sensor": "soil_raw",
            "start_s": 0.0,
            "duration_s": 400.0,
        }],
    )
    rt = SimulationRuntime(scenario, speed=1)
    rt.start()
    rt.advance_virtual(120)
    raw_values = [
        int(m["payload"].split('"soil_raw":')[1].split(",")[0])
        for m in rt.published
        if m["topic"].endswith("/farm_a/telemetry")
    ]
    assert len(raw_values) >= 5
    assert len(set(raw_values)) == 1
    truth_changed = rt.farms["farm_a"].moisture_pct
    assert truth_changed < 44.0
    rt.advance_virtual(400)
    later = [
        int(m["payload"].split('"soil_raw":')[1].split(",")[0])
        for m in rt.published
        if m["topic"].endswith("/farm_a/telemetry")
    ]
    assert len(set(later[-3:])) > 1


def test_spike_stays_in_contract_range_and_recovers():
    scenario = make_scenario(
        "sensor_failure",
        duration_s=600.0,
        faults=[{
            "id": "spike",
            "type": "SPIKE",
            "node_id": "farm_a",
            "sensor": "soil_raw",
            "start_s": 10.0,
            "duration_s": 200.0,
            "params": {"offset_raw": 800, "every_s": 100, "spike_seconds": 5},
        }],
    )
    rt = SimulationRuntime(scenario, speed=1)
    rt.start()
    rt.advance_virtual(150)
    from backend.app.schemas import FarmTelemetry

    values = []
    for message in rt.published:
        if message["topic"].endswith("/farm_a/telemetry"):
            payload = FarmTelemetry.model_validate_json(message["payload"])
            values.append(payload.soil_raw)
    assert all(0 <= value <= 4095 for value in values)
    assert max(values) - min(values) > 500
    after_values = values[-2:]
    assert all(value is not None for value in after_values)


def test_missing_sensor_uses_null_and_error_identifier():
    scenario = make_scenario(
        "sensor_failure",
        duration_s=100.0,
        faults=[{
            "id": "missing",
            "type": "SPIKE",
            "node_id": "farm_a",
            "sensor": "soil_raw",
            "start_s": 0.0,
            "duration_s": 50.0,
            "params": {"out_of_range": True},
        }],
    )
    rt = SimulationRuntime(scenario, speed=1)
    rt.start()
    rt.advance_virtual(30)
    payload = rt.farms["farm_a"].build_telemetry(
        elapsed_s=5.0, weather=rt.last_weather
    )
    assert payload["soil_raw"] is None
    assert "soil_raw" in payload["err"]
    assert rt.farms["farm_a"].validate_telemetry(payload)
    rt.advance_virtual(60)
    recovered = rt.farms["farm_a"].build_telemetry(
        elapsed_s=80.0, weather=rt.last_weather
    )
    assert recovered["soil_raw"] is not None
    assert recovered["err"] == []


def test_reservoir_sensor_geometry_is_linear_and_explicit():
    cfg = ReservoirSensorConfig(
        empty_distance_cm=200.0, full_distance_cm=20.0, noise_sigma_cm=0.0
    )
    sensor = ReservoirSimulator(
        ReservoirConfig(capacity_l=100.0, initial_volume_l=50.0, sensor=cfg), seed=1
    )
    assert sensor.build_telemetry(
        elapsed_s=0.0, weather=WeatherModel().sample(0.0), weather_model=WeatherModel()
    )["dist_cm"] == 110.0
    sensor.tank.volume_l = 0.0
    assert sensor.build_telemetry(
        elapsed_s=0.0, weather=WeatherModel().sample(0.0), weather_model=WeatherModel()
    )["dist_cm"] == 200.0


# =====================================
# CLOCK / ACCELERATION / DETERMINISM
# =====================================


def test_clock_speed_bounds_and_wall_conversion():
    clock = SimulationClock(start_epoch=1000.0, speed=60.0)
    assert validate_speed(1) == 1.0
    assert validate_speed(60) == 60.0
    for bad in (0.5, 61.0, "fast"):
        try:
            validate_speed(bad)
        except ClockError:
            continue
        raise AssertionError(f"expected ClockError for {bad!r}")
    clock.advance_wall(1.0)
    assert clock.elapsed == 60.0
    clock.set_speed(1.0)
    clock.advance_wall(0.5)
    assert clock.elapsed == 60.0  # whole seconds only
    clock.advance_wall(0.5)
    assert clock.elapsed == 61.0


def test_clock_pause_resume_stop_reset():
    clock = SimulationClock(start_epoch=5000.0, speed=10.0)
    clock.step(5.0)
    assert clock.elapsed == 5.0
    clock.pause()
    assert clock.step(10.0) == 0.0
    assert clock.advance_wall(2.0) == 0.0
    clock.resume()
    assert clock.step(1.0) == 1.0
    clock.stop()
    try:
        clock.resume()
    except ClockError:
        pass
    else:
        raise AssertionError("stopped clock cannot resume")
    clock.reset()
    assert clock.elapsed == 0.0
    assert clock.running


def test_pause_freezes_physics_pumps_faults_and_virtual_time():
    scenario = make_scenario(
        "heatwave",
        duration_s=500.0,
        faults=[{
            "id": "f1",
            "type": "DROPPED_NODE",
            "node_id": "farm_b",
            "start_s": 100.0,
            "duration_s": 50.0,
        }],
    )
    rt = SimulationRuntime(scenario, speed=60)
    rt.start()
    rt.deliver(
        "samanvay/irrigation/farm_a/cmd",
        '{"v":1,"cmd_id":"p","node_id":"farm_a","actuator":"pump",'
        '"command":"on","duration_s":60}',
    )
    rt.advance_virtual(30)
    rt.pause()
    snapshot = (
        rt.clock.now,
        rt.farms["farm_a"].moisture_pct,
        rt.farms["farm_a"].pump_deadline,
        len(rt.published),
    )
    assert rt.advance_wall(1.0) == 0.0
    assert (
        rt.clock.now,
        rt.farms["farm_a"].moisture_pct,
        rt.farms["farm_a"].pump_deadline,
        len(rt.published),
    ) == snapshot
    rt.resume()
    rt.advance_virtual(30)
    assert rt.farms["farm_a"].pump_on is False


def test_one_x_and_sixty_x_produce_identical_virtual_results():
    scenario = make_scenario("heatwave", duration_s=400.0)

    def run(speed: float) -> dict:
        rt = SimulationRuntime(scenario, speed=speed)
        rt.start()
        # Deterministic virtual stepping yields the same result regardless of
        # the configured acceleration factor.
        rt.advance_virtual(300)
        return {
            "elapsed": rt.clock.elapsed,
            "moisture": {
                node_id: round(farm.moisture_pct, 9)
                for node_id, farm in rt.farms.items()
            },
            "volume": round(rt.reservoir.tank.volume_l, 9),
            "published": [
                (m["topic"], m["payload"])
                for m in rt.published
            ],
        }

    slow = run(1.0)
    fast = run(60.0)
    assert slow == fast


def test_same_seed_is_reproducible_and_different_seed_differs():
    scenario = make_scenario("normal_week", duration_s=600.0)

    def telemetry(seed: int) -> list[str]:
        rt = SimulationRuntime(scenario, seed=seed, speed=60)
        rt.start()
        rt.advance_virtual(120)
        return [m["payload"] for m in rt.published if m["topic"].endswith("/farm_a/telemetry")]

    assert telemetry(42) == telemetry(42)
    assert telemetry(42) != telemetry(43)


def test_seed_streams_are_stable_and_independent():
    assert derive_seed(42, "farm_a", "sensor") == derive_seed(42, "farm_a", "sensor")
    assert derive_seed(42, "farm_a", "sensor") != derive_seed(42, "farm_b", "sensor")
    a = stream(42, "farm_a", "sensor").random()
    b = stream(42, "farm_b", "sensor").random()
    assert a != b


def test_all_five_scenarios_load_and_define_provenance():
    scenarios = list_scenarios()
    ids = {item["id"] for item in scenarios}
    assert ids == {
        "normal_week",
        "drought",
        "heatwave",
        "rain_forecast",
        "sensor_failure",
        "reservoir_depletion",
        "reservoir_drought",
        "reservoir_refill",
        "reservoir_no_consumption",
        "reservoir_sensor_failure",
    }
    for item in scenarios:
        assert item["provenance"] == "SIMULATED"
        assert item["active_farms"] == ["farm_a", "farm_b"]
        assert "reservoir" in item["active_nodes"]
        assert item["seed"] is not None and item["duration_s"] > 0
        loaded = load_scenario(item["id"])
        assert loaded.provenance == "SIMULATED"
        assert loaded.farms.keys() == {"farm_a", "farm_b"}


def test_four_active_farms_supported_only_when_explicitly_requested():
    data = yaml.safe_load((SCENARIO_DIR / "heatwave.yaml").read_text(encoding="utf-8"))
    data["active_farms"] = ["farm_a", "farm_b", "farm_c", "farm_d"]
    data["farms"]["farm_c"] = data["farms"]["farm_a"]
    data["farms"]["farm_d"] = data["farms"]["farm_b"]
    scenario = Scenario(ScenarioSettings.model_validate(data))
    rt = SimulationRuntime(scenario, speed=1)
    rt.start()
    rt.advance_virtual(15)
    topics = {m["topic"] for m in rt.published}
    assert "samanvay/irrigation/farm_c/telemetry" in topics
    assert "samanvay/irrigation/farm_d/telemetry" in topics
    # Default demonstrations still activate only farm_a, farm_b and reservoir.
    assert load_scenario("heatwave").active_farms == ("farm_a", "farm_b")


def test_fault_timeline_records_injection_and_recovery():
    spec = FaultSpec(
        id="f1", type="STUCK_SENSOR", node_id="farm_a", sensor="soil_raw",
        start_s=10.0, duration_s=20.0,
    )
    timeline = FaultTimeline([spec])
    assert timeline.update(5.0) == []
    injected = timeline.update(10.0)
    assert injected[0]["event"] == "injected"
    assert len(timeline.active_faults(15.0)) == 1
    recovered = timeline.update(30.0)
    assert recovered[0]["event"] == "recovered"
    assert timeline.active_faults(35.0) == []
    try:
        FaultSpec(id="bad", type="NOPE", node_id="farm_a", start_s=0.0)
    except FaultError:
        pass
    else:
        raise AssertionError("unknown fault type must be rejected")
