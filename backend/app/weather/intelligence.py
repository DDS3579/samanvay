"""S-22A weather intelligence engine.

Consumes the normalized hourly forecast produced by S-19 (or the deterministic
simulator forecast in the same normalized shape). Produces structured rainfall,
temperature and trend analysis plus evidence-backed insights. It never calls a
provider, never invents missing values and never turns a forecast into an
observed rainfall event.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from backend.app.weather.open_meteo import HourlyWeather

PROBABILITY_UNIT = "%"
TEMPERATURE_UNIT = "°C"
PRECIPITATION_UNIT = "mm"

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
INSIGHT_STATUS_ACTIVE = "active"
INSIGHT_STATUS_UNAVAILABLE = "unavailable"

FORBIDDEN_INSIGHT_TYPES = frozenset({"drought", "drought_declaration", "irrigation_command"})


class WeatherIntelligenceError(ValueError):
    """Invalid normalized forecast input. Carries a stable reason code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class WeatherIntelligenceConfig:
    """Configurable thresholds. Defaults match `packs/irrigation.yaml`."""

    pack: str = "irrigation"
    source: str = "defaults"
    error: str | None = None
    rainfall_probability_pct: float = 60.0
    high_rainfall_probability_pct: float = 80.0
    meaningful_precipitation_mm_6h: float = 1.0
    high_precipitation_mm_6h: float = 8.0
    low_rainfall_probability_pct: float = 25.0
    low_rainfall_mm_24h: float = 0.5
    temperature_rise_c: float = 4.0
    temperature_drop_c: float = 4.0
    heat_temperature_c: float = 35.0
    severe_heat_temperature_c: float = 40.0
    trend_window_hours: int = 6
    heat_window_hours: int = 12
    insight_validity_hours: int = 6
    rain_probability_change_pct: float = 20.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "pack": self.pack,
            "source": self.source,
            "error": self.error,
            "rainfall_probability_pct": self.rainfall_probability_pct,
            "high_rainfall_probability_pct": self.high_rainfall_probability_pct,
            "meaningful_precipitation_mm_6h": self.meaningful_precipitation_mm_6h,
            "high_precipitation_mm_6h": self.high_precipitation_mm_6h,
            "low_rainfall_probability_pct": self.low_rainfall_probability_pct,
            "low_rainfall_mm_24h": self.low_rainfall_mm_24h,
            "temperature_rise_c": self.temperature_rise_c,
            "temperature_drop_c": self.temperature_drop_c,
            "heat_temperature_c": self.heat_temperature_c,
            "severe_heat_temperature_c": self.severe_heat_temperature_c,
            "trend_window_hours": self.trend_window_hours,
            "heat_window_hours": self.heat_window_hours,
            "insight_validity_hours": self.insight_validity_hours,
            "rain_probability_change_pct": self.rain_probability_change_pct,
        }


CONFIG_KEYS: dict[str, type] = {
    "rainfall_probability_pct": float,
    "high_rainfall_probability_pct": float,
    "meaningful_precipitation_mm_6h": float,
    "high_precipitation_mm_6h": float,
    "low_rainfall_probability_pct": float,
    "low_rainfall_mm_24h": float,
    "temperature_rise_c": float,
    "temperature_drop_c": float,
    "heat_temperature_c": float,
    "severe_heat_temperature_c": float,
    "trend_window_hours": int,
    "heat_window_hours": int,
    "insight_validity_hours": int,
    "rain_probability_change_pct": float,
}

_PERCENT_KEYS = {
    "rainfall_probability_pct",
    "high_rainfall_probability_pct",
    "low_rainfall_probability_pct",
    "rain_probability_change_pct",
}
_POSITIVE_KEYS = {
    "meaningful_precipitation_mm_6h",
    "high_precipitation_mm_6h",
    "low_rainfall_mm_24h",
    "temperature_rise_c",
    "temperature_drop_c",
    "trend_window_hours",
    "heat_window_hours",
    "insight_validity_hours",
}


def config_from_mapping(
    data: Any,
    *,
    pack: str = "irrigation",
    source: str = "defaults",
    error: str | None = None,
) -> WeatherIntelligenceConfig:
    """Parse `policy.weather_intelligence` from a pack mapping without raising."""
    defaults = WeatherIntelligenceConfig(pack=pack, source=source, error=error)
    if data is None:
        return defaults
    if not isinstance(data, Mapping):
        return WeatherIntelligenceConfig(
            pack=pack, source=source, error="policy.weather_intelligence must be a mapping."
        )
    values: dict[str, Any] = {}
    errors: list[str] = []
    for key, caster in CONFIG_KEYS.items():
        if key not in data:
            continue
        raw = data[key]
        if isinstance(raw, bool):
            errors.append(f"{key} must be numeric.")
            continue
        try:
            value = caster(raw)
        except TypeError, ValueError:
            errors.append(f"{key} must be numeric.")
            continue
        if not math.isfinite(float(value)):
            errors.append(f"{key} must be finite.")
            continue
        if key in _PERCENT_KEYS and not 0.0 <= float(value) <= 100.0:
            errors.append(f"{key} must be 0-100.")
            continue
        if (
            key in ("heat_temperature_c", "severe_heat_temperature_c")
            and not -50.0 <= float(value) <= 70.0
        ):
            errors.append(f"{key} must be -50 to 70 °C.")
            continue
        if key in _POSITIVE_KEYS and float(value) <= 0.0:
            errors.append(f"{key} must be positive.")
            continue
        values[key] = value
    if "high_rainfall_probability_pct" in values and "rainfall_probability_pct" in values:
        if values["high_rainfall_probability_pct"] < values["rainfall_probability_pct"]:
            errors.append("high_rainfall_probability_pct must be >= rainfall_probability_pct.")
            values.pop("high_rainfall_probability_pct")
    if "severe_heat_temperature_c" in values and "heat_temperature_c" in values:
        if values["severe_heat_temperature_c"] < values["heat_temperature_c"]:
            errors.append("severe_heat_temperature_c must be >= heat_temperature_c.")
            values.pop("severe_heat_temperature_c")
    return WeatherIntelligenceConfig(
        pack=pack,
        source=source,
        error="; ".join(errors) if errors else None,
        **values,
    )


