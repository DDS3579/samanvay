"""Forecast configuration read from the active scenario pack.

Critical moisture, wilt moisture and the simulator/pack minimum moisture
``m_min`` come from the active pack. No value is invented when a field is
missing; the corresponding farm is reported as unavailable.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from backend.app.pack_config import _read_pack

LOG = logging.getLogger("samanvay.forecast.policy")


@dataclass(frozen=True)
class ConsumerForecastPolicy:
    consumer_id: str
    target: float | None = None
    critical: float | None = None
    wilt: float | None = None
    m_min: float | None = None
    enabled: bool = True
    errors: tuple[str, ...] = ()

    @property
    def valid(self) -> bool:
        return (
            not self.errors
            and self.critical is not None
            and self.m_min is not None
            and 0.0 <= self.m_min < 100.0
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "consumer_id": self.consumer_id,
            "target": self.target,
            "critical": self.critical,
            "wilt": self.wilt,
            "m_min": self.m_min,
            "enabled": self.enabled,
            "errors": list(self.errors),
        }


@dataclass(frozen=True)
class ForecastPolicy:
    pack: str
    consumers: dict[str, ConsumerForecastPolicy] = field(default_factory=dict)
    source: str | None = None
    error: str | None = None

    def consumer(self, consumer_id: str) -> ConsumerForecastPolicy | None:
        return self.consumers.get(consumer_id)


def _number(value: object, *, low: float = 0.0, high: float = 100.0) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or not low <= number <= high:
        return None
    return number


def load_forecast_policy_data(
    data: object, *, pack: str, source: str | None = None
) -> ForecastPolicy:
    source = source or f"packs/{pack}.yaml"
    if not isinstance(data, dict):
        return ForecastPolicy(pack=pack, source=source, error="Pack data is not a mapping.")
    raw_consumers = data.get("consumers")
    if not isinstance(raw_consumers, list):
        return ForecastPolicy(pack=pack, source=source, error="Pack has no consumers list.")
    consumers: dict[str, ConsumerForecastPolicy] = {}
    for entry in raw_consumers:
        if not isinstance(entry, dict):
            continue
        consumer_id = str(entry.get("id") or "").strip()
        if not consumer_id:
            continue
        errors: list[str] = []
        critical = _number(entry.get("critical"))
        wilt = _number(entry.get("wilt"))
        target = _number(entry.get("target"))
        m_min = _number(entry.get("m_min"))
        if critical is None:
            errors.append("critical is missing or outside 0-100")
        if m_min is None:
            errors.append("m_min is missing or outside 0-100")
        elif critical is not None and m_min >= critical:
            # m_min is an asymptote; if it is at or above the critical threshold
            # an exponential decay can never cross critical.
            errors.append("m_min must be below critical")
        consumers[consumer_id] = ConsumerForecastPolicy(
            consumer_id=consumer_id,
            target=target,
            critical=critical,
            wilt=wilt,
            m_min=m_min,
            enabled=bool(entry.get("enabled", True)),
            errors=tuple(errors),
        )
    if not consumers:
        return ForecastPolicy(pack=pack, source=source, error="Pack has no usable consumers.")
    return ForecastPolicy(pack=pack, consumers=consumers, source=source)


@lru_cache(maxsize=8)
def load_forecast_policy(pack: str) -> ForecastPolicy:
    active = (pack or "").strip()
    if not active:
        return ForecastPolicy(pack=active, error="No active pack is configured.")
    data, error = _read_pack(active)
    if data is None:
        return ForecastPolicy(pack=active, error=error)
    policy = load_forecast_policy_data(
        data, pack=active, source=f"packs/{active}.yaml"
    )
    if policy.error:
        LOG.warning("Forecast policy is unavailable: %s", policy.error)
    return policy


def clear_cache() -> None:
    load_forecast_policy.cache_clear()
