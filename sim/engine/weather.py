"""Deterministic local weather model (S-13).

No external APIs. Daily temperature cycle, deterministic daily variation from
a seeded stream, heatwaves, actual rain events and separate rain forecasts.
A forecast is never treated as rain.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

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
        for event in self.rain_events:
            if event.intensity_mm_per_hour < 0.0:
                raise WeatherError("Rain intensity must be zero or positive.")
        for forecast in self.forecasts:
            if not 0.0 <= forecast.probability_pct <= 100.0:
                raise WeatherError("Forecast probability must be 0..100.")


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

    def light_lux(self, elapsed_s: float, *, start_epoch_s: float = 0.0) -> float:
        absolute_hour = ((float(start_epoch_s) + float(elapsed_s)) % 86400.0) / 3600.0
        if absolute_hour < 6.0 or absolute_hour > 18.0:
            return 0.0
        phase = (absolute_hour - 6.0) / 12.0
        return round(20000.0 * math.sin(math.pi * phase), 0)