def validate_weather_units(units: Any) -> None:
    """Reject non-normalized units. Missing units is accepted for S-19 payloads."""
    if units is None:
        return
    if not isinstance(units, Mapping):
        raise WeatherIntelligenceError("INVALID_UNITS", "Weather units metadata must be a mapping.")
    checks: dict[str, set[str]] = {
        "temperature_c": {"°c", "c", "celsius"},
        "temperature_2m": {"°c", "c", "celsius"},
        "precipitation_probability_pct": {"%"},
        "precipitation_probability": {"%"},
        "precipitation_mm": {"mm"},
        "precipitation": {"mm"},
    }
    for key, allowed in checks.items():
        if key not in units:
            continue
        raw = units[key]
        if not isinstance(raw, str):
            raise WeatherIntelligenceError("INVALID_UNITS", f"Unit for {key} is not a string.")
        unit = raw.strip().lower()
        if unit not in allowed:
            raise WeatherIntelligenceError("INVALID_UNITS", f"Unexpected unit {raw!r} for {key}.")


@dataclass(frozen=True)
class _Hour:
    timestamp: int
    temperature_c: float | None
    probability_pct: float | None
    precipitation_mm: float | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "temperature_c": self.temperature_c,
            "precipitation_probability_pct": self.probability_pct,
            "precipitation_mm": self.precipitation_mm,
        }


def _finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except TypeError, ValueError:
        return None
    return number if math.isfinite(number) else None


def _round(value: float | None, digits: int = 2) -> float | None:
    if value is None:
        return None
    return round(float(value), digits)


def _iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return (
        datetime.fromtimestamp(float(epoch), UTC).replace(tzinfo=None).isoformat(timespec="minutes")
    )


def _normalize_hourly(hourly: Any) -> list[_Hour]:
    if not isinstance(hourly, (list, tuple)):
        raise WeatherIntelligenceError("NO_HOURLY_FORECAST", "Hourly forecast is not a list.")
    periods: list[_Hour] = []
    seen: set[int] = set()
    for item in hourly:
        raw = item.as_dict() if isinstance(item, HourlyWeather) else item
        if not isinstance(raw, Mapping):
            raise WeatherIntelligenceError(
                "INVALID_HOURLY_PERIOD", "Hourly period is not an object."
            )
        ts = _finite(raw.get("timestamp"))
        if ts is None or ts < 0 or not float(ts).is_integer():
            raise WeatherIntelligenceError("INVALID_TIMESTAMP", "Hourly timestamp is invalid.")
        timestamp = int(ts)
        if timestamp in seen:
            raise WeatherIntelligenceError("INVALID_TIMESTAMP", "Duplicate hourly timestamp.")
        seen.add(timestamp)

        temp_raw = raw.get("temperature_c")
        probability_raw = raw.get("precipitation_probability_pct")
        precipitation_raw = raw.get("precipitation_mm")

        temp: float | None = None
        if temp_raw is not None:
            temp = _finite(temp_raw)
            if temp is None or not -90.0 <= temp <= 60.0:
                raise WeatherIntelligenceError(
                    "INVALID_TEMPERATURE", "Temperature value is invalid."
                )

        probability: float | None = None
        if probability_raw is not None:
            probability = _finite(probability_raw)
            if probability is None or not 0.0 <= probability <= 100.0:
                raise WeatherIntelligenceError(
                    "INVALID_PRECIPITATION_PROBABILITY",
                    "Precipitation probability is invalid.",
                )

        precipitation: float | None = None
        if precipitation_raw is not None:
            precipitation = _finite(precipitation_raw)
            if precipitation is None or not 0.0 <= precipitation <= 1000.0:
                raise WeatherIntelligenceError(
                    "INVALID_PRECIPITATION_AMOUNT",
                    "Precipitation amount is invalid.",
                )

        periods.append(
            _Hour(
                timestamp=timestamp,
                temperature_c=temp,
                probability_pct=probability,
                precipitation_mm=precipitation,
            )
        )
    periods.sort(key=lambda item: item.timestamp)
    return periods


def _location(payload: Mapping[str, Any]) -> dict[str, Any]:
    loc = payload.get("location") if isinstance(payload.get("location"), Mapping) else {}
    coords = payload.get("coordinates") if isinstance(payload.get("coordinates"), Mapping) else {}
    lat = _finite(coords.get("latitude", payload.get("latitude")))
    lon = _finite(coords.get("longitude", payload.get("longitude")))
    return {
        "name": str(loc.get("name") or payload.get("location_name") or "Unknown location"),
        "timezone": loc.get("timezone") or payload.get("timezone"),
        "latitude": lat,
        "longitude": lon,
    }


def _freshness(payload: Mapping[str, Any], now: float) -> dict[str, Any]:
    status = str(payload.get("status") or payload.get("provider_status") or "UNAVAILABLE").upper()
    created = _finite(payload.get("forecast_created_at"))
    if created is None:
        created = _finite(payload.get("last_successful_fetch"))
    age = _finite(payload.get("forecast_age_s"))
    if age is None and created is not None:
        age = max(0.0, now - created)
    simulated = bool(payload.get("simulated"))
    data_state = (
        "simulated"
        if simulated
        else {
            "LIVE": "live",
            "CACHED": "cached",
            "STALE": "stale",
            "UNAVAILABLE": "unavailable",
            "ERROR": "error",
        }.get(status, status.lower())
    )
    return {
        "provider_status": status,
        "status": status,
        "data_state": data_state,
        "freshness": status,
        "forecast_created_at": int(created) if created is not None else None,
        "forecast_created_at_iso": _iso(created),
        "age_s": _round(age, 1),
        "cache_age_s": _round(_finite(payload.get("cache_age_s")), 1),
        "stale_after_s": _finite(payload.get("stale_after_s")),
        "stale": status == "STALE" or bool(payload.get("stale")),
        "reason": payload.get("error_reason") or payload.get("reason"),
    }


def _provider_issue(
    *,
    issue_type: str,
    summary: str,
    provider: str,
    status: str,
    reason: str,
) -> dict[str, Any]:
    return {
        "type": issue_type,
        "category": "provider_issue",
        "severity": "info",
        "summary": summary,
        "provider": provider,
        "provider_status": status,
        "reason": reason,
        "is_weather_risk": False,
    }


