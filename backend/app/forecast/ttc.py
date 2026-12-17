"""Time-to-critical (TTC) projection in five-minute steps.

The projection starts from the latest valid calibrated moisture, advances in
5-minute increments with no future irrigation, and stops when moisture crosses
the farm's configured critical threshold. The maximum forecast horizon is 48
hours. A crossing after that horizon is reported as ``beyond_horizon``, not
as an invented number.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from backend.app.forecast.exponential import predict_exponential

TTC_STEP_S = 300.0
TTC_MAX_HORIZON_H = 48.0

TTC_AVAILABLE = "available"
TTC_ALREADY_CRITICAL = "already_critical"
TTC_BEYOND_HORIZON = "beyond_horizon"
TTC_UNAVAILABLE = "unavailable"

REASON_ALREADY_CRITICAL = "ALREADY_CRITICAL"
REASON_BEYOND_HORIZON = "TTC_BEYOND_HORIZON"
REASON_UNSUPPORTED_MODEL = "NO_SUPPORTED_RECURSIVE_MODEL"
REASON_BELOW_MINIMUM = "MOISTURE_AT_OR_BELOW_M_MIN"
REASON_INVALID_INPUT = "INVALID_TTC_INPUT"
REASON_STEP_FAILED = "TRAJECTORY_STEP_FAILED"


@dataclass(frozen=True)
class TtcResult:
    hours: float | None
    status: str
    reason: str | None = None
    model_source: str | None = None
    steps: int = 0
    step_s: float = TTC_STEP_S
    horizon_h: float = TTC_MAX_HORIZON_H
    fallback_used: bool = False
    dynamics: str | None = None

    @property
    def available(self) -> bool:
        return self.status == TTC_AVAILABLE and self.hours is not None

    def as_dict(self) -> dict[str, Any]:
        return {
            "ttc_hours": None if self.hours is None else round(self.hours, 4),
            "status": self.status,
            "reason": self.reason,
            "model_source": self.model_source,
            "steps": self.steps,
            "step_s": self.step_s,
            "horizon_h": self.horizon_h,
            "fallback_used": self.fallback_used,
            "dynamics": self.dynamics,
        }


StepFunction = Callable[[float, float], float | None]


def project_ttc(
    *,
    current_moisture: float,
    critical_threshold: float,
    m_min: float | None = None,
    k_per_hour: float | None = None,
    step_s: float = TTC_STEP_S,
    horizon_h: float = TTC_MAX_HORIZON_H,
    dynamics: str | None = "exponential_decay",
    step_fn: StepFunction | None = None,
    model_source: str | None = None,
    fallback_used: bool = False,
) -> TtcResult:
    """Project hours until moisture crosses ``critical_threshold``.

    ``step_fn(moisture, dt_hours)`` may supply a custom recursive dynamics for
    tests or future models. A step that returns ``None`` or a non-finite value
    marks the model unsupported. Unknown dynamics return ``unavailable``.
    """
    if not all(
        math.isfinite(item)
        for item in (current_moisture, critical_threshold, step_s, horizon_h)
    ):
        return TtcResult(
            hours=None,
            status=TTC_UNAVAILABLE,
            reason=REASON_INVALID_INPUT,
            model_source=model_source,
            step_s=step_s,
            horizon_h=horizon_h,
            fallback_used=fallback_used,
            dynamics=dynamics,
        )
    if step_s <= 0.0 or horizon_h <= 0.0:
        return TtcResult(
            hours=None,
            status=TTC_UNAVAILABLE,
            reason=REASON_INVALID_INPUT,
            model_source=model_source,
            step_s=step_s,
            horizon_h=horizon_h,
            fallback_used=fallback_used,
            dynamics=dynamics,
        )
    if current_moisture <= critical_threshold:
        return TtcResult(
            hours=0.0,
            status=TTC_ALREADY_CRITICAL,
            reason=REASON_ALREADY_CRITICAL,
            model_source=model_source,
            steps=0,
            step_s=step_s,
            horizon_h=horizon_h,
            fallback_used=fallback_used,
            dynamics=dynamics,
        )

    step_h = step_s / 3600.0
    if step_fn is None:
        if dynamics != "exponential_decay":
            return TtcResult(
                hours=None,
                status=TTC_UNAVAILABLE,
                reason=REASON_UNSUPPORTED_MODEL,
                model_source=model_source,
                step_s=step_s,
                horizon_h=horizon_h,
                fallback_used=fallback_used,
                dynamics=dynamics,
            )
        if (
            m_min is None
            or k_per_hour is None
            or not math.isfinite(m_min)
            or not math.isfinite(k_per_hour)
            or k_per_hour <= 0.0
            or not 0.0 <= m_min < 100.0
        ):
            return TtcResult(
                hours=None,
                status=TTC_UNAVAILABLE,
                reason=REASON_UNSUPPORTED_MODEL,
                model_source=model_source,
                step_s=step_s,
                horizon_h=horizon_h,
                fallback_used=fallback_used,
                dynamics=dynamics,
            )
        if current_moisture <= m_min:
            return TtcResult(
                hours=None,
                status=TTC_UNAVAILABLE,
                reason=REASON_BELOW_MINIMUM,
                model_source=model_source,
                step_s=step_s,
                horizon_h=horizon_h,
                fallback_used=fallback_used,
                dynamics=dynamics,
            )
        if m_min >= critical_threshold:
            # The decay asymptote never reaches the critical threshold.
            return TtcResult(
                hours=None,
                status=TTC_BEYOND_HORIZON,
                reason=REASON_BEYOND_HORIZON,
                model_source=model_source,
                step_s=step_s,
                horizon_h=horizon_h,
                fallback_used=fallback_used,
                dynamics=dynamics,
            )

        def step_fn(moisture: float, dt_hours: float) -> float | None:
            return predict_exponential(
                moisture,
                m_min=m_min,
                k_per_hour=k_per_hour,
                hours=dt_hours,
            )

    moisture = float(current_moisture)
    total_steps = int(math.floor(horizon_h / step_h + 1e-9))
    for index in range(1, total_steps + 1):
        next_value = step_fn(moisture, step_h)
        if next_value is None or not math.isfinite(next_value):
            return TtcResult(
                hours=None,
                status=TTC_UNAVAILABLE,
                reason=REASON_STEP_FAILED,
                model_source=model_source,
                steps=index - 1,
                step_s=step_s,
                horizon_h=horizon_h,
                fallback_used=fallback_used,
                dynamics=dynamics,
            )
        # Guard against a trajectory that stops declining before the threshold.
        if next_value > moisture + 1e-9:
            return TtcResult(
                hours=None,
                status=TTC_UNAVAILABLE,
                reason=REASON_UNSUPPORTED_MODEL,
                model_source=model_source,
                steps=index - 1,
                step_s=step_s,
                horizon_h=horizon_h,
                fallback_used=fallback_used,
                dynamics=dynamics,
            )
        moisture = next_value
        if moisture <= critical_threshold:
            return TtcResult(
                hours=index * step_h,
                status=TTC_AVAILABLE,
                reason=None,
                model_source=model_source,
                steps=index,
                step_s=step_s,
                horizon_h=horizon_h,
                fallback_used=fallback_used,
                dynamics=dynamics,
            )
    return TtcResult(
        hours=None,
        status=TTC_BEYOND_HORIZON,
        reason=REASON_BEYOND_HORIZON,
        model_source=model_source,
        steps=total_steps,
        step_s=step_s,
        horizon_h=horizon_h,
        fallback_used=fallback_used,
        dynamics=dynamics,
    )
