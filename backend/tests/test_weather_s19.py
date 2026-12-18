"""S-19 tests: mocked Open-Meteo HTTP, cache, feature, S-10, S-17 and offline."""

from __future__ import annotations

import asyncio
import inspect
import math
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.app.config import ConfigurationError, Settings
from backend.app.db import Database
from backend.app.engine.urgency import (
    MoistureObservation,
    RainObservation,
    evaluate_urgency,
)
from backend.app.forecast.artifacts import FarmArtifact
from backend.app.forecast.features import (
    RAIN_PROBABILITY_FEATURE,
    feature_names,
)
from backend.app.forecast.service import ForecastService
from backend.app.main import create_app
from backend.app.state import WorldState
from backend.app.weather.open_meteo import (
    HourlyWeather,
    OpenMeteoProvider,
    WeatherForecastData,
    WeatherProviderError,
    normalize_open_meteo_payload,
)
from backend.app.weather.service import (
    WeatherService,
    derive_six_hour_rain,
)
from backend.tests.test_api import FakeBridge
from backend.tests.test_forecast_s17 import T0, _seed_readings, epoch

T0_EPOCH = epoch(T0)


def _payload(
    *,
    start: datetime,
    count: int = 30,
    probabilities: list[float | None] | None = None,
    precipitations: list[float | None] | None = None,
    temperatures: list[float | None] | None = None,
    timezone: str = "Asia/Kathmandu",
    offset: int = 20700,
) -> dict:
    probs = probabilities if probabilities is not None else [10.0 + i for i in range(count)]
    rains = precipitations if precipitations is not None else [0.0 for _ in range(count)]
    temps = temperatures if temperatures is not None else [20.0 for _ in range(count)]
    return {
        "latitude": 27.7172,
        "longitude": 85.3240,
        "timezone": timezone,
        "timezone_abbreviation": "+0545",
        "utc_offset_seconds": offset,
        "hourly_units": {
            "time": "iso8601",
            "temperature_2m": "°C",
            "precipitation_probability": "%",
            "precipitation": "mm",
        },
        "hourly": {
            "time": [(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(count)],
            "temperature_2m": temps,
            "precipitation_probability": probs,
            "precipitation": rains,
        },
    }


def _forecast(
    fetched_at: float,
    probabilities: list[float | None] | None = None,
    *,
    hours_back: int = 1,
    hours_ahead: int = 30,
) -> WeatherForecastData:
    count = hours_back + hours_ahead
    probs = probabilities if probabilities is not None else [10.0 + (i % 50) for i in range(count)]
    start_epoch = int(math.floor(fetched_at / 3600.0) * 3600) - hours_back * 3600
    hourly = tuple(
        HourlyWeather(
            timestamp=start_epoch + i * 3600,
            timestamp_local=datetime.fromtimestamp(start_epoch + i * 3600, UTC).isoformat(),
            temperature_c=20.0,
            precipitation_probability_pct=probs[i],
            precipitation_mm=0.0,
        )
        for i in range(count)
    )
    return WeatherForecastData(
        provider="open-meteo",
        requested_latitude=27.7172,
        requested_longitude=85.3240,
        latitude=27.7172,
        longitude=85.3240,
        timezone="Asia/Kathmandu",
        timezone_abbreviation="+0545",
        utc_offset_seconds=20700,
        fetched_at=fetched_at,
        hourly=hourly,
    )


class FakeProvider:
    name = "open-meteo"

    def __init__(self, responses: list) -> None:
        self.responses = list(responses)
        self.calls: list[float] = []

    async def fetch(self, *, fetched_at: float) -> WeatherForecastData:
        self.calls.append(fetched_at)
        if not self.responses:
            raise WeatherProviderError("no response", "NETWORK_ERROR")
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, Exception):
            raise item
        if callable(item):
            result = item(fetched_at)
            if inspect.isawaitable(result):
                return await result
            return result
        return item