def _base_result(
    *,
    now: float,
    config: WeatherIntelligenceConfig,
    payload: Mapping[str, Any],
    location: dict[str, Any],
    freshness: dict[str, Any],
    simulated: bool,
    provider: str,
    source: str,
) -> dict[str, Any]:
    return {
        "schema_version": "s22a-1.0.0",
        "available": False,
        "status": "unavailable",
        "reason": None,
        "evaluated_at": int(now),
        "evaluated_at_iso": _iso(now),
        "location": location,
        "provider": provider,
        "source": source,
        "simulated": simulated,
        "provenance": "SIMULATED" if simulated else freshness.get("data_state", "unknown").upper(),
        "freshness": freshness,
        "provider_issue": None,
        "thresholds": config.as_dict(),
        "weather_snapshot": {
            "available": False,
            "status": freshness.get("status"),
            "data_state": freshness.get("data_state"),
            "provider": provider,
            "source": source,
            "simulated": simulated,
            "location": location,
            "freshness": freshness,
            "current": None,
            "hourly_periods": 0,
            "units": {
                "temperature_c": TEMPERATURE_UNIT,
                "precipitation_probability_pct": PROBABILITY_UNIT,
                "precipitation_mm": PRECIPITATION_UNIT,
            },
        },
        "rainfall": {
            "available": False,
            "outlook": "unavailable",
            "reason": None,
            "window_hours": 6,
            "max_probability_6h_pct": None,
            "expected_precipitation_6h_mm": None,
            "expected_precipitation_12h_mm": None,
            "expected_precipitation_24h_mm": None,
            "max_probability_24h_pct": None,
            "probability_reason": None,
            "amount_reason": None,
            "highest_probability_hours": [],
            "rainfall_window": {"available": False, "reason": "NO_FORECAST_RAINFALL_WINDOW"},
            "windows": [],
            "units": {
                "max_probability_6h_pct": PROBABILITY_UNIT,
                "expected_precipitation_6h_mm": PRECIPITATION_UNIT,
                "expected_precipitation_12h_mm": PRECIPITATION_UNIT,
                "expected_precipitation_24h_mm": PRECIPITATION_UNIT,
            },
            "note": (
                "Precipitation probability and precipitation amount are separate. "
                "A probability is not an amount and a forecast is not confirmed rainfall."
            ),
        },
        "temperature": {
            "available": False,
            "reason": None,
            "current_c": None,
            "current_timestamp": None,
            "expected_6h_c": None,
            "expected_6h_min_c": None,
            "expected_6h_max_c": None,
            "expected_12h_c": None,
            "expected_12h_min_c": None,
            "expected_12h_max_c": None,
            "daily_min_c": None,
            "daily_max_c": None,
            "trend_6h_c": None,
            "trend_direction": "unavailable",
            "heat_conditions": False,
            "heat_reason": None,
            "heat_window_max_c": None,
            "heat_threshold_c": config.heat_temperature_c,
            "units": {"temperature_c": TEMPERATURE_UNIT},
        },
        "trends": [],
        "insights": [],
        "evidence_quality": "unavailable",
        "limitations": [
            "Weather intelligence is deterministic and rule-based. No LLM is used.",
            "No statistical confidence percentage is calculated.",
            "No crop-specific threshold is applied; S-26 owns crop knowledge.",
            "Forecast rainfall is not confirmed rainfall and does not replenish the reservoir.",
        ],
    }


def _unavailable_result(
    *,
    now: float,
    config: WeatherIntelligenceConfig,
    payload: Mapping[str, Any],
    location: dict[str, Any],
    freshness: dict[str, Any],
    simulated: bool,
    provider: str,
    source: str,
    status: str,
    reason: str,
    issue_type: str,
    summary: str,
) -> dict[str, Any]:
    result = _base_result(
        now=now,
        config=config,
        payload=payload,
        location=location,
        freshness=freshness,
        simulated=simulated,
        provider=provider,
        source=source,
    )
    result["status"] = status
    result["reason"] = reason
    result["provider_issue"] = _provider_issue(
        issue_type=issue_type,
        summary=summary,
        provider=provider,
        status=str(freshness.get("status") or status.upper()),
        reason=reason,
    )
    result["rainfall"]["reason"] = reason
    result["temperature"]["reason"] = reason
    result["freshness"] = {**freshness, "reason": freshness.get("reason") or reason}
    result["weather_snapshot"]["freshness"] = result["freshness"]
    result["weather_snapshot"]["reason"] = reason
    return result


def _window_metric(periods: list[_Hour], size: int) -> dict[str, Any]:
    selected = periods[:size]
    out: dict[str, Any] = {
        "periods": selected,
        "max_probability_pct": None,
        "probability_reason": None,
        "expected_precipitation_mm": None,
        "amount_reason": None,
        "max_probability_24h_pct": None,
    }
    if len(selected) < size:
        out["probability_reason"] = "INSUFFICIENT_HOURLY_PERIODS"
        out["amount_reason"] = "INSUFFICIENT_HOURLY_PERIODS"
        return out
    probabilities = [item.probability_pct for item in selected]
    if any(value is None for value in probabilities):
        out["probability_reason"] = "MISSING_PRECIPITATION_PROBABILITY"
    else:
        out["max_probability_pct"] = round(max(float(v) for v in probabilities), 2)  # type: ignore[arg-type]
    amounts = [item.precipitation_mm for item in selected]
    if any(value is None for value in amounts):
        out["amount_reason"] = "MISSING_PRECIPITATION_AMOUNT"
    else:
        out["expected_precipitation_mm"] = round(sum(float(v) for v in amounts), 3)  # type: ignore[arg-type]
    return out


