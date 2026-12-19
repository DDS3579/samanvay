"""Deterministic local weather model (S-13, extended for S-22A forecasts).

No external APIs. Daily temperature cycle, deterministic daily variation from
a seeded stream, heatwaves, actual rain events and separate rain forecasts.
A forecast is never treated as rain. `forecast_payload()` exposes normalized
hourly data in the same shape as the S-19 provider so the weather-intelligence
engine can analyze simulated scenarios without any live Open-Meteo call.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sim.engine import random as sim_random


class WeatherError(ValueError):
    """Invalid weather configuration."""


@dataclass(frozen=True)
class Heatwave:
    start_s: float
    duration_s: float
    temp_delta_c: float = 8.0
    humidity_delta_pct: float = -10.0

    def active(self, elapsed_s: float) -> bool:
        return self.start_s <= elapsed_s < self.start_s + self.duration_s


@dataclass(frozen=True)
class RainEvent:
    start_s: float
    duration_s: float
    intensity_mm_per_hour: float

    def active(self, elapsed_s: float) -> bool:
        return self.start_s <= elapsed_s < self.start_s + self.duration_s


@dataclass(frozen=True)
class RainForecast:
    start_s: float
    duration_s: float
    probability_pct: float
    # Forecast precipitation amount, separate from probability and from actual rain.
    expected_mm_per_hour: float = 0.0

    def active(self, elapsed_s: float) -> bool:
        return self.start_s <= elapsed_s < self.start_s + self.duration_s


@dataclass(frozen=True)
class ForecastState:
    """Simulated stale or unavailable forecast state window."""

    start_s: float
    duration_s: float
    status: str = "STALE"

    def active(self, elapsed_s: float) -> bool:
        return self.start_s <= elapsed_s < self.start_s + self.duration_s


@dataclass(frozen=True)
class WeatherConfig:
    min_temp_c: float = 18.0
    max_temp_c: float = 32.0
    min_hour: float = 4.0
    humidity_min_pct: float = 40.0
    humidity_max_pct: float = 80.0
    daily_variation_c: float = 1.5
    heatwaves: tuple[Heatwave, ...] = ()
    rain_events: tuple[RainEvent, ...] = ()
    forecasts: tuple[RainForecast, ...] = ()
    forecast_states: tuple[ForecastState, ...] = ()
    forecast_hours: int = 48
    provenance: str = "simulated"

    def __post_init__(self) -> None:
        if self.max_temp_c <= self.min_temp_c:
            raise WeatherError("max_temp_c must be greater than min_temp_c.")
        if not 0.0 <= self.min_hour < 24.0:
            raise WeatherError("min_hour must be within 0..24.")
        if not 0.0 <= self.humidity_min_pct <= self.humidity_max_pct <= 100.0:
            raise WeatherError("Humidity bounds must be within 0..100 and ordered.")
        if self.daily_variation_c < 0.0:
            raise WeatherError("daily_variation_c must be zero or positive.")
        if self.forecast_hours < 6:
            raise WeatherError("forecast_hours must be at least 6.")
        for event in self.rain_events:
            if event.intensity_mm_per_hour < 0.0:
                raise WeatherError("Rain intensity must be zero or positive.")
        for forecast in self.forecasts:
            if not 0.0 <= forecast.probability_pct <= 100.0:
                raise WeatherError("Forecast probability must be 0..100.")
            if forecast.expected_mm_per_hour < 0.0:
                raise WeatherError("Forecast precipitation must be zero or positive.")
        for state in self.forecast_states:
            if state.status not in ("STALE", "UNAVAILABLE"):
                raise WeatherError("Forecast state must be STALE or UNAVAILABLE.")


@dataclass(frozen=True)
class WeatherSample:
    air_temp_c: float
    humidity_pct: float
    rain_mm_per_hour: float
    heatwave: bool
    rain_intensity: float = 0.0
    forecast_probability_pct: float | None = None


@dataclass
class WeatherModel:
    config: WeatherConfig = field(default_factory=WeatherConfig)
    seed: int = 1337

    def _daily_variation(self, day_index: int) -> float:
        rng = sim_random.stream(self.seed, "weather", "day", int(day_index))
        amplitude = self.config.daily_variation_c
        return rng.uniform(-amplitude, amplitude)

    def sample(self, elapsed_s: float, *, start_epoch_s: float = 0.0) -> WeatherSample:
        elapsed = max(0.0, float(elapsed_s))
        seconds_in_day = 86400.0
        absolute_hour = ((float(start_epoch_s) + elapsed) % seconds_in_day) / 3600.0
        day_index = int((float(start_epoch_s) + elapsed) // seconds_in_day)

        cfg = self.config
        phase = (absolute_hour - cfg.min_hour) % 24.0
        shape = 0.5 * (1.0 - math.cos(2.0 * math.pi * phase / 24.0))
        temp = cfg.min_temp_c + (cfg.max_temp_c - cfg.min_temp_c) * shape
        temp += self._daily_variation(day_index)
        humidity = cfg.humidity_max_pct - (
            cfg.humidity_max_pct - cfg.humidity_min_pct
        ) * shape

        heatwave = False
        for wave in cfg.heatwaves:
            if wave.active(elapsed):
                heatwave = True
                temp += wave.temp_delta_c
                humidity += wave.humidity_delta_pct

        rain_mm_h = 0.0
        for event in cfg.rain_events:
            if event.active(elapsed):
                rain_mm_h += event.intensity_mm_per_hour
        if rain_mm_h > 0.0:
            humidity += min(20.0, rain_mm_h * 8.0)

        forecast_pct: float | None = None
        for forecast in cfg.forecasts:
            if forecast.active(elapsed):
                forecast_pct = max(forecast_pct or 0.0, forecast.probability_pct)

        return WeatherSample(
            air_temp_c=round(max(-10.0, min(60.0, temp)), 3),
            humidity_pct=round(max(0.0, min(100.0, humidity)), 3),
            rain_mm_per_hour=round(rain_mm_h, 6),
            heatwave=heatwave,
            rain_intensity=round(rain_mm_h, 6),
            forecast_probability_pct=forecast_pct,
        )

    def forecast_state(self, elapsed_s: float) -> tuple[str, str | None]:
        """Return (status, reason) for the simulated forecast at elapsed time."""
        elapsed = max(0.0, float(elapsed_s))
        for state in self.config.forecast_states:
            if state.active(elapsed):
                if state.status == "STALE":
                    return "STALE", "SIMULATED_FORECAST_STALE"
                return "UNAVAILABLE", "SIMULATED_FORECAST_UNAVAILABLE"
        return "LIVE", None

    def forecast_payload(
        self,
        *,
        elapsed_s: float,
        now_epoch: float,
        start_epoch_s: float = 0.0,
        scenario_id: str | None = None,
        hours: int | None = None,
    ) -> dict:
        """Normalized deterministic hourly forecast for S-22A analysis.

        Temperature includes seeded daily variation and configured heatwaves.
        Precipitation probability and expected precipitation come from forecast
        windows only; actual rain events never enter the forecast payload.
        """
        cfg = self.config
        elapsed = max(0.0, float(elapsed_s))
        now = float(now_epoch)
        state, reason = self.forecast_state(elapsed)
        count = max(6, int(hours if hours is not None else cfg.forecast_hours))
        hour_start = int(math.floor(now / 3600.0) * 3600)

        periodic: list[dict] = []
        if state != "UNAVAILABLE":
            for index in range(count):
                ts = hour_start + index * 3600
                future_elapsed = max(0.0, elapsed + (ts - now))
                sample = self.sample(future_elapsed, start_epoch_s=start_epoch_s)
                active = [item for item in cfg.forecasts if item.active(future_elapsed)]
                probability: float | None = None
                expected_mm = 0.0
                if active:
                    probability = max(item.probability_pct for item in active)
                    expected_mm = sum(item.expected_mm_per_hour for item in active)
                else:
                    probability = 0.0
                periodic.append(
                    {
                        "timestamp": ts,
                        "time_local": datetime.fromtimestamp(ts, UTC)
                        .replace(tzinfo=None)
                        .isoformat(timespec="minutes"),
                        "temperature_c": sample.air_temp_c,
                        "precipitation_probability_pct": round(float(probability), 2),
                        "precipitation_mm": round(float(expected_mm), 3),
                    }
                )

        current_sample = self.sample(elapsed, start_epoch_s=start_epoch_s)
        current = (
            {
                **periodic[0],
                "is_forecast_hour": True,
            }
            if periodic
            else None
        )

        feature_available = bool(state == "LIVE" and len(periodic) >= 6)
        probabilities = [
            float(item["precipitation_probability_pct"])
            for item in periodic[:6]
            if item["precipitation_probability_pct"] is not None
        ]
        feature_value = max(probabilities) if feature_available and probabilities else None
        feature = {
            "available": bool(feature_available and feature_value is not None),
            "value": feature_value if feature_available else None,
            "unit": "%",
            "aggregation": "max",
            "method": "max_hourly_precipitation_probability",
            "window_hours": 6,
            "periods": periodic[:6] if feature_available else [],
            "required_periods": 6,
            "reason": (
                None
                if feature_available and feature_value is not None
                else (reason or "INSUFFICIENT_HOURLY_PERIODS")
            ),
            "source": f"Simulator ({scenario_id})" if scenario_id else "Simulator",
            "provider": "simulator",
            "forecast_created_at": int(now),
            "freshness": state,
            "status": state,
            "stale": state == "STALE",
            "simulated": True,
            "provenance": "SIMULATED",
        }
        source = f"Simulator ({scenario_id})" if scenario_id else "Simulator"
        return {
            "provider": "simulator",
            "enabled": True,
            "location": {
                "name": f"Simulated site ({scenario_id})" if scenario_id else "Simulated site",
                "timezone": "UTC",
            },
            "coordinates": {"latitude": None, "longitude": None},
            "timezone": "UTC",
            "timezone_abbreviation": "UTC",
            "provider_status": state,
            "status": state,
            "freshness": state,
            "forecast_created_at": int(now),
            "forecast_age_s": 0.0,
            "cache_age_s": 0.0,
            "cache_ttl_s": 0.0,
            "stale_after_s": 7200.0,
            "last_successful_fetch": int(now),
            "error_reason": reason,
            "hourly": periodic,
            "current": current,
            "derived_rain_feature": {
                **feature,
                "forecast_interval": {
                    "start": periodic[0]["timestamp"] if periodic else None,
                    "end": periodic[-1]["timestamp"] + 3600 if periodic else None,
                },
            },
            "feature": feature,
            "attribution": "Simulated weather data. Not Open-Meteo.",
            "source": source,
            "simulated": True,
            "provenance": "SIMULATED",
            "scenario_id": scenario_id,
            "seed": self.seed,
            "generated_at": int(now),
            "air_temp_c": current_sample.air_temp_c,
            "humidity_pct": current_sample.humidity_pct,
            "rain_mm_per_hour": current_sample.rain_mm_per_hour,
            "heatwave": current_sample.heatwave,
            "forecast_probability_pct": current_sample.forecast_probability_pct,
        }

    def light_lux(self, elapsed_s: float, *, start_epoch_s: float = 0.0) -> float:
        absolute_hour = ((float(start_epoch_s) + float(elapsed_s)) % 86400.0) / 3600.0
        if absolute_hour < 6.0 or absolute_hour > 18.0:
            return 0.0
        phase = (absolute_hour - 6.0) / 12.0
        return round(20000.0 * math.sin(math.pi * phase), 0)