class FakeEvents:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def publish(self, event: str, data: dict) -> bool:
        self.events.append((event, dict(data)))
        return True


# =====================================
# PROVIDER / VALIDATION
# =====================================


def test_provider_builds_exact_open_meteo_request_and_normalizes(monkeypatch):
    captured: dict = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return _payload(
                start=datetime(2026, 1, 1, 12, 0),
                count=3,
                probabilities=[75.0, None, 20.0],
            )

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            captured["client_kwargs"] = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            captured["url"] = url
            captured["params"] = params
            return FakeResponse()

    monkeypatch.setattr("backend.app.weather.open_meteo.httpx.AsyncClient", FakeAsyncClient)
    provider = OpenMeteoProvider(latitude=27.7172, longitude=85.3240, timeout_s=4.0)
    data = asyncio.run(provider.fetch(fetched_at=T0_EPOCH))
    assert captured["url"] == "https://api.open-meteo.com/v1/forecast"
    params = captured["params"]
    assert params["latitude"] == 27.7172
    assert params["longitude"] == 85.3240
    assert params["hourly"] == "temperature_2m,precipitation_probability,precipitation"
    assert params["forecast_days"] == 2
    assert params["timezone"] == "auto"
    assert data.timezone == "Asia/Kathmandu"
    assert data.utc_offset_seconds == 20700
    # Local 12:00 in +05:45 is 06:15 UTC.
    expected = datetime(2026, 1, 1, 6, 15, tzinfo=UTC).timestamp()
    assert data.hourly[0].timestamp == int(expected)
    # Null remains null, never zero.
    assert data.hourly[1].precipitation_probability_pct is None
    assert data.hourly[0].temperature_c == 20.0


@pytest.mark.parametrize(
    "latitude,longitude",
    [(91.0, 85.0), (-91.0, 85.0), (27.0, 181.0), (27.0, -181.0)],
)
def test_settings_and_provider_reject_invalid_coordinates(latitude, longitude):
    with pytest.raises(WeatherProviderError) as exc:
        OpenMeteoProvider(latitude=latitude, longitude=longitude)
    assert exc.value.code == "INVALID_COORDINATES"
    with pytest.raises(ConfigurationError):
        Settings(
            weather_latitude=latitude,
            weather_longitude=longitude,
            hardware="sim",
        )


@pytest.mark.parametrize(
    "mutate,code",
    [
        (lambda p: p["hourly_units"].update({"temperature_2m": "°F"}), "INVALID_UNITS"),
        (lambda p: p["hourly"].update({"precipitation_probability": [1.0]}), "MISMATCHED_ARRAYS"),
        (lambda p: p["hourly"]["time"].__setitem__(0, "bad"), "INVALID_TIMESTAMP"),
        (
            lambda p: p["hourly"].update({"temperature_2m": [999.0] * len(p["hourly"]["time"])}),
            "INVALID_VALUE",
        ),
        (lambda p: p.pop("timezone"), "INVALID_TIMEZONE"),
        (lambda p: p["hourly"].pop("precipitation"), "MISSING_VARIABLE"),
    ],
)
def test_normalization_rejects_malformed_schema_units_ranges_and_timestamps(mutate, code):
    payload = _payload(start=datetime(2026, 1, 1, 12, 0), count=3)
    mutate(payload)
    with pytest.raises(WeatherProviderError) as exc:
        normalize_open_meteo_payload(
            payload,
            requested_latitude=27.7172,
            requested_longitude=85.3240,
            fetched_at=T0_EPOCH,
        )
    assert exc.value.code == code


def test_non_hourly_increasing_timestamps_are_rejected():
    payload = _payload(start=datetime(2026, 1, 1, 12, 0), count=3)
    payload["hourly"]["time"][1] = payload["hourly"]["time"][0]
    with pytest.raises(WeatherProviderError) as exc:
        normalize_open_meteo_payload(
            payload,
            requested_latitude=27.7172,
            requested_longitude=85.3240,
            fetched_at=T0_EPOCH,
        )
    assert exc.value.code == "INVALID_TIMESTAMP"


