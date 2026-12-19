"""S-22A weather-intelligence, Climate Agent and simulator tests."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from backend.app.agents.graph import AgentGraphNodes, GraphDependencies
from backend.app.agents.schemas import validate_agent_proposal
from backend.app.engine import urgency as urgency_engine
from backend.app.forecast.features import (
    RAIN_FEATURE_SCHEMA_VERSION,
    RAIN_PROBABILITY_FEATURE,
)
from backend.app.pack_config import load_weather_intelligence_config
from backend.app.weather.intelligence import (
    FORBIDDEN_INSIGHT_TYPES,
    WeatherIntelligenceConfig,
    active_insights,
    analyze_weather_payload,
    config_from_mapping,
    dedupe_insights,
    validate_weather_units,
)
from backend.app.weather.open_meteo import HourlyWeather, WeatherForecastData
from backend.app.weather.service import WeatherService, derive_six_hour_rain
from backend.tests.test_urgency import base_kwargs
from sim.engine.weather import WeatherModel
from sim.scenarios import load_scenario

BASE = 1_767_225_600  # 2026-01-01T00:00:00Z, hour aligned


def make_payload(
    hours: list[tuple[int, float | None, float | None, float | None]],
    *,
    status: str = "LIVE",
    provider: str = "open-meteo",
    source: str = "Open-Meteo",
    simulated: bool = False,
    **extra: Any,
) -> dict[str, Any]:
    hourly = []
    for offset, temp, probability, precipitation in hours:
        ts = BASE + int(offset) * 3600
        hourly.append(
            {
                "timestamp": ts,
                "time_local": datetime.fromtimestamp(ts, UTC)
                .replace(tzinfo=None)
                .isoformat(timespec="minutes"),
                "temperature_c": temp,
                "precipitation_probability_pct": probability,
                "precipitation_mm": precipitation,
            }
        )
    payload = {
        "provider": provider,
        "source": source,
        "simulated": simulated,
        "enabled": True,
        "status": status,
        "freshness": status,
        "hourly": hourly,
        "location": {"name": "Project site", "timezone": "UTC"},
        "coordinates": {"latitude": 27.7172, "longitude": 85.324},
        "forecast_created_at": BASE,
        "generated_at": BASE,
    }
    payload.update(extra)
    return payload


def flat_hours(
    count: int = 30,
    *,
    temp: float | None = 25.0,
    prob: float | None = 10.0,
    mm: float | None = 0.0,
) -> list[tuple[int, float | None, float | None, float | None]]:
    return [(i, temp, prob, mm) for i in range(count)]


def analyze(payload: dict[str, Any], *, now: float = BASE, config=None) -> dict[str, Any]:
    return analyze_weather_payload(payload, now=now, config=config)


def test_six_hour_probability_and_multi_horizon_precipitation_aggregation():
    probs = [10, 20, 30, 70, 40, 50, 60, 80, 20, 10, 5, 1] + [0] * 18
    mm = [float(i) / 10.0 for i in range(30)]
    payload = make_payload([(i, 25.0, probs[i], mm[i]) for i in range(30)])
    result = analyze(payload)
    rainfall = result["rainfall"]
    assert rainfall["available"] is True
    assert rainfall["max_probability_6h_pct"] == 70.0
    assert rainfall["expected_precipitation_6h_mm"] == pytest.approx(1.5)
    assert rainfall["expected_precipitation_12h_mm"] == pytest.approx(6.6)
    assert rainfall["expected_precipitation_24h_mm"] == pytest.approx(27.6)
    assert rainfall["max_probability_24h_pct"] == 80.0
    assert rainfall["highest_probability_hours"][0] == {
        "timestamp": BASE + 7 * 3600,
        "probability_pct": 80.0,
    }
    # Probability and amount stay separate; the outlook is not confirmed rain.
    assert "forecast is not confirmed rainfall" in rainfall["note"]
    assert rainfall["units"]["max_probability_6h_pct"] == "%"
    assert rainfall["units"]["expected_precipitation_6h_mm"] == "mm"


def test_rainfall_window_identification_and_approaching_window():
    hours = []
    for i in range(30):
        if i in (6, 7, 8):
            hours.append((i, 24.0, 70.0, 1.5 if i == 7 else 0.5))
        else:
            hours.append((i, 24.0, 5.0, 0.0))
    result = analyze(make_payload(hours))
    window = result["rainfall"]["rainfall_window"]
    assert window["available"] is True
    assert window["start"] == BASE + 6 * 3600
    assert window["end"] == BASE + 9 * 3600
    assert window["duration_hours"] == 3
    assert window["max_probability_pct"] == 70.0
    approaching = [
        item for item in result["insights"] if item["type"] == "rainfall_window_approaching"
    ]
    assert approaching
    evidence = approaching[0]["evidence"]
    assert evidence["rainfall_window_start"] == BASE + 6 * 3600
    assert evidence["hours_until_start"] == 6.0
    assert "not confirmed rainfall" in approaching[0]["summary"]


def test_high_probability_forecast_insight_is_structured_and_evidence_backed():
    probs = [78, 70, 60, 40, 20, 10]
    mm = [0.5, 0.5, 0.5, 0.5, 1.0, 1.2]
    hours = [(i, 22.0, probs[i], mm[i]) for i in range(6)] + [
        (i, 22.0, 5.0, 0.0) for i in range(6, 30)
    ]
    result = analyze(make_payload(hours))
    insight = next(item for item in result["insights"] if item["type"] == "rainfall_opportunity")
    assert insight["severity"] == "medium"
    assert insight["status"] == "active"
    assert insight["id"].startswith("wi-")
    assert insight["type"] == "rainfall_opportunity"
    assert insight["location"]["name"] == "Project site"
    assert insight["location"]["latitude"] == 27.7172
    assert insight["provider"] == "open-meteo"
    assert insight["source"] == "Open-Meteo"
    assert insight["provenance"] == "LIVE"
    assert insight["simulated"] is False
    assert insight["freshness"]["status"] == "LIVE"
    assert insight["evidence"]["max_probability_pct"] == 78.0
    assert insight["evidence"]["expected_precipitation_mm"] == pytest.approx(4.2)
    assert insight["units"]["max_probability_pct"] == "%"
    assert insight["units"]["expected_precipitation_mm"] == "mm"
    assert insight["supporting_timestamps"]
    assert all(ts >= BASE for ts in insight["supporting_timestamps"])
    assert insight["valid_until"] > insight["created_at"]
    assert insight["confidence"]["percentage"] is None
    assert insight["confidence"]["status"] == "evidence_based"
    assert "not confirmed rainfall" in insight["summary"]


def test_low_rainfall_outlook_is_not_a_drought_declaration():
    result = analyze(make_payload(flat_hours(prob=5.0, mm=0.0)))
    types = [item["type"] for item in result["insights"]]
    assert "low_rainfall_outlook" in types
    assert "rainfall_opportunity" not in types
    insight = next(item for item in result["insights"] if item["type"] == "low_rainfall_outlook")
    assert insight["severity"] == "low"
    assert "not a drought declaration" in insight["summary"]
    assert "not_a_drought_declaration" in insight["reason_codes"]
    assert all(item["type"] not in FORBIDDEN_INSIGHT_TYPES for item in result["insights"])
    assert any(item["type"] == "precipitation_absent" for item in result["trends"])


def test_high_probability_does_not_imply_precipitation_amount():
    result = analyze(make_payload(flat_hours(prob=90.0, mm=0.0)))
    rainfall = result["rainfall"]
    assert rainfall["outlook"] == "forecast"
    assert rainfall["max_probability_6h_pct"] == 90.0
    assert rainfall["expected_precipitation_6h_mm"] == 0.0
    insight = next(item for item in result["insights"] if item["type"] == "rainfall_opportunity")
    assert insight["evidence"]["max_probability_pct"] == 90.0
    assert insight["evidence"]["expected_precipitation_mm"] == 0.0
    assert insight["severity"] == "high"  # high probability threshold, not amount


def test_temperature_intelligence_and_significant_trends():
    hours = [(i, 20.0, 0.0, 0.0) for i in range(6)]
    hours += [(i, 26.0, 0.0, 0.0) for i in range(6, 12)]
    hours += [(i, 28.0, 0.0, 0.0) for i in range(12, 24)]
    hours += [(i, 30.0, 0.0, 0.0) for i in range(24, 30)]
    payload = make_payload(hours)
    payload["current"] = {
        "timestamp": BASE,
        "temperature_c": 20.5,
        "time_local": "2026-01-01T00:00",
    }
    result = analyze(payload)
    temperature = result["temperature"]
    assert temperature["current_c"] == 20.5
    assert temperature["expected_6h_c"] == 20.0
    assert temperature["expected_12h_c"] == 23.0
    assert temperature["expected_6h_min_c"] == 20.0
    assert temperature["expected_6h_max_c"] == 20.0
    assert temperature["daily_min_c"] == 20.0
    assert temperature["daily_max_c"] == 28.0
    assert temperature["trend_6h_c"] == pytest.approx(6.0)
    assert temperature["trend_direction"] == "rising"
    rise = next(item for item in result["insights"] if item["type"] == "temperature_rise")
    assert rise["evidence"]["temperature_change_c"] == 6.0
    assert rise["units"]["temperature_change_c"] == "°C"

    dropping = [(i, 32.0, 0.0, 0.0) for i in range(6)]
    dropping += [(i, 24.0, 0.0, 0.0) for i in range(6, 12)]
    dropping += [(i, 22.0, 0.0, 0.0) for i in range(12, 30)]
    drop_result = analyze(make_payload(dropping))
    assert drop_result["temperature"]["trend_direction"] == "dropping"
    assert any(item["type"] == "temperature_drop" for item in drop_result["insights"])


def test_temperature_uses_nearest_valid_hour_when_current_missing_and_nulls():
    hours = [(i, None if i == 0 else 21.0 + i, 10.0, 0.0) for i in range(30)]
    result = analyze(make_payload(hours))
    temperature = result["temperature"]
    assert temperature["current_c"] == 22.0  # nearest valid upcoming hour
    assert temperature["current_timestamp"] == BASE + 3600
    assert temperature["expected_6h_c"] is not None
    assert result["weather_snapshot"]["hourly_periods"] == 30


@pytest.mark.parametrize(
    ("temp", "threshold", "expected_heat", "expected_types"),
    [
        (34.0, 35.0, False, []),
        (36.0, 35.0, True, ["heat_conditions"]),
        (41.0, 35.0, True, ["heat_conditions"]),
        (36.0, 45.0, False, []),
    ],
)
def test_configurable_heat_thresholds(temp, threshold, expected_heat, expected_types):
    config = WeatherIntelligenceConfig(
        heat_temperature_c=threshold, severe_heat_temperature_c=max(threshold + 5, 40.0)
    )
    result = analyze(make_payload(flat_hours(temp=temp)), config=config)
    temperature = result["temperature"]
    assert temperature["heat_conditions"] is expected_heat
    heat = [item for item in result["insights"] if item["type"] == "heat_conditions"]
    assert [item["type"] for item in heat] == expected_types
    if expected_heat:
        assert heat[0]["evidence"]["threshold_temperature_c"] == threshold
        assert "not a crop-specific limit" in heat[0]["summary"]
        if temp >= max(threshold + 5, 40.0):
            assert heat[0]["severity"] == "high"
        else:
            assert heat[0]["severity"] == "medium"


def test_config_from_mapping_and_pack_configuration_are_used():
    config = load_weather_intelligence_config("irrigation")
    assert config.source.endswith("policy.weather_intelligence")
    assert config.rainfall_probability_pct == 60.0
    assert config.high_rainfall_probability_pct == 80.0
    assert config.heat_temperature_c == 35.0
    assert config.error is None
    custom = config_from_mapping(
        {
            "rainfall_probability_pct": 40,
            "high_rainfall_probability_pct": 70,
            "heat_temperature_c": 30,
        },
        pack="irrigation",
        source="test",
    )
    assert custom.rainfall_probability_pct == 40.0
    result = analyze(make_payload(flat_hours(prob=55.0, mm=0.0)), config=custom)
    assert result["rainfall"]["outlook"] == "forecast"
    bad = config_from_mapping({"rainfall_probability_pct": 90, "high_rainfall_probability_pct": 50})
    assert bad.error is not None
    assert bad.high_rainfall_probability_pct == 80.0


def test_missing_and_null_precipitation_values_are_not_zero():
    hours = []
    for i in range(30):
        prob = None if i == 2 else 20.0
        mm = None if i == 3 else 0.5
        hours.append((i, 25.0, prob, mm))
    result = analyze(make_payload(hours))
    rainfall = result["rainfall"]
    assert rainfall["max_probability_6h_pct"] is None
    assert rainfall["probability_reason"] == "MISSING_PRECIPITATION_PROBABILITY"
    assert rainfall["expected_precipitation_6h_mm"] is None
    assert rainfall["amount_reason"] == "MISSING_PRECIPITATION_AMOUNT"
    assert rainfall["outlook"] == "unavailable"
    assert result["available"] is True  # temperature still valid
    assert result["evidence_quality"] in ("partial", "valid")
    assert all(
        item["evidence"].get("expected_precipitation_mm") is not None
        for item in result["insights"]
        if item["type"] == "rainfall_opportunity"
    )


def test_null_only_precipitation_fields_do_not_create_rainfall_amounts():
    hours = [(i, 25.0, None, None) for i in range(30)]
    result = analyze(make_payload(hours))
    rainfall = result["rainfall"]
    assert rainfall["available"] is False
    assert rainfall["max_probability_6h_pct"] is None
    assert rainfall["expected_precipitation_6h_mm"] is None
    assert not [
        item
        for item in result["insights"]
        if "rainfall" in item["type"] or "rain_probability" in item["type"]
    ]


@pytest.mark.parametrize(
    ("status", "expected_status", "issue_type", "reason"),
    [
        ("STALE", "stale", "forecast_stale", "WEATHER_FORECAST_STALE"),
        ("UNAVAILABLE", "unavailable", "forecast_unavailable", "WEATHER_FORECAST_UNAVAILABLE"),
        ("ERROR", "unavailable", "provider_failure", "PROVIDER_FAILURE"),
    ],
)
def test_stale_unavailable_and_error_weather_return_explicit_unavailable(
    status, expected_status, issue_type, reason
):
    payload = make_payload(flat_hours(), status=status, error_reason=reason)
    result = analyze(payload)
    assert result["available"] is False
    assert result["status"] == expected_status
    assert result["insights"] == []
    assert result["rainfall"]["outlook"] == "unavailable"
    assert result["provider_issue"]["category"] == "provider_issue"
    assert result["provider_issue"]["type"] == issue_type
    assert result["provider_issue"]["is_weather_risk"] is False
    assert result["provider_issue"]["reason"] == reason
    assert (
        "No valid weather insights" in result["provider_issue"]["summary"]
        or "No weather risk insights" in result["provider_issue"]["summary"]
    )


def test_missing_weather_service_payload_is_unavailable_without_fabricating_values():
    result = analyze(
        {"enabled": False, "status": "UNAVAILABLE", "reason": "WEATHER_DISABLED", "hourly": []}
    )
    assert result["available"] is False
    assert result["status"] == "unavailable"
    assert result["insights"] == []
    assert result["rainfall"]["expected_precipitation_6h_mm"] is None
    assert result["temperature"]["current_c"] is None
    assert result["provider_issue"]["reason"] == "WEATHER_DISABLED"


def test_invalid_units_are_rejected():
    with pytest.raises(ValueError) as caught:
        validate_weather_units({"temperature_2m": "°F"})
    assert "INVALID_UNITS" in str(caught.value.code)
    validate_weather_units(
        {"temperature_2m": "°C", "precipitation_probability": "%", "precipitation": "mm"}
    )
    result = analyze_weather_payload(
        make_payload(flat_hours(), hourly_units={"temperature_2m": "°F"})
    )
    assert result["available"] is False
    assert result["status"] == "invalid"
    assert result["reason"] == "INVALID_UNITS"
    assert result["insights"] == []
    assert result["provider_issue"]["type"] == "invalid_forecast"


@pytest.mark.parametrize(
    ("hours", "reason"),
    [
        ([(0, float("nan"), 10.0, 0.0)], "INVALID_TEMPERATURE"),
        ([(0, 25.0, 150.0, 0.0)], "INVALID_PRECIPITATION_PROBABILITY"),
        ([(0, 25.0, 10.0, -1.0)], "INVALID_PRECIPITATION_AMOUNT"),
        ([(0, 25.0, 10.0, 0.0), (0, 26.0, 10.0, 0.0)], "INVALID_TIMESTAMP"),
    ],
)
def test_invalid_hourly_values_and_timestamps_rejected(hours, reason):
    result = analyze(make_payload(hours))
    assert result["available"] is False
    assert result["status"] == "invalid"
    assert result["reason"] == reason
    assert result["insights"] == []


def test_insight_expiry_deduplication_and_forbidden_types():
    result = analyze(make_payload(flat_hours(prob=80.0, mm=2.0)))
    insights = result["insights"]
    assert insights
    valid_until = insights[0]["valid_until"]
    assert active_insights(result, valid_until - 1)
    assert active_insights(result, valid_until + 1) == []
    duplicated = {"insights": [*insights, *insights]}
    deduped = dedupe_insights(duplicated["insights"])
    assert len(deduped) == len(insights)
    assert len(active_insights(duplicated, BASE)) == len(insights)
    bad = [{"id": "x", "type": "drought", "status": "active", "valid_until": BASE + 100}]
    assert dedupe_insights(bad) == []


def test_insights_are_deterministic_and_traceable_and_differ_when_forecast_changes():
    payload = make_payload(flat_hours(prob=80.0, mm=2.0))
    first = analyze(payload)
    second = analyze(payload)
    assert first == second
    assert [item["id"] for item in first["insights"]] == [item["id"] for item in second["insights"]]
    changed_payload = make_payload(flat_hours(prob=80.0, mm=3.0))
    changed = analyze(changed_payload)
    first_ids = {item["id"] for item in first["insights"]}
    changed_ids = {item["id"] for item in changed["insights"]}
    assert first_ids != changed_ids
    for insight in first["insights"]:
        assert insight["supporting_timestamps"]
        assert insight["evidence"]
        assert set(insight["evidence"]).isdisjoint({"recommendation", "command"})


def test_provenance_distinguishes_live_cached_and_simulated_weather():
    live = analyze(make_payload(flat_hours(prob=80.0, mm=2.0), status="LIVE"))
    cached = analyze(make_payload(flat_hours(prob=80.0, mm=2.0), status="CACHED"))
    simulated = analyze(
        make_payload(
            flat_hours(prob=80.0, mm=2.0),
            status="LIVE",
            provider="simulator",
            source="Simulator (test)",
            simulated=True,
        )
    )
    assert live["provenance"] == "LIVE" and live["simulated"] is False
    assert cached["provenance"] == "CACHED"
    assert simulated["provenance"] == "SIMULATED" and simulated["simulated"] is True
    assert all(item["simulated"] is True for item in simulated["insights"])


def test_weather_service_consumes_s19_payload_once_and_keeps_six_hour_feature():
    class FakeProvider:
        name = "open-meteo"

        async def fetch(self, *, fetched_at):
            hourly = tuple(
                HourlyWeather(
                    timestamp=BASE + i * 3600,
                    timestamp_local=f"2026-01-01T{i:02d}:00",
                    temperature_c=22.0 + i,
                    precipitation_probability_pct=float(40 + i),
                    precipitation_mm=0.5,
                )
                for i in range(30)
            )
            return WeatherForecastData(
                provider="open-meteo",
                requested_latitude=27.7172,
                requested_longitude=85.324,
                latitude=27.7172,
                longitude=85.324,
                timezone="UTC",
                timezone_abbreviation="UTC",
                utc_offset_seconds=0,
                fetched_at=BASE,
                hourly=hourly,
            )

    service = WeatherService(
        latitude=27.7172,
        longitude=85.324,
        provider=FakeProvider(),
        clock=lambda: BASE,
        cache_path=None,
    )
    asyncio.run(service.refresh(force=True))
    payload = service.payload(BASE)
    assert payload["provider"] == "open-meteo"
    assert payload["simulated"] is False
    assert payload["status"] == "LIVE"
    assert payload["feature"]["value"] == pytest.approx(45.0)
    assert payload["weather_intelligence"]["available"] is True
    assert payload["insights"] == payload["weather_intelligence"]["insights"]
    assert (
        payload["weather_intelligence"]["rainfall"]["max_probability_6h_pct"]
        == payload["feature"]["value"]
    )
    # Existing S-19 six-hour derivation is unchanged.
    derived = derive_six_hour_rain(service.forecast.hourly, now=BASE)
    assert derived["value"] == payload["feature"]["value"]
    assert RAIN_FEATURE_SCHEMA_VERSION == "1.1.0"
    assert RAIN_PROBABILITY_FEATURE == "rain_probability_6h"


# =====================================
# SIMULATOR SCENARIOS
# =====================================


@pytest.mark.parametrize(
    "scenario_id",
    ["normal_week", "drought", "heatwave", "rain_forecast", "sensor_failure"],
)
def test_all_five_scenarios_produce_deterministic_simulated_forecast_insights(scenario_id):
    scenario = load_scenario(scenario_id)
    model_a = WeatherModel(scenario.weather, seed=scenario.seed)
    model_b = WeatherModel(scenario.weather, seed=scenario.seed)
    now = scenario.start_epoch_s
    payload_a = model_a.forecast_payload(
        elapsed_s=0, now_epoch=now, start_epoch_s=now, scenario_id=scenario_id
    )
    payload_b = model_b.forecast_payload(
        elapsed_s=0, now_epoch=now, start_epoch_s=now, scenario_id=scenario_id
    )
    assert payload_a == payload_b
    assert payload_a["simulated"] is True
    assert payload_a["provider"] == "simulator"
    assert payload_a["provenance"] == "SIMULATED"
    assert "Not Open-Meteo" in payload_a["attribution"]
    assert len(payload_a["hourly"]) >= 24
    result_a = analyze(payload_a, now=now)
    result_b = analyze(payload_b, now=now)
    assert result_a == result_b
    assert result_a["simulated"] is True
    assert result_a["provenance"] == "SIMULATED"
    assert all(item["simulated"] is True for item in result_a["insights"])


def test_rain_forecast_scenario_high_probability_approach_and_changes_over_time():
    scenario = load_scenario("rain_forecast")
    model = WeatherModel(scenario.weather, seed=scenario.seed)
    start = scenario.start_epoch_s

    def at(elapsed: float) -> dict[str, Any]:
        payload = model.forecast_payload(
            elapsed_s=elapsed,
            now_epoch=start + elapsed,
            start_epoch_s=start,
            scenario_id="rain_forecast",
        )
        return analyze(payload, now=start + elapsed)

    first = at(0)
    assert first["rainfall"]["outlook"] == "forecast"
    assert first["rainfall"]["max_probability_6h_pct"] == 80.0
    assert first["rainfall"]["expected_precipitation_6h_mm"] == pytest.approx(15.0)
    opportunity = next(item for item in first["insights"] if item["type"] == "rainfall_opportunity")
    assert opportunity["evidence"]["max_probability_pct"] == 80.0
    # Forecast probability is not actual rain: actual rain occurs later at day 2.
    assert first["rainfall"]["outlook"] != "confirmed"

    later = at(36000)  # 10 h: high forecast window has passed; next window approaches.
    assert later["rainfall"]["max_probability_6h_pct"] < 60.0
    approaching = [
        item for item in later["insights"] if item["type"] == "rainfall_window_approaching"
    ]
    assert approaching
    assert approaching[0]["evidence"]["hours_until_start"] == 8.0
    assert later["insights"] != first["insights"]

    changed = at(50400)  # 14 h: window is inside next 6 h and high again.
    assert changed["rainfall"]["max_probability_6h_pct"] == 75.0
    assert any(item["type"] == "rainfall_opportunity" for item in changed["insights"])
    assert changed["insights"] != later["insights"]


def test_heatwave_scenario_produces_rising_temperature_and_heat_conditions():
    scenario = load_scenario("heatwave")
    model = WeatherModel(scenario.weather, seed=scenario.seed)
    start = scenario.start_epoch_s
    elapsed = 21600.0  # 6 h before the configured +10 C heatwave starts at 12 h.
    payload = model.forecast_payload(
        elapsed_s=elapsed,
        now_epoch=start + elapsed,
        start_epoch_s=start,
        scenario_id="heatwave",
    )
    result = analyze(payload, now=start + elapsed)
    assert result["temperature"]["heat_conditions"] is True
    assert result["temperature"]["trend_direction"] == "rising"
    types = [item["type"] for item in result["insights"]]
    assert "heat_conditions" in types
    assert "temperature_rise" in types


def test_drought_scenario_is_low_rainfall_outlook_not_drought_declaration():
    scenario = load_scenario("drought")
    model = WeatherModel(scenario.weather, seed=scenario.seed)
    start = scenario.start_epoch_s
    elapsed = 21600.0
    payload = model.forecast_payload(
        elapsed_s=elapsed,
        now_epoch=start + elapsed,
        start_epoch_s=start,
        scenario_id="drought",
    )
    result = analyze(payload, now=start + elapsed)
    assert result["rainfall"]["low_rainfall_outlook"] is True
    assert result["rainfall"]["outlook"] == "unlikely"
    insight = next(item for item in result["insights"] if item["type"] == "low_rainfall_outlook")
    assert "not a drought declaration" in insight["summary"]
    assert "drought" not in [item["type"] for item in result["insights"]]


def test_sensor_failure_scenario_simulates_stale_and_unavailable_forecasts():
    scenario = load_scenario("sensor_failure")
    model = WeatherModel(scenario.weather, seed=scenario.seed)
    start = scenario.start_epoch_s
    live = model.forecast_payload(
        elapsed_s=0, now_epoch=start, start_epoch_s=start, scenario_id="sensor_failure"
    )
    assert live["status"] == "LIVE"
    assert analyze(live, now=start)["available"] is True

    stale_elapsed = 36600.0
    stale = model.forecast_payload(
        elapsed_s=stale_elapsed,
        now_epoch=start + stale_elapsed,
        start_epoch_s=start,
        scenario_id="sensor_failure",
    )
    assert stale["status"] == "STALE"
    stale_result = analyze(stale, now=start + stale_elapsed)
    assert stale_result["status"] == "stale"
    assert stale_result["available"] is False
    assert stale_result["insights"] == []
    assert stale_result["provider_issue"]["type"] == "forecast_stale"

    unavailable_elapsed = 108600.0
    unavailable = model.forecast_payload(
        elapsed_s=unavailable_elapsed,
        now_epoch=start + unavailable_elapsed,
        start_epoch_s=start,
        scenario_id="sensor_failure",
    )
    assert unavailable["status"] == "UNAVAILABLE"
    unavailable_result = analyze(unavailable, now=start + unavailable_elapsed)
    assert unavailable_result["available"] is False
    assert unavailable_result["insights"] == []
    assert unavailable_result["provider_issue"]["type"] == "forecast_unavailable"


# =====================================
# CLIMATE AGENT / GRAPH / SAFETY
# =====================================


def _nodes_for_tests() -> AgentGraphNodes:
    state = SimpleNamespace(
        pack="irrigation", reservoir_node_id="reservoir", mode="observe", snapshot=lambda: None
    )
    return AgentGraphNodes(GraphDependencies(database=None, state=state, hardware="sim"))


def _world(farm_moisture: dict[str, float] | None = None) -> dict[str, Any]:
    farms = []
    for farm_id, moisture in (farm_moisture or {}).items():
        farms.append(
            {
                "node_id": farm_id,
                "node_type": "farm",
                "deployment_status": "active",
                "metrics": [
                    {
                        "metric": "soil_raw",
                        "quality": "valid",
                        "calibrated": True,
                        "calibrated_value": moisture,
                        "value": moisture,
                    }
                ],
            }
        )
    return {
        "farms": farms,
        "reservoir": {"node_id": "reservoir", "node_type": "reservoir", "metrics": []},
        "timestamp": BASE,
    }


def _state_with_intelligence(result: dict[str, Any], world: dict[str, Any]) -> dict[str, Any]:
    intel = result
    return {
        "provenance": "SIMULATED",
        "observed_at": BASE,
        "world": world,
        "forecast": {
            "weather": {
                "available": bool(intel.get("available")),
                "value": (intel.get("rainfall") or {}).get("max_probability_6h_pct"),
                "status": (intel.get("freshness") or {}).get("status"),
                "freshness": (intel.get("freshness") or {}).get("status"),
                "reason": intel.get("reason"),
                "source": intel.get("source"),
                "provider": intel.get("provider"),
                "simulated": bool(intel.get("simulated")),
                "provenance": intel.get("provenance"),
                "forecast_created_at": BASE,
            },
            "weather_intelligence": intel,
            "weather_insights": intel.get("insights") or [],
        },
        "weather_intelligence": intel,
        "weather_insights": intel.get("insights") or [],
    }


def _weather_result_for_agent(
    *, temp: float | None = 22.0, prob: float = 80.0, mm: float = 2.0
) -> dict[str, Any]:
    hours = flat_hours(30, temp=temp, prob=prob, mm=mm)
    return analyze(
        make_payload(hours, provider="simulator", source="Simulator (test)", simulated=True)
    )


def test_climate_agent_produces_system_and_farm_specific_proposals_for_rainfall():
    result = _weather_result_for_agent()
    world = _world({"farm_a": 42.0, "farm_b": 65.0})
    state = _state_with_intelligence(result, world)
    nodes = _nodes_for_tests()
    update = nodes.climate_agent(state)
    proposals = update["proposals"]
    observations = [p for p in proposals if p["proposal_type"] == "climate_observation"]
    weather = [p for p in proposals if p["proposal_type"] == "rainfall_opportunity"]
    assert len(observations) == 1
    assert observations[0]["status"] == "valid"  # soil_temp? no air obs -> rain feature available
    system = [p for p in weather if p["target_type"] == "system"]
    farms = [p for p in weather if p["target_type"] == "farm"]
    assert len(system) == 1 and system[0]["target_id"] == "system"
    assert {p["target_id"] for p in farms} == {"farm_a", "farm_b"}
    for proposal in system + farms:
        assert proposal["status"] == "valid"
        assert proposal["recommendation"]
        assert proposal["evidence"]["insight_ids"]
        assert proposal["evidence"]["weather_evidence"]["max_probability_pct"] == 80.0
        assert proposal["evidence"]["issues_command"] is False
        assert proposal["evidence"]["changes_allocation"] is False
        assert proposal["evidence"]["bypasses_safety"] is False
        assert proposal["evidence"]["advisory_only"] is True
        assert proposal["evidence"]["provenance"] == "SIMULATED"
        assert proposal["evidence"]["simulated"] is True
        assert proposal["evidence"]["freshness"]["data_state"] == "simulated"
        assert proposal["proposal_type"] == "rainfall_opportunity"
        assert "command" not in proposal
        assert "actuator" not in proposal
    assert update["node_results"][0]["status"] == "ok"
    # Deterministic for identical inputs.
    again = nodes.climate_agent(state)
    assert again["proposals"] == proposals


def test_climate_agent_farm_specific_heat_context_requires_soil_evidence():
    result = _weather_result_for_agent(temp=41.0, prob=0.0, mm=0.0)
    world = _world({"farm_a": 42.0, "farm_b": 65.0})
    state = _state_with_intelligence(result, world)
    update = _nodes_for_tests().climate_agent(state)
    heat = [p for p in update["proposals"] if p["proposal_type"] == "heat_water_demand"]
    system = [p for p in heat if p["target_type"] == "system"]
    farms = [p for p in heat if p["target_type"] == "farm"]
    assert len(system) == 1
    assert {p["target_id"] for p in farms} == {"farm_a"}  # farm_b moisture above target 60
    evidence = farms[0]["evidence"]["farm_context"]
    assert evidence["soil_moisture_pct"] == 42.0
    assert evidence["configured_target_pct"] == 60.0
    assert evidence["indicates_potential_water_stress"] is True
    assert "not measured evapotranspiration" in farms[0]["recommendation"].lower()
    # No soil observations -> system heat context only, no farm association.
    empty_state = _state_with_intelligence(result, _world({}))
    empty_heat = [
        p
        for p in _nodes_for_tests().climate_agent(empty_state)["proposals"]
        if p["proposal_type"] == "heat_water_demand" and p["target_type"] == "farm"
    ]
    assert empty_heat == []


def test_climate_agent_handles_missing_or_stale_weather_honestly():
    for status in ("STALE", "UNAVAILABLE", "ERROR"):
        payload = make_payload(flat_hours(), status=status, error_reason="TEST_UNAVAILABLE")
        result = analyze(payload)
        state = _state_with_intelligence(result, _world({}))
        update = _nodes_for_tests().climate_agent(state)
        proposals = update["proposals"]
        uncertain = [p for p in proposals if p["proposal_type"] == "weather_uncertain"]
        assert len(uncertain) == 1
        assert uncertain[0]["status"] == "unavailable"
        assert "WEATHER_INTELLIGENCE_UNAVAILABLE" in uncertain[0]["reason_codes"]
        assert "unavailable" in uncertain[0]["recommendation"].lower()
        assert "no weather-based recommendation" in uncertain[0]["recommendation"].lower()
        assert uncertain[0]["evidence"]["provider_issue"]["category"] == "provider_issue"
        assert [p for p in proposals if p["status"] == "valid" and p["agent"] == "climate"] == []
        assert update["node_results"][0]["status"] == "unavailable"


def test_climate_weather_proposal_schema_rejects_unsupported_or_unknown_targets():
    insight = next(
        item
        for item in _weather_result_for_agent()["insights"]
        if item["type"] == "rainfall_opportunity"
    )
    valid = {
        "agent": "climate",
        "target_type": "system",
        "target_id": "system",
        "proposal_type": "rainfall_opportunity",
        "proposed_values": {"rain_probability_pct": 80.0, "expected_precipitation_mm": 4.0},
        "reason_codes": ["rain_expected_6h"],
        "evidence": {
            "insight_ids": [insight["id"]],
            "insights": [{"id": insight["id"], "type": insight["type"]}],
            "weather_evidence": insight["evidence"],
            "source": "Simulator",
            "provenance": "SIMULATED",
        },
        "forecast_refs": {},
        "evidence_quality": "valid",
        "provenance": "SIMULATED",
        "timestamp": BASE,
        "status": "valid",
        "recommendation": "Consider the upcoming rainfall window when reviewing irrigation needs.",
        "validation_errors": [],
    }
    targets = {
        "farm": {"farm_a"},
        "system": {"system", "crop", "soil"},
        "environment": {"environment"},
        "reservoir": {"reservoir"},
    }
    proposal = validate_agent_proposal(valid, allowed_targets=targets)
    assert proposal.status == "valid"
    assert proposal.recommendation

    bad_payloads = []
    no_evidence = {**valid, "evidence": {**valid["evidence"], "insight_ids": [], "insights": []}}
    bad_payloads.append(no_evidence)
    no_recommendation = {**valid, "recommendation": None}
    bad_payloads.append(no_recommendation)
    no_provenance = {**valid, "evidence": {**valid["evidence"], "source": None}}
    bad_payloads.append(no_provenance)
    uncertain_valid = {**valid, "proposal_type": "weather_uncertain"}
    bad_payloads.append(uncertain_valid)
    unknown_target = {**valid, "target_type": "farm", "target_id": "farm_zzz"}
    bad_payloads.append(unknown_target)
    command_proposal = {**valid, "command": "on", "actuator": "pump"}
    bad_payloads.append(command_proposal)
    for payload in bad_payloads:
        with pytest.raises((ValueError, Exception)):
            validate_agent_proposal(payload, allowed_targets=targets)


def test_weather_adjustment_status_records_all_s10_outcomes_without_changing_formula():
    nodes = _nodes_for_tests()
    base_state = _state_with_intelligence(_weather_result_for_agent(), _world({}))
    applied = nodes._weather_adjustment(
        base_state,
        [
            {
                "node_id": "farm_a",
                "rain": {
                    "available": True,
                    "applied": True,
                    "probability_pct": 80.0,
                    "probability_condition_met": True,
                    "moisture_condition_met": True,
                },
            }
        ],
    )
    assert applied["status"] == "applied" and applied["applied"] is True
    not_applicable = nodes._weather_adjustment(
        base_state,
        [
            {
                "node_id": "farm_a",
                "rain": {"available": True, "applied": False, "probability_pct": 60.0},
            }
        ],
    )
    assert not_applicable["status"] == "not_applicable"
    unavailable_state = _state_with_intelligence(
        analyze(make_payload(flat_hours(), status="ERROR", error_reason="PROVIDER_FAILURE")),
        _world({}),
    )
    unavailable = nodes._weather_adjustment(
        unavailable_state,
        [
            {
                "node_id": "farm_a",
                "rain": {
                    "available": False,
                    "applied": False,
                    "unavailable_reason": "RAIN_PROBABILITY_UNAVAILABLE",
                },
            }
        ],
    )
    assert unavailable["status"] == "unavailable"
    stale_state = _state_with_intelligence(
        analyze(make_payload(flat_hours(), status="STALE", error_reason="WEATHER_FORECAST_STALE")),
        _world({}),
    )
    stale = nodes._weather_adjustment(
        stale_state,
        [{"node_id": "farm_a", "rain": {"available": True, "applied": True}}],
    )
    assert stale["status"] == "excluded_stale"
    assert "formula" in stale["note"].lower()

    # S-10 formula itself is unchanged: >60% and moisture > wilt+10 -> x0.5.
    rain = urgency_engine.RainObservation(61, "forecast:test", 9_900.0)
    result = urgency_engine.evaluate_urgency(**base_kwargs(rain=rain))
    assert result.rain.adjusted is True
    assert result.score == pytest.approx(result.rain.score_before * 0.5)
    boundary = urgency_engine.evaluate_urgency(
        **base_kwargs(rain=urgency_engine.RainObservation(60, "forecast:test", 9_900.0))
    )
    assert boundary.rain.adjusted is False


def test_weather_api_exposes_explicit_unavailable_intelligence_offline(settings, db):
    from fastapi.testclient import TestClient

    from backend.app.main import create_app
    from backend.tests.test_api import FakeBridge

    app = create_app(
        settings=settings,
        database=db,
        bridge_factory=lambda s, i: FakeBridge(),
        alert_monitor_enabled=False,
    )
    with TestClient(app) as client:
        response = client.get("/api/weather")
        assert response.status_code == 200
        body = response.json()
        intelligence = body["weather_intelligence"]
        assert intelligence["available"] is False
        assert intelligence["status"] == "unavailable"
        assert intelligence["insights"] == []
        assert body["insights"] == []
        assert intelligence["provider_issue"]["category"] == "provider_issue"
        assert intelligence["provider_issue"]["is_weather_risk"] is False
        # The existing S-19 fields remain intact.
        assert body["status"] == "UNAVAILABLE"
        assert body["derived_rain_feature"]["available"] is False
        assert "Traceback" not in response.text


def test_full_graph_consumes_simulated_rain_forecast_and_does_not_issue_commands(tmp_path):
    from backend.app.agents.service import AgentGraphService
    from backend.app.control_service import ControlService
    from backend.tests.test_sim_closed_loop import SimHarness

    scenario = load_scenario("rain_forecast")
    # Shorten only the test duration so the cycle stays fast; weather stays deterministic.
    scenario.duration_s = 3600.0
    harness = SimHarness(tmp_path, scenario)
    try:
        harness.calibrate()
        harness.runtime.start()
        harness.runtime.advance_virtual(60)
        control = ControlService(
            harness.database,
            harness.state,
            actuation=harness.actuation,
            alerts=harness.alerts,
            clock=harness.clock.now_dt,
            simulation_status=lambda: harness.runtime.status_payload(),
            initialize_safe_defaults=True,
            initial_mode="OBSERVE",
            provenance="SIMULATED",
        )
        service = AgentGraphService(
            harness.database,
            harness.state,
            forecast=None,
            reservoir_forecast=None,
            weather=None,
            urgency=harness.urgency,
            allocation=harness.allocation,
            safety=harness.safety,
            actuation=harness.actuation,
            control=control,
            simulation_status=lambda: harness.runtime.status_payload(),
            clock=harness.clock.now_dt,
            hardware="sim",
        )
        result = service.run_cycle(trigger="test")
        assert result["status"] == "completed", result.get("errors")
        forecast = result["forecast"]
        intelligence = forecast["weather_intelligence"]
        assert intelligence["provenance"] == "SIMULATED"
        assert intelligence["simulated"] is True
        assert intelligence["provider"] == "simulator"
        assert str(intelligence["source"]).startswith("Simulator (rain_forecast)")
        assert forecast["weather"]["simulated"] is True
        assert forecast["weather"]["available"] is True
        assert any(item["type"] == "rainfall_opportunity" for item in forecast["weather_insights"])
        climate = [item for item in result["proposals"] if item["agent"] == "climate"]
        weather_props = [item for item in climate if item["proposal_type"] != "climate_observation"]
        assert any(item["proposal_type"] == "rainfall_opportunity" for item in weather_props)
        assert any(item["target_type"] == "farm" for item in weather_props)
        assert result["commands"] == []
        assert result["plan"] is None or result["plan"].get("execution_status") == "NOT_EXECUTED"
        assert result["weather_adjustment"]["status"] in (
            "applied",
            "not_applicable",
            "unavailable",
            "excluded_stale",
        )
        context = result["explanation"]["context"]
        assert context["weather_intelligence"]["simulated"] is True
        assert context["weather_intelligence"]["active_insights"]
        assert context["weather_adjustment"]["status"] == result["weather_adjustment"]["status"]
        assert result["world"]["farms"]
        # No climate proposal carries an executable command or bypass flag.
        for proposal in weather_props:
            dumped = str(proposal)
            assert "actuator" not in dumped
            assert 'issues_command": true' not in dumped
            assert proposal["evidence"]["issues_command"] is False
            assert proposal["evidence"]["bypasses_safety"] is False
    finally:
        harness.close()