def _rainfall_analysis(
    hours: list[_Hour],
    *,
    now: float,
    config: WeatherIntelligenceConfig,
    location: dict[str, Any],
    freshness: dict[str, Any],
    provider: str,
    source: str,
    simulated: bool,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    hour_start = int(math.floor(float(now) / 3600.0) * 3600)
    upcoming = sorted((h for h in hours if h.timestamp >= hour_start), key=lambda h: h.timestamp)
    m6 = _window_metric(upcoming, 6)
    m12 = _window_metric(upcoming, 12)
    m24 = _window_metric(upcoming, 24)

    max6 = m6["max_probability_pct"]
    expected6 = m6["expected_precipitation_mm"]
    max24 = m24["max_probability_pct"]
    expected24 = m24["expected_precipitation_mm"]

    probability_hours = [
        {"timestamp": h.timestamp, "probability_pct": round(float(h.probability_pct), 2)}
        for h in upcoming[:24]
        if h.probability_pct is not None
    ]
    probability_hours.sort(key=lambda item: (-item["probability_pct"], item["timestamp"]))
    highest = probability_hours[:3]

    windows: list[dict[str, Any]] = []
    current: list[_Hour] = []

    def flush() -> None:
        nonlocal current
        if not current:
            return
        probs = [h.probability_pct for h in current if h.probability_pct is not None]
        amounts = [h.precipitation_mm for h in current if h.precipitation_mm is not None]
        amounts_complete = len(amounts) == len(current)
        windows.append(
            {
                "available": True,
                "start": int(current[0].timestamp),
                "start_iso": _iso(current[0].timestamp),
                "end": int(current[-1].timestamp + 3600),
                "end_iso": _iso(current[-1].timestamp + 3600),
                "duration_hours": len(current),
                "max_probability_pct": round(max(probs), 2) if probs else None,
                "expected_precipitation_mm": round(sum(amounts), 3) if amounts_complete else None,
                "supporting_timestamps": [int(h.timestamp) for h in current],
            }
        )
        current = []

    for hour in upcoming[:24]:
        significant = (
            hour.probability_pct is not None
            and hour.probability_pct >= config.rainfall_probability_pct
        ) or (hour.precipitation_mm is not None and hour.precipitation_mm >= 0.1)
        if significant:
            if current and hour.timestamp != current[-1].timestamp + 3600:
                flush()
            current.append(hour)
        else:
            flush()
    flush()

    first_window = (
        windows[0] if windows else {"available": False, "reason": "NO_FORECAST_RAINFALL_WINDOW"}
    )
    reasons = [m6["probability_reason"], m6["amount_reason"]]
    reasons = [r for r in reasons if r]
    rainfall_available = any(
        value is not None
        for value in (
            max6,
            expected6,
            m12["max_probability_pct"],
            m12["expected_precipitation_mm"],
            max24,
            expected24,
        )
    )
    reason = reasons[0] if not rainfall_available and reasons else None

    if not rainfall_available or (max6 is None and expected6 is None):
        outlook = "unavailable"
    elif max6 is not None and max6 >= config.rainfall_probability_pct:
        outlook = "forecast"
    elif expected6 is not None and expected6 >= config.meaningful_precipitation_mm_6h:
        outlook = "forecast"
    else:
        outlook = "unlikely"

    low_outlook = bool(
        max24 is not None
        and expected24 is not None
        and max24 < config.low_rainfall_probability_pct
        and expected24 < config.low_rainfall_mm_24h
    )

    rainfall = {
        "available": rainfall_available,
        "outlook": outlook,
        "reason": reason,
        "evaluated_at": int(now),
        "window_hours": 6,
        "max_probability_6h_pct": max6,
        "expected_precipitation_6h_mm": expected6,
        "expected_precipitation_12h_mm": m12["expected_precipitation_mm"],
        "expected_precipitation_24h_mm": m24["expected_precipitation_mm"],
        "max_probability_24h_pct": max24,
        "probability_reason": m6["probability_reason"],
        "amount_reason": m6["amount_reason"],
        "twelve_hour_probability_reason": m12["probability_reason"],
        "twelve_hour_amount_reason": m12["amount_reason"],
        "twenty_four_hour_probability_reason": m24["probability_reason"],
        "twenty_four_hour_amount_reason": m24["amount_reason"],
        "highest_probability_hours": highest,
        "rainfall_window": first_window,
        "windows": windows[:3],
        "low_rainfall_outlook": low_outlook,
        "low_rainfall_horizon_hours": 24,
        "significant_hour_probability_pct": config.rainfall_probability_pct,
        "meaningful_precipitation_mm_6h": config.meaningful_precipitation_mm_6h,
        "units": {
            "max_probability_6h_pct": PROBABILITY_UNIT,
            "expected_precipitation_6h_mm": PRECIPITATION_UNIT,
            "expected_precipitation_12h_mm": PRECIPITATION_UNIT,
            "expected_precipitation_24h_mm": PRECIPITATION_UNIT,
            "max_probability_24h_pct": PROBABILITY_UNIT,
        },
        "note": (
            "Precipitation probability and precipitation amount are separate. "
            "A probability is not an amount and a forecast is not confirmed rainfall."
        ),
    }
    metrics = {
        "max6": max6,
        "expected6": expected6,
        "max12": m12["max_probability_pct"],
        "expected12": m12["expected_precipitation_mm"],
        "max24": max24,
        "expected24": expected24,
        "first_window": first_window,
        "low_rainfall_outlook": low_outlook,
    }
    return rainfall, metrics, windows


def _temperature_analysis(
    hours: list[_Hour],
    *,
    now: float,
    payload: Mapping[str, Any],
    config: WeatherIntelligenceConfig,
) -> tuple[dict[str, Any], dict[str, Any]]:
    hour_start = int(math.floor(float(now) / 3600.0) * 3600)
    upcoming = sorted((h for h in hours if h.timestamp >= hour_start), key=lambda h: h.timestamp)

    current_value: float | None = None
    current_ts: int | None = None
    current_raw = payload.get("current") if isinstance(payload.get("current"), Mapping) else None
    if current_raw is not None:
        candidate = _finite(current_raw.get("temperature_c"))
        ts_candidate = _finite(current_raw.get("timestamp"))
        if candidate is not None and -90.0 <= candidate <= 60.0:
            current_value = round(candidate, 2)
            current_ts = int(ts_candidate) if ts_candidate is not None else None
    if current_value is None:
        with_temp = [h for h in upcoming if h.temperature_c is not None]
        if not with_temp:
            with_temp = [h for h in hours if h.temperature_c is not None]
        if with_temp:
            nearest = min(with_temp, key=lambda h: abs(h.timestamp - now))
            current_value = round(float(nearest.temperature_c), 2)  # type: ignore[arg-type]
            current_ts = int(nearest.timestamp)

    def block_stats(size: int) -> dict[str, Any]:
        selected = upcoming[:size]
        temps = [float(h.temperature_c) for h in selected if h.temperature_c is not None]
        timestamps = [int(h.timestamp) for h in selected if h.temperature_c is not None]
        if len(selected) < size:
            return {
                "available": False,
                "reason": "INSUFFICIENT_HOURLY_PERIODS",
                "mean": None,
                "min": None,
                "max": None,
                "timestamps": timestamps,
                "selected": selected,
            }
        if not temps:
            return {
                "available": False,
                "reason": "MISSING_TEMPERATURE",
                "mean": None,
                "min": None,
                "max": None,
                "timestamps": timestamps,
                "selected": selected,
            }
        return {
            "available": True,
            "reason": None,
            "mean": round(sum(temps) / len(temps), 2),
            "min": round(min(temps), 2),
            "max": round(max(temps), 2),
            "timestamps": timestamps,
            "selected": selected,
        }

    b6 = block_stats(6)
    b12 = block_stats(config.heat_window_hours)
    b24 = block_stats(24)

    # Six-hour temperature trend: compare the first 6 h block with the next 6 h block.
    first_block = upcoming[:6]
    second_block = upcoming[6:12]
    first_temps = [float(h.temperature_c) for h in first_block if h.temperature_c is not None]
    second_temps = [float(h.temperature_c) for h in second_block if h.temperature_c is not None]
    trend_available = (
        len(first_block) == 6
        and len(second_block) == 6
        and bool(first_temps)
        and bool(second_temps)
    )
    trend_value: float | None = None
    if trend_available:
        trend_value = round(
            (sum(second_temps) / len(second_temps)) - (sum(first_temps) / len(first_temps)), 2
        )
        if trend_value >= config.temperature_rise_c:
            direction = "rising"
        elif trend_value <= -config.temperature_drop_c:
            direction = "dropping"
        else:
            direction = "stable"
    else:
        direction = "unavailable"

    heat_selected = upcoming[: config.heat_window_hours]
    heat_temps = [float(h.temperature_c) for h in heat_selected if h.temperature_c is not None]
    heat_max = round(max(heat_temps), 2) if heat_temps else None
    hours_above = [
        int(h.timestamp)
        for h in heat_selected
        if h.temperature_c is not None and float(h.temperature_c) >= config.heat_temperature_c
    ]
    heat_conditions = bool(
        heat_max is not None
        and (
            heat_max >= config.heat_temperature_c
            or (current_value is not None and current_value >= config.heat_temperature_c)
        )
    )

    temperature = {
        "available": bool(current_value is not None or b6["available"] or trend_available),
        "reason": None if (current_value is not None or b6["available"]) else "MISSING_TEMPERATURE",
        "current_c": current_value,
        "current_timestamp": current_ts,
        "current_source": "nearest_forecast_hour" if current_value is not None else None,
        "expected_6h_c": b6["mean"],
        "expected_6h_min_c": b6["min"],
        "expected_6h_max_c": b6["max"],
        "expected_12h_c": b12["mean"] if b12["available"] else None,
        "expected_12h_min_c": b12["min"] if b12["available"] else None,
        "expected_12h_max_c": b12["max"] if b12["available"] else None,
        "daily_min_c": b24["min"] if b24["available"] else None,
        "daily_max_c": b24["max"] if b24["available"] else None,
        "trend_6h_c": trend_value,
        "trend_direction": direction,
        "trend_method": "mean_next_6h_block_minus_mean_current_6h_block",
        "heat_conditions": heat_conditions,
        "heat_reason": None if heat_conditions else "HEAT_THRESHOLD_NOT_REACHED",
        "heat_window_max_c": heat_max,
        "heat_threshold_c": config.heat_temperature_c,
        "severe_heat_threshold_c": config.severe_heat_temperature_c,
        "heat_window_hours": config.heat_window_hours,
        "hours_at_or_above_heat_threshold": hours_above[:24],
        "supporting_timestamps": sorted(
            set(
                ([current_ts] if current_ts is not None else [])
                + (b12["timestamps"] if b12["available"] else b6["timestamps"])
            )
        ),
        "expected_12h_available": b12["available"],
        "expected_12h_reason": b12["reason"],
        "daily_available": b24["available"],
        "daily_reason": b24["reason"],
        "units": {"temperature_c": TEMPERATURE_UNIT},
        "note": "Heat conditions use configurable thresholds, not crop-specific limits.",
    }
    metrics = {
        "current": current_value,
        "b6": b6,
        "b12": b12,
        "b24": b24,
        "trend": trend_value,
        "direction": direction,
        "heat": heat_conditions,
        "heat_max": heat_max,
        "hours_above": hours_above,
        "first_block_temps": first_temps,
        "second_block_temps": second_temps,
    }
    return temperature, metrics


def _insight(
    *,
    insight_type: str,
    severity: str,
    now: float,
    valid_until: int,
    location: dict[str, Any],
    supporting_timestamps: list[int],
    evidence: dict[str, Any],
    units: dict[str, str],
    provider: str,
    source: str,
    simulated: bool,
    freshness: dict[str, Any],
    summary: str,
    reason_codes: list[str],
    evidence_quality: str = "valid",
) -> dict[str, Any]:
    cleaned_evidence = {
        key: (_round(value, 3) if isinstance(value, float) else value)
        for key, value in evidence.items()
    }
    canonical = json.dumps(
        {
            "type": insight_type,
            "location": location,
            "provider": provider,
            "simulated": simulated,
            "supporting_timestamps": supporting_timestamps,
            "evidence": cleaned_evidence,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    insight_id = "wi-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:20]
    return {
        "id": insight_id,
        "type": insight_type,
        "severity": severity,
        "created_at": int(now),
        "valid_from": int(now),
        "valid_until": int(valid_until),
        "expires_at": int(valid_until),
        "location": dict(location),
        "supporting_timestamps": sorted(int(ts) for ts in supporting_timestamps),
        "evidence": cleaned_evidence,
        "units": dict(units),
        "source": source,
        "provider": provider,
        "provenance": "SIMULATED" if simulated else freshness.get("data_state", "unknown").upper(),
        "simulated": simulated,
        "freshness": {
            "status": freshness.get("status"),
            "data_state": freshness.get("data_state"),
            "forecast_created_at": freshness.get("forecast_created_at"),
            "age_s": freshness.get("age_s"),
            "stale": freshness.get("stale"),
        },
        "confidence": {
            "status": "evidence_based" if evidence_quality == "valid" else "partial_evidence_based",
            "method": "deterministic_forecast_threshold_rule",
            "percentage": None,
            "note": "No statistical confidence percentage is calculated.",
        },
        "evidence_quality": evidence_quality,
        "summary": summary,
        "reason_codes": list(dict.fromkeys(reason_codes)),
        "status": INSIGHT_STATUS_ACTIVE,
    }


def _build_insights(
    *,
    now: float,
    config: WeatherIntelligenceConfig,
    location: dict[str, Any],
    freshness: dict[str, Any],
    provider: str,
    source: str,
    simulated: bool,
    rainfall: dict[str, Any],
    rain_metrics: dict[str, Any],
    temperature: dict[str, Any],
    temp_metrics: dict[str, Any],
    upcoming: list[_Hour],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    insights: list[dict[str, Any]] = []
    trends: list[dict[str, Any]] = []
    evidence_quality = "valid"
    unit_map = {
        "max_probability_pct": PROBABILITY_UNIT,
        "expected_precipitation_mm": PRECIPITATION_UNIT,
        "expected_precipitation_12h_mm": PRECIPITATION_UNIT,
        "expected_precipitation_24h_mm": PRECIPITATION_UNIT,
        "max_probability_24h_pct": PROBABILITY_UNIT,
        "probability_change_pct": PROBABILITY_UNIT,
        "temperature_c": TEMPERATURE_UNIT,
        "temperature_change_c": TEMPERATURE_UNIT,
        "threshold_temperature_c": TEMPERATURE_UNIT,
        "trend_6h_c": TEMPERATURE_UNIT,
    }
    validity = int(now + config.insight_validity_hours * 3600)

    def add(
        insight_type: str,
        severity: str,
        valid_until: int,
        timestamps: list[int],
        evidence: dict[str, Any],
        summary: str,
        codes: list[str],
    ) -> None:
        units = {key: unit_map[key] for key in evidence if key in unit_map}
        insights.append(
            _insight(
                insight_type=insight_type,
                severity=severity,
                now=now,
                valid_until=valid_until,
                location=location,
                supporting_timestamps=timestamps,
                evidence=evidence,
                units=units,
                provider=provider,
                source=source,
                simulated=simulated,
                freshness=freshness,
                summary=summary,
                reason_codes=codes,
                evidence_quality=evidence_quality,
            )
        )

    # --- Rainfall opportunity / low rainfall outlook -------------------
    first_window = rain_metrics["first_window"]
    if rainfall["outlook"] == "forecast":
        max6 = rain_metrics["max6"]
        expected6 = rain_metrics["expected6"]
        expected12 = rain_metrics["expected12"]
        expected24 = rain_metrics["expected24"]
        timestamps: list[int] = []
        if first_window.get("available"):
            timestamps.extend(first_window.get("supporting_timestamps") or [])
        timestamps.extend(item["timestamp"] for item in rainfall["highest_probability_hours"])
        if not timestamps:
            timestamps = [h.timestamp for h in upcoming[:6]]
        window_end = int(first_window["end"]) if first_window.get("available") else validity
        valid_until = max(
            int(now + 3600), min(window_end, int(now + config.insight_validity_hours * 3600 * 2))
        )
        severity = (
            "high"
            if (
                (max6 is not None and max6 >= config.high_rainfall_probability_pct)
                or (expected6 is not None and expected6 >= config.high_precipitation_mm_6h)
            )
            else "medium"
        )
        probability_text = (
            f"maximum hourly probability {max6:.0f}%"
            if max6 is not None
            else "probability unavailable"
        )
        amount_text = (
            f"expected {expected6:.1f} mm over 6 h"
            if expected6 is not None
            else "amount unavailable"
        )
        window_text = ""
        if first_window.get("available"):
            window_text = f" Window: {first_window['start_iso']} to {first_window['end_iso']} UTC."
        add(
            "rainfall_opportunity",
            severity,
            valid_until,
            timestamps,
            {
                "max_probability_pct": max6,
                "expected_precipitation_mm": expected6,
                "expected_precipitation_12h_mm": expected12,
                "expected_precipitation_24h_mm": expected24,
                "rainfall_window_start": first_window.get("start")
                if first_window.get("available")
                else None,
                "rainfall_window_end": first_window.get("end")
                if first_window.get("available")
                else None,
                "highest_probability_hour": (
                    rainfall["highest_probability_hours"][0]["timestamp"]
                    if rainfall["highest_probability_hours"]
                    else None
                ),
            },
            (
                "Rainfall is forecast within the next six hours "
                f"({probability_text}, {amount_text})."
                f"{window_text} A forecast is not confirmed rainfall; "
                "keep probability and amount separate."
            ),
            ["rain_expected_6h", "forecast_not_confirmed_rain"],
        )

    if rainfall["available"] and rain_metrics["low_rainfall_outlook"]:
        max24 = rain_metrics["max24"]
        expected24 = rain_metrics["expected24"]
        window_ts = [h.timestamp for h in upcoming[:24] if h.probability_pct is not None]
        add(
            "low_rainfall_outlook",
            "low",
            validity,
            window_ts[:24],
            {
                "horizon_hours": 24,
                "max_probability_24h_pct": max24,
                "expected_precipitation_mm_24h": expected24,
                "low_rainfall_probability_threshold_pct": config.low_rainfall_probability_pct,
                "low_rainfall_amount_threshold_mm": config.low_rainfall_mm_24h,
            },
            (
                f"Little or no precipitation is forecast over the next 24 hours "
                f"(maximum hourly probability {max24:.0f}%, expected {expected24:.2f} mm). "
                "This is a short-term outlook, not a drought declaration."
            ),
            ["low_rainfall_24h", "not_a_drought_declaration"],
        )

    # --- Temperature and heat ------------------------------------------
    if temperature["available"]:
        timestamps = list(temperature.get("supporting_timestamps") or [])
        if temp_metrics["heat"]:
            heat_max = temp_metrics["heat_max"]
            severity = (
                "high"
                if (heat_max is not None and heat_max >= config.severe_heat_temperature_c)
                else "medium"
            )
            add(
                "heat_conditions",
                severity,
                validity,
                temp_metrics["hours_above"][:24] or timestamps,
                {
                    "max_temperature_c": heat_max,
                    "threshold_temperature_c": config.heat_temperature_c,
                    "current_temperature_c": temp_metrics["current"],
                    "hours_at_or_above_threshold": len(temp_metrics["hours_above"]),
                    "heat_window_hours": config.heat_window_hours,
                },
                (
                    f"Forecast temperatures reach {heat_max:.1f} °C over the next "
                    f"{config.heat_window_hours} hours "
                    f"(threshold {config.heat_temperature_c:.1f} °C). "
                    "This is heat-related water-demand context, not a crop-specific "
                    "limit or evapotranspiration estimate."
                ),
                ["heat_threshold_exceeded", "not_crop_specific"],
            )
        if temp_metrics["direction"] == "rising":
            change = temp_metrics["trend"]
            add(
                "temperature_rise",
                "medium",
                validity,
                timestamps,
                {
                    "temperature_change_c": change,
                    "threshold_temperature_change_c": config.temperature_rise_c,
                    "first_block_mean_c": round(
                        sum(temp_metrics["first_block_temps"])
                        / len(temp_metrics["first_block_temps"]),
                        2,
                    ),
                    "second_block_mean_c": round(
                        sum(temp_metrics["second_block_temps"])
                        / len(temp_metrics["second_block_temps"]),
                        2,
                    ),
                    "window_hours": 6,
                },
                (
                    f"Forecast temperature rises significantly by {change:.1f} °C between the next "
                    "6-hour and following 6-hour blocks."
                ),
                ["temperature_rising_significantly"],
            )
        elif temp_metrics["direction"] == "dropping":
            change = temp_metrics["trend"]
            add(
                "temperature_drop",
                "medium",
                validity,
                timestamps,
                {
                    "temperature_change_c": change,
                    "threshold_temperature_change_c": -config.temperature_drop_c,
                    "first_block_mean_c": round(
                        sum(temp_metrics["first_block_temps"])
                        / len(temp_metrics["first_block_temps"]),
                        2,
                    ),
                    "second_block_mean_c": round(
                        sum(temp_metrics["second_block_temps"])
                        / len(temp_metrics["second_block_temps"]),
                        2,
                    ),
                    "window_hours": 6,
                },
                (
                    "Forecast temperature drops significantly by "
                    f"{abs(change):.1f} °C between the next "
                    "6-hour and following 6-hour blocks."
                ),
                ["temperature_dropping_significantly"],
            )

    # --- Rain probability trend and approaching window -----------------
    first_probs = [h.probability_pct for h in upcoming[:6]]
    second_probs = [h.probability_pct for h in upcoming[6:12]]
    if (
        len(first_probs) == 6
        and len(second_probs) == 6
        and all(value is not None for value in first_probs + second_probs)
    ):
        first_max = round(max(float(v) for v in first_probs), 2)  # type: ignore[arg-type]
        second_max = round(max(float(v) for v in second_probs), 2)  # type: ignore[arg-type]
        delta = round(second_max - first_max, 2)
        if delta >= config.rain_probability_change_pct:
            trends.append(
                {
                    "type": "rain_probability_increasing",
                    "significance": "significant",
                    "window_hours": 12,
                    "change_pct": delta,
                    "first_window_max_probability_pct": first_max,
                    "second_window_max_probability_pct": second_max,
                    "timestamps": [h.timestamp for h in upcoming[:12]],
                }
            )
            add(
                "rain_probability_increasing",
                "medium" if delta >= config.rain_probability_change_pct * 2 else "low",
                validity,
                [h.timestamp for h in upcoming[:12]],
                {
                    "probability_change_pct": delta,
                    "first_window_max_probability_pct": first_max,
                    "second_window_max_probability_pct": second_max,
                    "threshold_probability_change_pct": config.rain_probability_change_pct,
                },
                (
                    f"Maximum hourly rain probability increases by {delta:.0f} percentage points "
                    "from the next 6 hours to the following 6 hours."
                ),
                ["rain_probability_increasing"],
            )
        elif delta <= -config.rain_probability_change_pct:
            trends.append(
                {
                    "type": "rain_probability_decreasing",
                    "significance": "significant",
                    "window_hours": 12,
                    "change_pct": delta,
                    "first_window_max_probability_pct": first_max,
                    "second_window_max_probability_pct": second_max,
                    "timestamps": [h.timestamp for h in upcoming[:12]],
                }
            )
            add(
                "rain_probability_decreasing",
                "medium" if abs(delta) >= config.rain_probability_change_pct * 2 else "low",
                validity,
                [h.timestamp for h in upcoming[:12]],
                {
                    "probability_change_pct": delta,
                    "first_window_max_probability_pct": first_max,
                    "second_window_max_probability_pct": second_max,
                    "threshold_probability_change_pct": config.rain_probability_change_pct,
                },
                (
                    "Maximum hourly rain probability decreases by "
                    f"{abs(delta):.0f} percentage points "
                    "from the next 6 hours to the following 6 hours."
                ),
                ["rain_probability_decreasing"],
            )

    if first_window.get("available"):
        start = int(first_window["start"])
        lead_s = start - int(now)
        hour_start = int(math.floor(float(now) / 3600.0) * 3600)
        current_significant = bool(upcoming) and (
            (
                upcoming[0].probability_pct is not None
                and upcoming[0].probability_pct >= config.rainfall_probability_pct
            )
            or (upcoming[0].precipitation_mm is not None and upcoming[0].precipitation_mm >= 0.1)
        )
        if start > hour_start and 0 < lead_s <= 12 * 3600 and not current_significant:
            trends.append(
                {
                    "type": "rainfall_window_approaching",
                    "significance": "significant",
                    "window_hours": 12,
                    "window_start": start,
                    "window_end": int(first_window["end"]),
                    "hours_until_start": round(lead_s / 3600.0, 2),
                }
            )
            if rainfall["outlook"] != "forecast":
                add(
                    "rainfall_window_approaching",
                    "medium",
                    max(int(now + 3600), min(int(first_window["end"]), int(now + 24 * 3600))),
                    first_window.get("supporting_timestamps") or [start],
                    {
                        "rainfall_window_start": start,
                        "rainfall_window_end": int(first_window["end"]),
                        "hours_until_start": round(lead_s / 3600.0, 2),
                        "max_probability_pct": first_window.get("max_probability_pct"),
                        "expected_precipitation_mm": first_window.get("expected_precipitation_mm"),
                    },
                    (
                        "A forecast rainfall window is approaching in about "
                        f"{lead_s / 3600.0:.1f} hours "
                        f"({first_window['start_iso']} to {first_window['end_iso']} UTC). "
                        "This is a forecast, not confirmed rainfall."
                    ),
                    ["rainfall_window_approaching", "forecast_not_confirmed_rain"],
                )

    if rainfall["available"] and rain_metrics["low_rainfall_outlook"]:
        trends.append(
            {
                "type": "precipitation_absent",
                "significance": "significant",
                "window_hours": 24,
                "max_probability_24h_pct": rain_metrics["max24"],
                "expected_precipitation_mm_24h": rain_metrics["expected24"],
            }
        )
    if freshness.get("stale") or freshness.get("status") in ("STALE", "ERROR", "UNAVAILABLE"):
        trends.append(
            {
                "type": "provider_data_stale",
                "significance": "provider_issue",
                "provider_status": freshness.get("status"),
                "reason": freshness.get("reason"),
            }
        )

    # Evidence quality: partial when a required aggregate was unavailable.
    if rainfall["available"] and (
        rain_metrics["max6"] is None or rain_metrics["expected6"] is None
    ):
        evidence_quality = "partial"
        for insight in insights:
            insight["evidence_quality"] = "partial"
            insight["confidence"]["status"] = "partial_evidence_based"

    insights.sort(
        key=lambda item: (SEVERITY_ORDER.get(item["severity"], 9), item["type"], item["id"])
    )
    return insights, trends


def dedupe_insights(insights: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove duplicate insight IDs, preserving first occurrence order."""
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for item in insights:
        if not isinstance(item, Mapping):
            continue
        insight_id = str(item.get("id") or "")
        insight_type = str(item.get("type") or "")
        if not insight_id or insight_type in FORBIDDEN_INSIGHT_TYPES or insight_id in seen:
            continue
        seen.add(insight_id)
        out.append(dict(item))
    return out


def active_insights(result: Mapping[str, Any] | None, now: float) -> list[dict[str, Any]]:
    """Filter an intelligence result to active, unexpired, deduplicated insights."""
    if not isinstance(result, Mapping):
        return []
    raw = result.get("insights") if isinstance(result.get("insights"), list) else []
    active: list[dict[str, Any]] = []
    for item in dedupe_insights(raw):
        if item.get("status") != INSIGHT_STATUS_ACTIVE:
            continue
        valid_until = _finite(item.get("valid_until"))
        if valid_until is None or float(now) >= valid_until:
            continue
        active.append(item)
    return active


def analyze_weather_payload(
    payload: Mapping[str, Any] | None,
    *,
    now: float | None = None,
    config: WeatherIntelligenceConfig | None = None,
    units: Any = None,
) -> dict[str, Any]:
    """Analyze one normalized S-19 or simulator weather payload deterministically."""
    cfg = config or WeatherIntelligenceConfig()
    if not isinstance(payload, Mapping):
        payload = {}
    now_s = float(now) if now is not None else _finite(payload.get("generated_at"))
    if now_s is None:
        now_s = float(datetime.now(UTC).timestamp())
    location = _location(payload)
    freshness = _freshness(payload, now_s)
    provider = str(payload.get("provider") or "unknown")
    source = str(payload.get("source") or provider)
    simulated = bool(payload.get("simulated")) or provider.lower() in ("simulator", "simulated")
    raw_status = str(freshness.get("status") or "UNAVAILABLE").upper()

    if raw_status == "STALE" or freshness.get("stale"):
        return _unavailable_result(
            now=now_s,
            config=cfg,
            payload=payload,
            location=location,
            freshness=freshness,
            simulated=simulated,
            provider=provider,
            source=source,
            status="stale",
            reason=str(
                payload.get("error_reason") or payload.get("reason") or "WEATHER_FORECAST_STALE"
            ),
            issue_type="forecast_stale",
            summary=(
                "Weather forecast data is stale. No valid weather insights are generated "
                "and weather adjustments are excluded."
            ),
        )
    if raw_status in ("UNAVAILABLE", "ERROR") or payload.get("enabled") is False:
        reason = str(
            payload.get("error_reason")
            or payload.get("error_category")
            or payload.get("reason")
            or (
                "WEATHER_PROVIDER_ERROR"
                if raw_status == "ERROR"
                else "WEATHER_FORECAST_UNAVAILABLE"
            )
        )
        return _unavailable_result(
            now=now_s,
            config=cfg,
            payload=payload,
            location=location,
            freshness=freshness,
            simulated=simulated,
            provider=provider,
            source=source,
            status="unavailable",
            reason=reason,
            issue_type="provider_failure" if raw_status == "ERROR" else "forecast_unavailable",
            summary=(
                "Weather provider failure: no valid forecast is available. "
                "No weather risk insights are generated from missing data."
                if raw_status == "ERROR"
                else (
                    "Weather forecast is unavailable. No weather risk insights "
                    "are generated from missing data."
                )
            ),
        )

    if payload.get("hourly_units") is not None:
        units = payload.get("hourly_units")
    try:
        validate_weather_units(units)
        hours = _normalize_hourly(payload.get("hourly"))
        if not hours:
            raise WeatherIntelligenceError("NO_HOURLY_FORECAST", "Hourly forecast is empty.")
    except WeatherIntelligenceError as exc:
        return _unavailable_result(
            now=now_s,
            config=cfg,
            payload=payload,
            location=location,
            freshness=freshness,
            simulated=simulated,
            provider=provider,
            source=source,
            status="invalid",
            reason=exc.code,
            issue_type="invalid_forecast",
            summary=(
                f"Forecast input is invalid ({exc.code}). No weather insights are generated "
                "from unsupported values or units."
            ),
        )

    hour_start = int(math.floor(now_s / 3600.0) * 3600)
    upcoming = sorted((h for h in hours if h.timestamp >= hour_start), key=lambda h: h.timestamp)
    rainfall, rain_metrics, _windows = _rainfall_analysis(
        hours,
        now=now_s,
        config=cfg,
        location=location,
        freshness=freshness,
        provider=provider,
        source=source,
        simulated=simulated,
    )
    temperature, temp_metrics = _temperature_analysis(hours, now=now_s, payload=payload, config=cfg)
    insights, trends = _build_insights(
        now=now_s,
        config=cfg,
        location=location,
        freshness=freshness,
        provider=provider,
        source=source,
        simulated=simulated,
        rainfall=rainfall,
        rain_metrics=rain_metrics,
        temperature=temperature,
        temp_metrics=temp_metrics,
        upcoming=upcoming,
    )

    result = _base_result(
        now=now_s,
        config=cfg,
        payload=payload,
        location=location,
        freshness=freshness,
        simulated=simulated,
        provider=provider,
        source=source,
    )
    current_hour = None
    if temperature.get("current_c") is not None:
        current_hour = {
            "timestamp": temperature.get("current_timestamp"),
            "temperature_c": temperature.get("current_c"),
            "precipitation_probability_pct": (upcoming[0].probability_pct if upcoming else None),
            "precipitation_mm": upcoming[0].precipitation_mm if upcoming else None,
        }
    result.update(
        {
            "available": bool(rainfall["available"] or temperature["available"]),
            "status": "available",
            "reason": None,
            "rainfall": rainfall,
            "temperature": temperature,
            "trends": trends,
            "insights": dedupe_insights(insights),
            "evidence_quality": (
                "valid"
                if insights and all(item["evidence_quality"] == "valid" for item in insights)
                else (
                    "partial"
                    if insights
                    else "valid"
                    if rainfall["available"] or temperature["available"]
                    else "unavailable"
                )
            ),
        }
    )
    result["weather_snapshot"] = {
        "available": bool(result["available"]),
        "status": freshness.get("status"),
        "data_state": freshness.get("data_state"),
        "provider": provider,
        "source": source,
        "simulated": simulated,
        "location": location,
        "freshness": freshness,
        "current": current_hour,
        "hourly_periods": len(hours),
        "units": {
            "temperature_c": TEMPERATURE_UNIT,
            "precipitation_probability_pct": PROBABILITY_UNIT,
            "precipitation_mm": PRECIPITATION_UNIT,
        },
    }
    return result


class WeatherIntelligenceEngine:
    """Thin service wrapper around the pure payload analysis."""

    def __init__(
        self,
        config: WeatherIntelligenceConfig | None = None,
        *,
        weather: Any | None = None,
    ) -> None:
        self.config = config or WeatherIntelligenceConfig()
        self.weather = weather

    def analyze(
        self,
        payload: Mapping[str, Any],
        *,
        now: float | None = None,
        units: Any = None,
    ) -> dict[str, Any]:
        return analyze_weather_payload(payload, now=now, config=self.config, units=units)

    def analyze_current(self, now: float | None = None) -> dict[str, Any]:
        if self.weather is None:
            return analyze_weather_payload(
                {
                    "status": "UNAVAILABLE",
                    "reason": "WEATHER_SERVICE_UNAVAILABLE",
                    "provider": "unknown",
                    "source": "unknown",
                    "hourly": [],
                    "enabled": False,
                },
                now=now,
                config=self.config,
            )
        payload = self.weather.payload(now)
        existing = payload.get("weather_intelligence") if isinstance(payload, Mapping) else None
        if isinstance(existing, Mapping):
            return dict(existing)
        return analyze_weather_payload(payload, now=now, config=self.config)