# =====================================
# SIX-HOUR FEATURE
# =====================================


def test_six_hour_feature_is_max_not_sum_and_preserves_hourly_values():
    now = T0_EPOCH
    hourly = _forecast(now).hourly
    feature = derive_six_hour_rain(hourly, now=now)
    assert feature["available"] is True
    # Current hour and next five hours have probabilities 11..16.
    assert feature["value"] == 16.0
    assert feature["value"] != sum(range(11, 17))
    assert feature["unit"] == "%"
    assert feature["aggregation"] == "max"
    assert feature["method"] == "max_hourly_precipitation_probability"
    assert feature["window_hours"] == 6
    assert len(feature["periods"]) == 6
    assert [p["precipitation_probability_pct"] for p in feature["periods"]] == [
        11.0,
        12.0,
        13.0,
        14.0,
        15.0,
        16.0,
    ]


def test_six_hour_feature_unavailable_with_fewer_periods_or_null():
    now = T0_EPOCH
    short = tuple(
        HourlyWeather(
            timestamp=int(now // 3600 * 3600) + i * 3600,
            timestamp_local=str(i),
            temperature_c=20.0,
            precipitation_probability_pct=50.0,
            precipitation_mm=0.0,
        )
        for i in range(5)
    )
    feature = derive_six_hour_rain(short, now=now)
    assert feature["available"] is False
    assert feature["value"] is None
    assert feature["reason"] == "INSUFFICIENT_HOURLY_PERIODS"
    with_null = _forecast(now, probabilities=[10.0, 20.0, None, 40.0, 50.0, 60.0] + [1.0] * 25)
    feature = derive_six_hour_rain(with_null.hourly, now=now + 3600)
    assert feature["available"] is False
    assert feature["value"] is None
    assert feature["reason"] == "MISSING_PRECIPITATION_PROBABILITY"


# =====================================
# SERVICE / CACHE / FALLBACK / OFFLINE
# =====================================


def test_service_live_cache_persist_reload_and_events(tmp_path):
    clock = {"now": T0_EPOCH}
    provider = FakeProvider([lambda fetched_at: _forecast(fetched_at)])
    events = FakeEvents()
    cache = tmp_path / "weather.json"
    service = WeatherService(
        provider=provider,
        clock=lambda: clock["now"],
        events=events,
        cache_path=cache,
        cache_ttl_s=1800,
        stale_after_s=7200,
        retries=0,
    )
    payload = asyncio.run(service.refresh())
    assert payload["status"] == "LIVE"
    assert payload["provider"] == "open-meteo"
    assert payload["location"]["timezone"] == "Asia/Kathmandu"
    assert payload["coordinates"]["latitude"] == 27.7172
    assert payload["derived_rain_feature"]["available"] is True
    assert payload["attribution"] == "Weather data: Open-Meteo"
    assert len(provider.calls) == 1
    assert cache.is_file()
    assert [event for event, _ in events.events] == ["weather_update"]

    # Cache hit within 30 minutes: no second HTTP request.
    clock["now"] += 600
    asyncio.run(service.refresh())
    assert len(provider.calls) == 1
    assert service.payload()["status"] == "LIVE"

    # Persisted last-valid cache reloads offline.
    reloaded = WeatherService(
        provider=FakeProvider([WeatherProviderError("offline", "NETWORK_ERROR")]),
        clock=lambda: clock["now"],
        cache_path=cache,
        cache_ttl_s=1800,
        stale_after_s=7200,
        retries=0,
    )
    offline_payload = reloaded.payload()
    assert offline_payload["status"] == "CACHED"
    assert offline_payload["hourly"]
    assert offline_payload["derived_rain_feature"]["available"] is True


def test_provider_failure_uses_cache_then_stale_then_never_zero(tmp_path):
    clock = {"now": T0_EPOCH}
    failures = [
        lambda fetched_at: _forecast(fetched_at),
        WeatherProviderError("HTTP 503", "HTTP_ERROR"),
        WeatherProviderError("HTTP 503", "HTTP_ERROR"),
        WeatherProviderError("HTTP 503", "HTTP_ERROR"),
    ]
    provider = FakeProvider(failures)
    service = WeatherService(
        provider=provider,
        clock=lambda: clock["now"],
        cache_path=tmp_path / "weather.json",
        cache_ttl_s=1800,
        stale_after_s=7200,
        retries=0,
    )
    asyncio.run(service.refresh())
    clock["now"] += 2000
    failed = asyncio.run(service.refresh())
    assert failed["status"] == "CACHED"
    assert failed["error_category"] == "HTTP_ERROR"
    assert failed["derived_rain_feature"]["available"] is True

    clock["now"] += 8000
    stale = asyncio.run(service.refresh())
    assert stale["status"] == "STALE"
    assert stale["derived_rain_feature"]["available"] is False
    assert stale["derived_rain_feature"]["value"] is None
    assert stale["feature"]["value"] is None
    assert stale["feature"]["stale"] is True
    assert stale["feature"]["reason"] == "CACHE_TOO_OLD"


def test_no_cache_and_provider_failure_is_error_not_available(tmp_path):
    service = WeatherService(
        provider=FakeProvider([WeatherProviderError("timeout", "TIMEOUT")]),
        clock=lambda: T0_EPOCH,
        cache_path=tmp_path / "missing.json",
        retries=0,
    )
    payload = asyncio.run(service.refresh())
    assert payload["status"] == "ERROR"
    assert payload["error_category"] == "TIMEOUT"
    assert payload["derived_rain_feature"]["available"] is False
    assert payload["derived_rain_feature"]["value"] is None
    assert payload["hourly"] == []


def test_bounded_retry_and_single_inflight_refresh(tmp_path):
    clock = {"now": T0_EPOCH}

    async def slow_live(fetched_at):
        await asyncio.sleep(0.05)
        return _forecast(fetched_at)

    provider = FakeProvider(
        [
            WeatherProviderError("timeout", "TIMEOUT"),
            slow_live,
            slow_live,
        ]
    )
    service = WeatherService(
        provider=provider,
        clock=lambda: clock["now"],
        cache_path=tmp_path / "weather.json",
        retries=1,
    )

    async def run_concurrent():
        await asyncio.gather(service.refresh(), service.refresh(), service.refresh())

    asyncio.run(run_concurrent())
    # Concurrent callers share one refresh; first attempt failed and one retry succeeded.
    assert len(provider.calls) == 2
    assert service.payload()["status"] == "LIVE"

    # Bounded retry gives up after 1 + retries attempts.
    failing = FakeProvider(
        [
            WeatherProviderError("timeout", "TIMEOUT"),
            WeatherProviderError("timeout", "TIMEOUT"),
            WeatherProviderError("timeout", "TIMEOUT"),
            WeatherProviderError("timeout", "TIMEOUT"),
        ]
    )
    broken = WeatherService(
        provider=failing,
        clock=lambda: clock["now"],
        cache_path=tmp_path / "empty.json",
        retries=1,
    )
    payload = asyncio.run(broken.refresh(force=True))
    assert len(failing.calls) == 2
    assert payload["status"] == "ERROR"


def test_material_change_event_only_when_forecast_changes(tmp_path):
    clock = {"now": T0_EPOCH}
    provider = FakeProvider(
        [
            lambda fetched_at: _forecast(fetched_at),
            lambda fetched_at: _forecast(fetched_at),  # same values except fetch time
            lambda fetched_at: _forecast(fetched_at, probabilities=[99.0] * 31),
        ]
    )
    events = FakeEvents()
    service = WeatherService(
        provider=provider,
        clock=lambda: clock["now"],
        events=events,
        cache_path=None,
        cache_ttl_s=1800,
        stale_after_s=7200,
        retries=0,
    )
    asyncio.run(service.refresh())
    asyncio.run(service.refresh(force=True))
    asyncio.run(service.refresh(force=True))
    # First refresh publishes; same forecast values do not re-publish; changed values do.
    assert [event for event, _ in events.events] == ["weather_update", "weather_update"]
    assert events.events[-1][1]["derived_rain_feature"]["value"] == 99.0


# =====================================
# S-10 INTEGRATION
# =====================================


def test_s10_rain_discount_preserved_only_above_60_and_moisture_margin():
    from backend.app.engine.urgency import MoistureSample, WateringEvent
    from backend.tests.test_urgency import base_kwargs, make_policy

    base = base_kwargs(
        now=T0_EPOCH,
        policy=make_policy(),
        provenance="sim",
        samples=(
            MoistureSample(T0_EPOCH - 1800, 47.0),
            MoistureSample(T0_EPOCH - 900, 46.0),
            MoistureSample(T0_EPOCH, 45.0),
        ),
        watering=WateringEvent(completed_at=T0_EPOCH - 12 * 3600, command_id="c-1"),
    )
    moisture = MoistureObservation(45.0, "%", "valid", True, T0_EPOCH)
    dry = evaluate_urgency(
        **{
            **base,
            "moisture": moisture,
            "rain": RainObservation(80.0, "open-meteo:6h_max", T0_EPOCH),
        }
    )
    assert dry.rain.adjusted is True
    assert dry.rain.probability_met is True
    assert dry.rain.moisture_met is True
    assert dry.rain.score_after == pytest.approx(dry.rain.score_before * 0.5)

    # 60 is not > 60.
    low = evaluate_urgency(
        **{
            **base,
            "moisture": moisture,
            "rain": RainObservation(60.0, "open-meteo:6h_max", T0_EPOCH),
        }
    )
    assert low.rain.adjusted is False

    # Moisture must be strictly above wilt + margin.
    wilt = base["policy"].consumer("farm_a").wilt
    margin = base["policy"].rain.margin_pct
    too_dry = evaluate_urgency(
        **{
            **base,
            "moisture": MoistureObservation(float(wilt + margin), "%", "valid", True, T0_EPOCH),
            "rain": RainObservation(90.0, "open-meteo:6h_max", T0_EPOCH),
        }
    )
    assert too_dry.rain.moisture_met is False
    assert too_dry.rain.adjusted is False

    unavailable = evaluate_urgency(
        **{
            **base,
            "moisture": moisture,
            "rain": None,
            "rain_unavailable_reason": "CACHE_TOO_OLD",
        }
    )
    rain_dict = unavailable.rain.as_dict()
    assert rain_dict["available"] is False
    assert rain_dict["applied"] is False
    assert rain_dict["probability_pct"] is None
    assert rain_dict["reason"] == "RAIN_PROBABILITY_UNAVAILABLE"
    assert rain_dict["unavailable_reason"] == "CACHE_TOO_OLD"


def test_urgency_service_reads_weather_feature_and_records_unavailable_reason(tmp_path):
    from backend.app.urgency_service import UrgencyService

    class FakeWeather:
        def __init__(self, feature):
            self._feature = feature

        def feature(self, now=None):
            return dict(self._feature)

    class DummyDB:
        pass

    available = UrgencyService(
        DummyDB(),
        WorldState(),
        weather=FakeWeather(
            {
                "available": True,
                "value": 72.0,
                "provider": "open-meteo",
                "source": "open-meteo (Project site)",
                "forecast_created_at": T0_EPOCH,
                "reason": None,
            }
        ),
    )
    observation, reason = available._rain_input(T0_EPOCH)
    assert observation is not None
    assert observation.probability_pct == 72.0
    assert observation.source.startswith("open-meteo:6h_max")
    assert reason is None

    stale = UrgencyService(
        DummyDB(),
        WorldState(),
        weather=FakeWeather(
            {
                "available": False,
                "value": None,
                "reason": "CACHE_TOO_OLD",
                "status": "STALE",
            }
        ),
    )
    observation, reason = stale._rain_input(T0_EPOCH)
    assert observation is None
    assert reason == "CACHE_TOO_OLD"

    # No weather service preserves previous reason behavior.
    offline = UrgencyService(DummyDB(), WorldState())
    assert offline._rain_input(T0_EPOCH) == (None, None)


# =====================================
# S-17 SCHEMA / PROVENANCE
# =====================================


def _artifact_with_schema(tmp_path, *, include_rain: bool) -> FarmArtifact:
    names = list(feature_names(include_rain))
    return FarmArtifact(
        farm_id="farm_a",
        version="v1",
        version_number=1,
        trained_at="2026-01-01T00:00:00Z",
        trained_ts=T0_EPOCH,
        provenance="SIM",
        feature_names_used=names,
        feature_schema_version="1.1.0" if include_rain else "1.0.0",
        training_window_start=0.0,
        training_window_end=T0_EPOCH,
        sample_count=10,
        selected={},
        validation_metrics={},
        exponential=None,
        models={},
        rain_probability_available=include_rain,
    )


def test_s17_old_model_ignores_weather_even_when_provider_connected(tmp_path):
    class FakeWeather:
        provider_name = "open-meteo"

        def feature(self, now=None):
            return {
                "available": True,
                "value": 80.0,
                "provider": "open-meteo",
                "source": "open-meteo (Project site)",
                "status": "LIVE",
                "freshness": "LIVE",
                "forecast_created_at": T0_EPOCH,
                "forecast_age_s": 0.0,
                "unit": "%",
                "aggregation": "max",
                "method": "max_hourly_precipitation_probability",
                "stale": False,
                "reason": None,
            }

    service = ForecastService(
        Database(tmp_path / "db.sqlite"),
        WorldState(clock=lambda: T0),
        clock=lambda: T0,
        artifact_dir=tmp_path / "models",
        manifest_path=tmp_path / "manifest.json",
        train_on_init=False,
        weather=FakeWeather(),
    )
    old = _artifact_with_schema(tmp_path, include_rain=False)
    metadata, value, schema_rain = service._weather_assessment(old, T0_EPOCH)
    assert schema_rain is False
    assert value is None
    assert metadata["used_by_model"] is False
    assert metadata["provider_connected"] is True
    assert metadata["available"] is True
    assert metadata["reason"] == "MODEL_SCHEMA_WITHOUT_RAIN"

    new = _artifact_with_schema(tmp_path, include_rain=True)
    metadata, value, schema_rain = service._weather_assessment(new, T0_EPOCH)
    assert schema_rain is True
    assert value == 80.0
    assert metadata["used_by_model"] is True
    assert metadata["feature_value"] == 80.0
    assert metadata["source"] == "open-meteo (Project site)"
    assert RAIN_PROBABILITY_FEATURE in new.feature_names_used


def test_s17_training_uses_weather_schema_and_old_artifact_remains_compatible(db, tmp_path):
    _seed_readings(db, node_id="farm_a", now=T0)

    weather = WeatherService(
        provider=FakeProvider(
            [lambda fetched_at: _forecast(fetched_at, hours_back=100, hours_ahead=10)]
        ),
        clock=lambda: T0_EPOCH,
        cache_path=None,
        retries=0,
    )
    asyncio.run(weather.refresh())

    service = ForecastService(
        db,
        WorldState(clock=lambda: T0),
        clock=lambda: T0,
        artifact_dir=tmp_path / "models",
        manifest_path=tmp_path / "manifest.json",
        hardware="sim",
        retrain_interval_s=1800.0,
        weather=weather,
    )
    attempt = service.retrain(now=T0_EPOCH)
    assert attempt["status"] == "success", attempt
    artifact_meta = service.artifacts_snapshot()["farm_a"]
    assert artifact_meta["feature_schema_version"] == "1.1.0"
    assert RAIN_PROBABILITY_FEATURE in artifact_meta["feature_names"]
    assert artifact_meta["rain_probability_available"] is True
    assert artifact_meta["weather_provenance"]["weather_available"] is True
    assert artifact_meta["weather_provenance"]["schema_includes_rain"] is True
    assert artifact_meta["weather_provenance"]["used_rain_feature"] is True

    payload = service.forecast_all(now=T0_EPOCH)
    assert payload["weather_available"] is True
    assert payload["feature_schema"] == list(feature_names(True))
    assert payload["rain_probability_available"] is True
    farm = payload["farms"][0]
    assert farm["weather_input"]["model_uses_weather"] is True
    assert farm["weather_input"]["feature_value"] is not None
    assert farm["rain_probability_available"] is True

    # A service with the weather provider connected but an old no-rain artifact
    # stays compatible and does not pretend that the model used weather.
    old_service = ForecastService(
        db,
        WorldState(clock=lambda: T0),
        clock=lambda: T0,
        artifact_dir=tmp_path / "old_models",
        manifest_path=tmp_path / "old_manifest.json",
        hardware="sim",
        retrain_interval_s=1800.0,
        weather=None,
    )
    old_attempt = old_service.retrain(now=T0_EPOCH)
    assert old_attempt["status"] == "success", old_attempt
    old_meta = old_service.artifacts_snapshot()["farm_a"]
    assert RAIN_PROBABILITY_FEATURE not in old_meta["feature_names"]
    assert old_meta["feature_schema_version"] == "1.0.0"

    connected = ForecastService(
        db,
        WorldState(clock=lambda: T0),
        clock=lambda: T0,
        artifact_dir=tmp_path / "old_models",
        manifest_path=tmp_path / "old_manifest.json",
        hardware="sim",
        retrain_interval_s=1800.0,
        weather=None,
        train_on_init=False,
    )
    connected.weather = weather  # provider connected; loaded artifact is old schema
    old_payload = connected.forecast_all(now=T0_EPOCH)
    assert old_payload["weather_available"] is True
    assert old_payload["rain_probability_available"] is False
    assert old_payload["feature_schema"] == list(feature_names(False))
    old_farm = old_payload["farms"][0]
    assert old_farm["weather_input"]["provider_connected"] is True
    assert old_farm["weather_input"]["available"] is True
    assert old_farm["weather_input"]["model_uses_weather"] is False
    assert old_farm["weather_input"]["reason"] == "MODEL_SCHEMA_WITHOUT_RAIN"
    assert old_farm["rain_probability_available"] is False


# =====================================
# API / OFFLINE
# =====================================


def test_weather_api_returns_unavailable_offline_without_traces(tmp_path):
    settings = Settings(
        db_path=tmp_path / "db.sqlite",
        app_env="test",
        hardware="sim",
        weather_enabled=True,
        weather_cache_path=tmp_path / "cache.json",
    )
    app = create_app(
        settings=settings,
        bridge_factory=lambda s, i: FakeBridge(),
        alert_monitor_enabled=False,
    )
    with TestClient(app) as client:
        response = client.get("/api/weather")
        assert response.status_code == 200
        body = response.json()
        assert body["provider"] == "open-meteo"
        assert body["status"] == "UNAVAILABLE"
        assert body["derived_rain_feature"]["available"] is False
        assert body["derived_rain_feature"]["value"] is None
        assert body["attribution"] == "Weather data: Open-Meteo"
        assert body["hourly"] == []
        assert "Traceback" not in response.text
        # Existing forecast endpoint still works offline.
        forecast = client.get("/api/forecast")
        assert forecast.status_code == 200
        assert forecast.json()["weather_available"] is False


def test_invalid_lat_lon_env_fail_configuration_validation(monkeypatch):
    monkeypatch.setenv("LATITUDE", "95")
    with pytest.raises(ConfigurationError):
        Settings.from_env()
