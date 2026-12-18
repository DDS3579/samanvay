"""Open-Meteo hourly forecast provider and strict response normalization."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
PROVIDER_NAME = "open-meteo"
HOURLY_VARIABLES = ("temperature_2m", "precipitation_probability", "precipitation")
DEFAULT_FORECAST_DAYS = 2


class WeatherProviderError(RuntimeError):
    code = "WEATHER_PROVIDER_ERROR"

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code


def validate_coordinates(latitude: float, longitude: float) -> tuple[float, float]:
    for value, name, low, high in (
        (latitude, "latitude", -90.0, 90.0),
        (longitude, "longitude", -180.0, 180.0),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise WeatherProviderError(f"{name} must be a finite number", "INVALID_COORDINATES")
        if not math.isfinite(float(value)) or not low <= float(value) <= high:
            raise WeatherProviderError(f"{name} is outside {low}..{high}", "INVALID_COORDINATES")
    return float(latitude), float(longitude)


@dataclass(frozen=True)
class HourlyWeather:
    timestamp: int
    timestamp_local: str
    temperature_c: float | None
    precipitation_probability_pct: float | None
    precipitation_mm: float | None

    def as_dict(self) -> dict[str, Any]:
        dt = datetime.fromtimestamp(self.timestamp, UTC)
        return {
            "timestamp": int(self.timestamp),
            "timestamp_iso": dt.isoformat(),
            "time_local": self.timestamp_local,
            "temperature_c": self.temperature_c,
            "precipitation_probability_pct": self.precipitation_probability_pct,
            "precipitation_mm": self.precipitation_mm,
        }


@dataclass(frozen=True)
class WeatherForecastData:
    provider: str
    requested_latitude: float
    requested_longitude: float
    latitude: float
    longitude: float
    timezone: str
    timezone_abbreviation: str | None
    utc_offset_seconds: int
    fetched_at: float
    hourly: tuple[HourlyWeather, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "requested_latitude": self.requested_latitude,
            "requested_longitude": self.requested_longitude,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "timezone": self.timezone,
            "timezone_abbreviation": self.timezone_abbreviation,
            "utc_offset_seconds": self.utc_offset_seconds,
            "fetched_at": self.fetched_at,
            "hourly": [item.as_dict() for item in self.hourly],
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> WeatherForecastData:
        hourly: list[HourlyWeather] = []
        for item in raw.get("hourly") or []:
            hourly.append(
                HourlyWeather(
                    timestamp=int(item["timestamp"]),
                    timestamp_local=str(item.get("time_local") or ""),
                    temperature_c=_nullable_float(item.get("temperature_c")),
                    precipitation_probability_pct=_nullable_float(
                        item.get("precipitation_probability_pct")
                    ),
                    precipitation_mm=_nullable_float(item.get("precipitation_mm")),
                )
            )
        return cls(
            provider=str(raw.get("provider") or PROVIDER_NAME),
            requested_latitude=float(raw["requested_latitude"]),
            requested_longitude=float(raw["requested_longitude"]),
            latitude=float(raw["latitude"]),
            longitude=float(raw["longitude"]),
            timezone=str(raw["timezone"]),
            timezone_abbreviation=(
                str(raw["timezone_abbreviation"])
                if raw.get("timezone_abbreviation") is not None
                else None
            ),
            utc_offset_seconds=int(raw["utc_offset_seconds"]),
            fetched_at=float(raw["fetched_at"]),
            hourly=tuple(hourly),
        )


def _nullable_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def normalize_open_meteo_payload(
    payload: Any,
    *,
    requested_latitude: float,
    requested_longitude: float,
    fetched_at: float,
) -> WeatherForecastData:
    """Validate and normalize an Open-Meteo response into UTC hourly periods."""
    req_lat, req_lon = validate_coordinates(requested_latitude, requested_longitude)
    if not isinstance(payload, Mapping):
        raise WeatherProviderError("Response is not a JSON object", "MALFORMED_RESPONSE")

    latitude = _nullable_float(payload.get("latitude"))
    longitude = _nullable_float(payload.get("longitude"))
    if latitude is None or longitude is None:
        raise WeatherProviderError("Returned coordinates are missing", "INVALID_RESPONSE")
    try:
        validate_coordinates(latitude, longitude)
    except WeatherProviderError as exc:
        raise WeatherProviderError("Returned coordinates are invalid", exc.code) from None
    if abs(latitude - req_lat) > 1.5 or abs(longitude - req_lon) > 1.5:
        raise WeatherProviderError(
            "Returned coordinates do not match requested coordinates",
            "COORDINATE_MISMATCH",
        )

    timezone = payload.get("timezone")
    if not isinstance(timezone, str) or not timezone.strip():
        raise WeatherProviderError("Timezone metadata is missing", "INVALID_TIMEZONE")
    offset_raw = payload.get("utc_offset_seconds")
    if isinstance(offset_raw, bool) or not isinstance(offset_raw, (int, float)):
        raise WeatherProviderError("utc_offset_seconds is missing", "INVALID_TIMEZONE")
    offset = float(offset_raw)
    if not offset.is_integer() or not -12 * 3600 <= offset <= 14 * 3600:
        raise WeatherProviderError("utc_offset_seconds is invalid", "INVALID_TIMEZONE")
    utc_offset_seconds = int(offset)
    abbreviation = payload.get("timezone_abbreviation")
    if abbreviation is not None and not isinstance(abbreviation, str):
        raise WeatherProviderError("Timezone abbreviation is invalid", "INVALID_TIMEZONE")

    hourly = payload.get("hourly")
    units = payload.get("hourly_units")
    if not isinstance(hourly, Mapping) or not isinstance(units, Mapping):
        raise WeatherProviderError("Hourly forecast section is missing", "INVALID_RESPONSE")
    for key in ("time", *HOURLY_VARIABLES):
        if key not in hourly:
            raise WeatherProviderError(f"Missing hourly variable {key}", "MISSING_VARIABLE")
    for key, expected in (
        ("temperature_2m", "C"),
        ("precipitation_probability", "%"),
        ("precipitation", "mm"),
    ):
        unit = units.get(key)
        if not isinstance(unit, str) or expected.lower() not in unit.lower():
            raise WeatherProviderError(f"Unexpected unit for {key}", "INVALID_UNITS")

    times = hourly.get("time")
    arrays: dict[str, Any] = {key: hourly.get(key) for key in HOURLY_VARIABLES}
    if not isinstance(times, list) or not times:
        raise WeatherProviderError("Hourly time array is missing", "INVALID_RESPONSE")
    for key, values in arrays.items():
        if not isinstance(values, list):
            raise WeatherProviderError(f"Hourly array {key} is not a list", "INVALID_RESPONSE")
        if len(values) != len(times):
            raise WeatherProviderError(
                f"Hourly array {key} length does not match time",
                "MISMATCHED_ARRAYS",
            )

    periods: list[HourlyWeather] = []
    previous_ts: int | None = None
    for index, raw_time in enumerate(times):
        if not isinstance(raw_time, str) or not raw_time.strip():
            raise WeatherProviderError("Invalid hourly timestamp", "INVALID_TIMESTAMP")
        text = raw_time.strip()
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            raise WeatherProviderError("Invalid hourly timestamp", "INVALID_TIMESTAMP") from None
        if parsed.tzinfo is None:
            epoch = parsed.replace(tzinfo=UTC).timestamp() - utc_offset_seconds
        else:
            epoch = parsed.timestamp()
        timestamp = int(round(epoch))
        if previous_ts is not None and timestamp <= previous_ts:
            raise WeatherProviderError("Hourly timestamps are not increasing", "INVALID_TIMESTAMP")
        previous_ts = timestamp

        temp = _checked_value(arrays["temperature_2m"][index], "temperature_2m", -90.0, 60.0)
        probability = _checked_value(
            arrays["precipitation_probability"][index],
            "precipitation_probability",
            0.0,
            100.0,
        )
        precipitation = _checked_value(arrays["precipitation"][index], "precipitation", 0.0, 1000.0)
        periods.append(
            HourlyWeather(
                timestamp=timestamp,
                timestamp_local=text,
                temperature_c=temp,
                precipitation_probability_pct=probability,
                precipitation_mm=precipitation,
            )
        )
    return WeatherForecastData(
        provider=PROVIDER_NAME,
        requested_latitude=req_lat,
        requested_longitude=req_lon,
        latitude=latitude,
        longitude=longitude,
        timezone=timezone.strip(),
        timezone_abbreviation=abbreviation.strip() if isinstance(abbreviation, str) else None,
        utc_offset_seconds=utc_offset_seconds,
        fetched_at=float(fetched_at),
        hourly=tuple(periods),
    )


def _checked_value(value: Any, name: str, low: float, high: float) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WeatherProviderError(f"Hourly {name} is not numeric", "INVALID_RESPONSE")
    number = float(value)
    if not math.isfinite(number) or not low <= number <= high:
        raise WeatherProviderError(f"Hourly {name} is outside valid bounds", "INVALID_VALUE")
    return number


class OpenMeteoProvider:
    """Asynchronous Open-Meteo HTTP client. HTTP handling stays in this module."""

    name = PROVIDER_NAME

    def __init__(
        self,
        *,
        latitude: float,
        longitude: float,
        timeout_s: float = 5.0,
        forecast_days: int = DEFAULT_FORECAST_DAYS,
        base_url: str = OPEN_METEO_URL,
    ) -> None:
        self.latitude, self.longitude = validate_coordinates(latitude, longitude)
        if timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        self.timeout_s = float(timeout_s)
        self.forecast_days = int(forecast_days)
        self.base_url = base_url

    def request_params(self) -> dict[str, Any]:
        return {
            "latitude": self.latitude,
            "longitude": self.longitude,
            "hourly": ",".join(HOURLY_VARIABLES),
            "forecast_days": self.forecast_days,
            "timezone": "auto",
        }

    async def fetch(self, *, fetched_at: float) -> WeatherForecastData:
        params = self.request_params()
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout_s),
                follow_redirects=True,
            ) as client:
                response = await client.get(self.base_url, params=params)
                response.raise_for_status()
        except httpx.TimeoutException:
            raise WeatherProviderError("Open-Meteo request timed out", "TIMEOUT") from None
        except httpx.HTTPStatusError as exc:
            raise WeatherProviderError(
                f"Open-Meteo returned HTTP {exc.response.status_code}", "HTTP_ERROR"
            ) from None
        except httpx.HTTPError:
            raise WeatherProviderError(
                "Open-Meteo network request failed", "NETWORK_ERROR"
            ) from None
        try:
            payload = response.json()
        except ValueError:
            raise WeatherProviderError(
                "Open-Meteo returned invalid JSON", "MALFORMED_JSON"
            ) from None
        try:
            return normalize_open_meteo_payload(
                payload,
                requested_latitude=self.latitude,
                requested_longitude=self.longitude,
                fetched_at=fetched_at,
            )
        except WeatherProviderError:
            raise
        except Exception:  # noqa: BLE001 - malformed provider data must not leak
            raise WeatherProviderError(
                "Open-Meteo response is invalid", "INVALID_RESPONSE"
            ) from None
