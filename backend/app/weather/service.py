"""Weather service: cache, states, persistence, six-hour rain feature, events."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.app.weather.open_meteo import (
    DEFAULT_FORECAST_DAYS,
    PROVIDER_NAME,
    HourlyWeather,
    OpenMeteoProvider,
    WeatherForecastData,
    WeatherProviderError,
)

LOG = logging.getLogger("samanvay.weather")

STATE_LIVE = "LIVE"
STATE_CACHED = "CACHED"
STATE_STALE = "STALE"
STATE_UNAVAILABLE = "UNAVAILABLE"
STATE_ERROR = "ERROR"
TRANSIENT_ERRORS = {"TIMEOUT", "HTTP_ERROR", "NETWORK_ERROR"}


def _naive_iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, UTC).isoformat()


def _epoch(value: datetime | float | int) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    return float(value.replace(tzinfo=UTC).timestamp())


def derive_six_hour_rain(
    hourly: tuple[HourlyWeather, ...] | list[HourlyWeather],
    *,
    now: float,
) -> dict[str, Any]:
    """Maximum hourly precipitation probability over the next six hourly periods.

    This is the maximum of six individual hourly probabilities, not the
    mathematical probability of any rain during the whole window. All six
    periods must exist and each must carry a genuine probability value.
    """
    hour_start = int(math.floor(float(now) / 3600.0) * 3600)
    upcoming = [item for item in hourly if item.timestamp >= hour_start]
    upcoming.sort(key=lambda item: item.timestamp)
    selected = upcoming[:6]
    base = {
        "available": False,
        "value": None,
        "unit": "%",
        "aggregation": "max",
        "method": "max_hourly_precipitation_probability",
        "window_hours": 6,
        "periods": [item.as_dict() for item in selected],
        "required_periods": 6,
        "reason": None,
        "note": (
            "Maximum hourly probability in the next six periods, "
            "not a combined event probability."
        ),
    }
    if len(selected) < 6:
        base["reason"] = "INSUFFICIENT_HOURLY_PERIODS"
        return base
    probabilities: list[float] = []
    for item in selected:
        value = item.precipitation_probability_pct
        if value is None or not math.isfinite(float(value)) or not 0.0 <= float(value) <= 100.0:
            base["reason"] = "MISSING_PRECIPITATION_PROBABILITY"
            return base
        probabilities.append(float(value))
    base["available"] = True
    base["value"] = max(probabilities)
    return base


class WeatherService:
    """Owns the latest valid Open-Meteo forecast, cache and runtime status."""

    def __init__(
        self,
        *,
        latitude: float = 27.7172,
        longitude: float = 85.3240,
        location_name: str = "Project site",
        timezone: str | None = None,
        provider: Any | None = None,
        clock: Callable[[], datetime | float] = time.time,
        events: Any | None = None,
        cache_path: Path | None = None,
        cache_ttl_s: float = 1800.0,
        stale_after_s: float = 7200.0,
        retries: int = 2,
        monitor_poll_s: float = 60.0,
        disabled_reason: str | None = None,
        intelligence_config: Any | None = None,
    ) -> None:
        if provider is None and disabled_reason is None:
            provider = OpenMeteoProvider(
                latitude=latitude,
                longitude=longitude,
                timeout_s=5.0,
                forecast_days=DEFAULT_FORECAST_DAYS,
            )
        if cache_ttl_s <= 0:
            raise ValueError("cache_ttl_s must be positive")
        if stale_after_s < cache_ttl_s:
            raise ValueError("stale_after_s must be >= cache_ttl_s")
        self.provider = provider
        self.provider_name = getattr(provider, "name", PROVIDER_NAME)
        self.latitude = float(latitude)
        self.longitude = float(longitude)
        self.location_name = location_name
        self.default_timezone = timezone
        self.clock = clock
        self.events = events
        self.cache_path = Path(cache_path) if cache_path is not None else None
        self.cache_ttl_s = float(cache_ttl_s)
        self.stale_after_s = float(stale_after_s)
        self.retries = max(0, int(retries))
        self.monitor_poll_s = max(0.05, float(monitor_poll_s))
        self.disabled_reason = disabled_reason
        self.intelligence_config = intelligence_config
        self.forecast: WeatherForecastData | None = None
        self._source = "cache" if self._load_cache() else None
        self._last_success_at: float | None = (
            self.forecast.fetched_at if self.forecast is not None else None
        )
        self._last_attempt_at: float | None = None
        self._last_error: str | None = None
        self._last_error_message: str | None = None
        self._last_attempt_failed = False
        self._source = "cache" if self.forecast is not None else None
        self._lock = asyncio.Lock()
        self._event_signature: str | None = None
        self._stop_event: asyncio.Event | None = None

    # ------------------------------------------------------------------
    # Clock and cache persistence
    # ------------------------------------------------------------------
    def _now(self) -> float:
        return _epoch(self.clock())

    def _load_cache(self) -> bool:
        if self.cache_path is None or not self.cache_path.is_file():
            return False
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if not isinstance(raw, Mapping):
                return False
            forecast = WeatherForecastData.from_dict(raw)
            if not forecast.hourly:
                return False
            self.forecast = forecast
            return True
        except Exception:  # noqa: BLE001 - bad cache is ignored, not fatal
            LOG.warning("Ignoring unreadable weather cache: %s", self.cache_path)
            return False

    def _persist(self) -> None:
        if self.cache_path is None or self.forecast is None:
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.cache_path.with_suffix(self.cache_path.suffix + ".tmp")
            temp.write_text(
                json.dumps(self.forecast.as_dict(), indent=2) + "\n",
                encoding="utf-8",
            )
            temp.replace(self.cache_path)
        except OSError:
            LOG.exception("Weather cache could not be persisted")

    # ------------------------------------------------------------------
    # Status and payload
    # ------------------------------------------------------------------
    def _latest_period_end(self) -> float | None:
        if self.forecast is None or not self.forecast.hourly:
            return None
        return max(item.timestamp for item in self.forecast.hourly) + 3600.0

    def _state(self, now: float) -> tuple[str, str | None]:
        if self.forecast is None:
            if self.disabled_reason:
                return STATE_UNAVAILABLE, self.disabled_reason
            if self._last_attempt_failed:
                return STATE_ERROR, self._last_error or "PROVIDER_ERROR"
            return STATE_UNAVAILABLE, "NO_CACHED_FORECAST"
        age = max(0.0, now - self.forecast.fetched_at)
        last_period_end = self._latest_period_end()
        if age > self.stale_after_s:
            return STATE_STALE, "CACHE_TOO_OLD"
        if last_period_end is not None and last_period_end <= now:
            return STATE_STALE, "FORECAST_EXPIRED"
        if self._last_attempt_failed:
            return STATE_CACHED, self._last_error or "PROVIDER_ERROR"
        if self._source == "live" and age <= self.cache_ttl_s and self._last_success_at is not None:
            return STATE_LIVE, None
        return STATE_CACHED, None

    def feature(self, now: float | None = None) -> dict[str, Any]:
        """Return the six-hour rain feature with freshness and provenance."""
        now_s = self._now() if now is None else float(now)
        state, reason = self._state(now_s)
        forecast = self.forecast
        derived = (
            derive_six_hour_rain(forecast.hourly, now=now_s)
            if forecast is not None
            else {
                "available": False,
                "value": None,
                "unit": "%",
                "aggregation": "max",
                "method": "max_hourly_precipitation_probability",
                "window_hours": 6,
                "periods": [],
                "required_periods": 6,
                "reason": "NO_CACHED_FORECAST",
                "note": (
                    "Maximum hourly probability in the next six periods, "
                    "not a combined event probability."
                ),
            }
        )
        operational = state in (STATE_LIVE, STATE_CACHED) and derived.get("available")
        payload = {
            **derived,
            "available": bool(operational),
            "source": f"{self.provider_name} ({self.location_name})",
            "provider": self.provider_name,
            "forecast_created_at": (int(forecast.fetched_at) if forecast is not None else None),
            "forecast_created_at_iso": (
                _naive_iso(forecast.fetched_at) if forecast is not None else None
            ),
            "forecast_age_s": (
                round(max(0.0, now_s - forecast.fetched_at), 1) if forecast is not None else None
            ),
            "freshness": state,
            "status": state,
            "stale": state == STATE_STALE,
            "reason": (
                None
                if operational
                else (
                    reason
                    if state in (STATE_STALE, STATE_UNAVAILABLE, STATE_ERROR)
                    else derived.get("reason")
                )
            ),
            "weather_adjustment_available": bool(operational),
        }
        if not operational:
            payload["value"] = None
        return payload

    def feature_at(self, ts: float) -> dict[str, Any]:
        """Six-hour rain feature anchored to a historical/training timestamp."""
        if self.forecast is None:
            return {
                "available": False,
                "value": None,
                "reason": "NO_CACHED_FORECAST",
                "source": self.provider_name,
            }
        derived = derive_six_hour_rain(self.forecast.hourly, now=ts)
        if not derived["available"]:
            return {
                **derived,
                "value": None,
                "reason": derived.get("reason") or "RAIN_FEATURE_UNAVAILABLE",
                "source": self.provider_name,
                "forecast_created_at": int(self.forecast.fetched_at),
            }
        return {
            **derived,
            "available": True,
            "reason": None,
            "source": self.provider_name,
            "forecast_created_at": int(self.forecast.fetched_at),
        }

    def payload(self, now: float | None = None) -> dict[str, Any]:
        now_s = self._now() if now is None else float(now)
        state, reason = self._state(now_s)
        forecast = self.forecast
        feature = self.feature(now_s)
        coords = {
            "latitude": forecast.latitude if forecast else self.latitude,
            "longitude": forecast.longitude if forecast else self.longitude,
            "requested_latitude": self.latitude,
            "requested_longitude": self.longitude,
        }
        hourly = [item.as_dict() for item in forecast.hourly] if forecast else []
        nearest = self._nearest_hourly(forecast, now_s) if forecast else None
        payload = {
            "provider": self.provider_name,
            "enabled": self.disabled_reason is None,
            "location": {
                "name": self.location_name,
                "timezone": (forecast.timezone if forecast else (self.default_timezone or "auto")),
            },
            "coordinates": coords,
            "latitude": coords["latitude"],
            "longitude": coords["longitude"],
            "timezone": (forecast.timezone if forecast else (self.default_timezone or "auto")),
            "timezone_abbreviation": (forecast.timezone_abbreviation if forecast else None),
            "utc_offset_seconds": forecast.utc_offset_seconds if forecast else None,
            "provider_status": state,
            "status": state,
            "cache_age_s": (
                round(max(0.0, now_s - forecast.fetched_at), 1) if forecast is not None else None
            ),
            "cache_ttl_s": self.cache_ttl_s,
            "stale_after_s": self.stale_after_s,
            "last_successful_fetch": (
                int(self._last_success_at) if self._last_success_at is not None else None
            ),
            "last_successful_fetch_iso": _naive_iso(self._last_success_at),
            "last_attempted_fetch": (
                int(self._last_attempt_at) if self._last_attempt_at is not None else None
            ),
            "last_attempted_fetch_iso": _naive_iso(self._last_attempt_at),
            "error_reason": reason,
            "error_category": self._last_error if self._last_attempt_failed else None,
            "error_message": self._last_error_message if self._last_attempt_failed else None,
            "hourly": hourly,
            "current": nearest,
            "derived_rain_feature": {
                **feature,
                "forecast_interval": {
                    "start": (
                        int(forecast.hourly[0].timestamp) if forecast and forecast.hourly else None
                    ),
                    "end": (
                        int(forecast.hourly[-1].timestamp + 3600)
                        if forecast and forecast.hourly
                        else None
                    ),
                },
            },
            "feature": feature,
            "attribution": "Weather data: Open-Meteo",
            "source": "Open-Meteo",
            "simulated": False,
            "generated_at": int(now_s),
        }
        # S-22A: derive structured insights from the same normalized S-19 payload.
        # No second provider is created and the S-19 feature above is unchanged.
        from backend.app.weather.intelligence import analyze_weather_payload

        intelligence = analyze_weather_payload(
            payload,
            now=now_s,
            config=self.intelligence_config,
        )
        payload["weather_intelligence"] = intelligence
        payload["insights"] = intelligence.get("insights", [])
        return payload

    @staticmethod
    def _nearest_hourly(forecast: WeatherForecastData, now: float) -> dict[str, Any] | None:
        if not forecast.hourly:
            return None
        current_hour = int(math.floor(now / 3600.0) * 3600)
        upcoming = [item for item in forecast.hourly if item.timestamp >= current_hour]
        candidates = upcoming or list(forecast.hourly)
        nearest = min(candidates, key=lambda item: abs(item.timestamp - current_hour))
        return {
            **nearest.as_dict(),
            "is_forecast_hour": True,
        }

    # ------------------------------------------------------------------
    # Refresh and cache fallback
    # ------------------------------------------------------------------
    async def refresh(self, *, force: bool = False) -> dict[str, Any]:
        now_s = self._now()
        if (
            not force
            and self.forecast is not None
            and now_s - self.forecast.fetched_at < self.cache_ttl_s
            and not self._last_attempt_failed
        ):
            return self.payload(now_s)
        async with self._lock:
            now_s = self._now()
            if (
                not force
                and self.forecast is not None
                and now_s - self.forecast.fetched_at < self.cache_ttl_s
                and not self._last_attempt_failed
            ):
                return self.payload(now_s)
            await self._refresh_locked(now_s)
        return self.payload()

    async def _refresh_locked(self, now_s: float) -> None:
        self._last_attempt_at = now_s
        if self.provider is None:
            self._last_attempt_failed = True
            self._last_error = self.disabled_reason or "WEATHER_DISABLED"
            self._last_error_message = "Weather provider is disabled or unavailable."
            self._publish_if_changed()
            return
        attempts = 1 + self.retries
        last_error: WeatherProviderError | None = None
        for attempt in range(attempts):
            try:
                forecast = await self.provider.fetch(fetched_at=self._now())
                if (
                    abs(forecast.requested_latitude - self.latitude) > 1e-6
                    or abs(forecast.requested_longitude - self.longitude) > 1e-6
                ):
                    raise WeatherProviderError(
                        "Provider returned a forecast for another location",
                        "COORDINATE_MISMATCH",
                    )
                self.forecast = forecast
                self._last_success_at = forecast.fetched_at
                self._last_attempt_at = self._now()
                self._last_error = None
                self._last_error_message = None
                self._last_attempt_failed = False
                self._source = "live"
                self._persist()
                self._publish_if_changed()
                return
            except WeatherProviderError as exc:
                last_error = exc
                if exc.code not in TRANSIENT_ERRORS or attempt + 1 >= attempts:
                    break
                await asyncio.sleep(0.1)
            except Exception:  # noqa: BLE001 - provider failures never crash the app
                LOG.exception("Unexpected weather provider failure")
                last_error = WeatherProviderError(
                    "Weather provider failed unexpectedly", "PROVIDER_ERROR"
                )
                break
        self._last_attempt_failed = True
        self._last_error = last_error.code if last_error else "PROVIDER_ERROR"
        self._last_error_message = last_error.message if last_error else "Weather provider failed"
        self._publish_if_changed()

    def _signature(self, payload: Mapping[str, Any]) -> str:
        forecast = self.forecast
        hourly_sig = ""
        if forecast is not None:
            hourly_sig = ";".join(
                f"{item.timestamp}:{item.temperature_c}:{item.precipitation_probability_pct}:{item.precipitation_mm}"
                for item in forecast.hourly
            )
        feature = payload.get("feature") or {}
        return "|".join(
            str(value)
            for value in (
                payload.get("status"),
                payload.get("error_reason"),
                payload.get("error_category"),
                forecast.timezone if forecast is not None else None,
                feature.get("value") if isinstance(feature, Mapping) else None,
                feature.get("available") if isinstance(feature, Mapping) else None,
                hourly_sig,
            )
        )

    def _publish_if_changed(self) -> None:
        payload = self.payload()
        signature = self._signature(payload)
        if signature == self._event_signature:
            return
        self._event_signature = signature
        if self.events is not None:
            try:
                self.events.publish("weather_update", payload)
            except Exception:  # noqa: BLE001 - events never break weather
                LOG.exception("Weather update event publish failed")

    async def run_monitor(self) -> None:
        """Refresh immediately, then poll and refresh after the cache TTL."""
        self._stop_event = asyncio.Event()
        while not self._stop_event.is_set():
            try:
                await self.refresh()
            except Exception:  # noqa: BLE001 - monitor must keep running
                LOG.exception("Weather monitor refresh failed")
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.monitor_poll_s)
            except TimeoutError:
                continue

    async def stop_monitor(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
