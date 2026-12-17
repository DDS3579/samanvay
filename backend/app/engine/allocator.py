"""Deterministic priority-greedy resource allocator (S-11).

The allocator is pure: it receives an explicit resource budget, explicit
consumer inputs and an explicit policy. It does not read the database, publish
MQTT messages, change pump state or mutate the world state.

It produces a proposed plan only. Every result carries
`execution_status = "NOT_EXECUTED"`.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

ALLOCATOR_VERSION = "1.0.0"

STATUS_PREVIEW = "PREVIEW"
STATUS_INSUFFICIENT_RESOURCE = "INSUFFICIENT_RESOURCE_DATA"
STATUS_INVALID_CONFIGURATION = "INVALID_CONFIGURATION"
EXECUTION_STATUS = "NOT_EXECUTED"

# Reason codes. The first six are the original vocabulary.
CRITICAL = "critical"
NEEDED = "needed"
RAIN_WAIT = "rain_wait"
NO_BUDGET = "no_budget"
STALE_DATA = "stale_data"
ABOVE_TARGET = "above_target"
# Documented extensions.
BELOW_MIN_DOSE = "below_minimum_dose"
CONCURRENCY_LIMIT = "concurrency_limit"
MISSING_CONVERSION = "missing_conversion_calibration"
ACTUATOR_UNAVAILABLE = "actuator_unavailable"
INSUFFICIENT_URGENCY = "insufficient_urgency_data"
INVALID_CONFIGURATION = "invalid_configuration"
RESERVED = "reserved"
INSUFFICIENT_RESOURCE = "insufficient_resource_data"
CONSUMER_DISABLED = "consumer_disabled"
DROUGHT_CRITICAL_ONLY_RESTRICTION = "drought_critical_only_restriction"

# Limiting constraints.
LIMIT_NEED = "consumer_need"
LIMIT_BUDGET = "available_budget"
LIMIT_ACTUATOR = "actuator_max_delivery"
LIMIT_MIN_DOSE = "minimum_dose"
LIMIT_CONCURRENCY = "concurrency_limit"
LIMIT_RESOURCE = "resource_volume_unavailable"
LIMIT_ELIGIBILITY = "eligibility"

RESOURCE_UNITS = frozenset({"l", "litre", "litres", "liter", "liters"})
LITRES_PER_PERCENT_UNIT = "percent_points"
MICRO = 1_000_000
#: Values are floored to one micro-litre, so the budget can never be exceeded.
BUDGET_TOLERANCE_L = 1e-6


class AllocationConfigError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# =====================================
# POLICY
# =====================================


@dataclass(frozen=True)
class ConsumerSpec:
    consumer_id: str
    target: float | None
    critical: float | None
    pct_per_litre: float | None
    flow_lps: float | None
    max_run_s: float | None
    actuator_id: str | None
    enabled: bool = True
    errors: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "consumer_id": self.consumer_id,
            "target": self.target,
            "critical": self.critical,
            "pct_per_litre": self.pct_per_litre,
            "flow_lps": self.flow_lps,
            "max_run_s": self.max_run_s,
            "actuator_id": self.actuator_id,
            "enabled": self.enabled,
            "errors": list(self.errors),
        }


@dataclass(frozen=True)
class RainDeferralPolicy:
    """Only used when the pack explicitly defines a deferral rule."""

    probability_pct: float
    margin_pct: float


@dataclass(frozen=True)
class AllocationPolicy:
    pack: str
    source: str | None = None
    resource_unit: str | None = None
    capacity_l: float | None = None
    reserve_floor_l: float | None = None
    min_dose_l: float | None = None
    max_concurrent: int | None = None
    consumers: dict[str, ConsumerSpec] = field(default_factory=dict)
    rain_deferral: RainDeferralPolicy | None = None
    critical_only: bool = False
    error: str | None = None

    def consumer(self, consumer_id: str) -> ConsumerSpec | None:
        return self.consumers.get(consumer_id)

    def as_dict(self) -> dict[str, Any]:
        return {
            "pack": self.pack,
            "source": self.source,
            "resource_unit": self.resource_unit,
            "capacity_l": self.capacity_l,
            "reserve_floor_l": self.reserve_floor_l,
            "min_dose_l": self.min_dose_l,
            "max_concurrent": self.max_concurrent,
            "rain_deferral": (
                {
                    "probability_pct": self.rain_deferral.probability_pct,
                    "margin_pct": self.rain_deferral.margin_pct,
                }
                if self.rain_deferral
                else None
            ),
            "critical_only": self.critical_only,
            "consumers": [spec.as_dict() for spec in self.consumers.values()],
            "error": self.error,
        }


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _positive(value: object) -> float | None:
    number = _number(value)
    return number if number is not None and number > 0.0 else None


def _int(value: object) -> int | None:
    number = _number(value)
    if number is None or number != int(number) or number < 1:
        return None
    return int(number)


def _parse_consumer(raw: object, actuators: list[Mapping[str, Any]]) -> ConsumerSpec:
    if not isinstance(raw, Mapping):
        return ConsumerSpec(
            consumer_id="", target=None, critical=None, pct_per_litre=None,
            flow_lps=None, max_run_s=None, actuator_id=None, enabled=False,
            errors=("consumer entry is not a mapping",),
        )
    consumer_id = str(raw.get("id") or "").strip()
    errors: list[str] = []
    if not consumer_id:
        errors.append("consumer has no id")
    target = _number(raw.get("target"))
    critical = _number(raw.get("critical"))
    if target is None or not 0.0 <= target <= 100.0:
        errors.append("target is missing or outside 0-100")
        target = None
    if critical is not None and not 0.0 <= critical <= 100.0:
        errors.append("critical is outside 0-100")
        critical = None
    pct_per_litre = _positive(raw.get("pct_per_litre"))
    if pct_per_litre is None:
        errors.append("pct_per_litre is missing or not positive")

    matching = [
        item for item in actuators if str(item.get("node") or "").strip() == consumer_id
    ]
    actuator_id: str | None = None
    flow_lps: float | None = None
    max_run_s: float | None = None
    if not matching:
        errors.append("no actuator is mapped to this consumer")
    elif len(matching) > 1:
        errors.append("more than one actuator is mapped to this consumer")
    else:
        actuator = matching[0]
        actuator_id = str(actuator.get("id") or "").strip() or None
        flow_lps = _positive(actuator.get("flow_lps"))
        max_run_s = _positive(actuator.get("max_on_s"))
        if flow_lps is None:
            errors.append("actuator flow_lps is missing or not positive")
        if max_run_s is None:
            errors.append("actuator max_on_s is missing or not positive")

    return ConsumerSpec(
        consumer_id=consumer_id,
        target=target,
        critical=critical,
        pct_per_litre=pct_per_litre,
        flow_lps=flow_lps,
        max_run_s=max_run_s,
        actuator_id=actuator_id,
        enabled=bool(raw.get("enabled", True)),
        errors=tuple(errors),
    )


def load_allocation_policy_data(
    data: object, *, pack: str, source: str | None = None
) -> AllocationPolicy:
    """Validate the pack. Never raises; a broken policy carries `error`."""
    source = source or f"packs/{pack}.yaml"
    if not isinstance(data, Mapping):
        return AllocationPolicy(pack=pack, error="Pack data is not a mapping.", source=source)

    resource = data.get("resource")
    if not isinstance(resource, Mapping):
        return AllocationPolicy(pack=pack, error="Pack has no resource section.", source=source)
    unit = str(resource.get("unit") or "").strip().lower()
    if unit not in RESOURCE_UNITS:
        return AllocationPolicy(
            pack=pack,
            error=f"Resource unit {unit or '(missing)'!r} is not a volume in litres.",
            source=source,
        )
    capacity = _positive(resource.get("capacity"))
    reserve_floor = _number(resource.get("reserve_floor"))
    if capacity is None:
        return AllocationPolicy(
            pack=pack,
            error="Resource capacity is missing or not positive.",
            source=source,
        )
    if reserve_floor is None or reserve_floor < 0.0:
        return AllocationPolicy(
            pack=pack, error="Resource reserve_floor is missing or negative.", source=source
        )
    if reserve_floor > capacity:
        return AllocationPolicy(
            pack=pack,
            error="Resource reserve_floor is larger than the resource capacity.",
            source=source,
        )

    policy = data.get("policy")
    policy = policy if isinstance(policy, Mapping) else {}
    min_dose = _positive(policy.get("min_dose_l"))
    if min_dose is None:
        return AllocationPolicy(
            pack=pack,
            error="policy.min_dose_l is missing or not positive.",
            source=source,
        )
    safety = policy.get("safety")
    safety = safety if isinstance(safety, Mapping) else {}
    raw_concurrent = safety.get("max_concurrent")
    if raw_concurrent is None:
        raw_concurrent = policy.get("max_concurrent")
    max_concurrent = _int(raw_concurrent)
    if max_concurrent is None:
        return AllocationPolicy(
            pack=pack,
            error="policy.max_concurrent is missing or not a positive integer.",
            source=source,
        )

    raw_consumers = data.get("consumers")
    if not isinstance(raw_consumers, list):
        return AllocationPolicy(pack=pack, error="Pack has no consumers list.", source=source)
    raw_actuators = data.get("actuators")
    actuators = (
        [item for item in raw_actuators if isinstance(item, Mapping)]
        if isinstance(raw_actuators, list)
        else []
    )

    consumers: dict[str, ConsumerSpec] = {}
    for entry in raw_consumers:
        spec = _parse_consumer(entry, actuators)
        if not spec.consumer_id:
            return AllocationPolicy(pack=pack, error="A consumer entry has no id.", source=source)
        if spec.consumer_id in consumers:
            return AllocationPolicy(
                pack=pack, error=f"Duplicate consumer id: {spec.consumer_id}.", source=source
            )
        consumers[spec.consumer_id] = spec

    rain_deferral: RainDeferralPolicy | None = None
    raw_deferral = policy.get("rain_deferral")
    if isinstance(raw_deferral, Mapping):
        probability = _number(raw_deferral.get("probability"))
        margin = _number(raw_deferral.get("margin"))
        if (
            probability is None
            or margin is None
            or not 0.0 <= probability <= 100.0
            or margin < 0.0
        ):
            return AllocationPolicy(
                pack=pack,
                error="policy.rain_deferral must define probability (0-100) and margin (>=0).",
                source=source,
            )
        rain_deferral = RainDeferralPolicy(probability_pct=probability, margin_pct=margin)

    return AllocationPolicy(
        pack=pack,
        source=source,
        resource_unit=unit,
        capacity_l=capacity,
        reserve_floor_l=reserve_floor,
        min_dose_l=min_dose,
        max_concurrent=max_concurrent,
        consumers=consumers,
        rain_deferral=rain_deferral,
    )


# =====================================
# INPUTS AND RESULT TYPES
# =====================================


@dataclass(frozen=True)
class ResourceState:
    """Validated current resource volume. `available` is false without one."""

    volume_l: float | None
    source: str | None = None
    reason: str | None = None

    @property
    def available(self) -> bool:
        return self.volume_l is not None


@dataclass(frozen=True)
class ConsumerInput:
    node_id: str
    deployment_status: str
    urgency_status: str
    urgency_score: float | None
    urgency_reasons: tuple[str, ...] = ()
    moisture: float | None = None
    moisture_quality: str = "missing"
    moisture_calibrated: bool = False
    moisture_received_at: float | None = None
    provenance: str = "unknown"
    rain_probability_pct: float | None = None


@dataclass(frozen=True)
class Budget:
    volume_l: float | None
    reserve_floor_l: float | None
    available_l: float | None
    allocated_l: float
    remaining_l: float | None
    source: str | None
    reason: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "volume_l": _round(self.volume_l),
            "reserve_floor_l": _round(self.reserve_floor_l),
            "available_l": _round(self.available_l),
            "allocated_l": _round(self.allocated_l),
            "remaining_l": _round(self.remaining_l),
            "source": self.source,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class AllocationEntry:
    node_id: str
    rank: int | None
    eligible: bool
    allocated: bool
    urgency_score: float | None
    urgency_status: str
    current_moisture: float | None
    target: float | None
    critical: float | None
    pct_per_litre: float | None
    request_litres: float | None
    allocated_litres: float
    flow_lps: float | None
    max_run_s: float | None
    max_delivery_l: float | None
    runtime_s: float | None
    limiting_constraint: str | None
    reason: str
    detail: str | None
    quality: str
    provenance: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "priority_rank": self.rank,
            "eligible": self.eligible,
            "allocated": self.allocated,
            "urgency_score": self.urgency_score,
            "urgency_status": self.urgency_status,
            "current_moisture": _round(self.current_moisture),
            "target_moisture": _round(self.target),
            "critical_moisture": _round(self.critical),
            "pct_per_litre": _round(self.pct_per_litre),
            "requested_litres": _round(self.request_litres),
            "allocated_litres": _round(self.allocated_litres),
            "flow_lps": _round(self.flow_lps),
            "max_run_s": _round(self.max_run_s),
            "max_delivery_l": _round(self.max_delivery_l),
            "proposed_runtime_s": _round(self.runtime_s, 3),
            "limiting_constraint": self.limiting_constraint,
            "reason": self.reason,
            "detail": self.detail,
            "quality": self.quality,
            "provenance": self.provenance,
            "execution_status": EXECUTION_STATUS,
        }


@dataclass(frozen=True)
class AllocationPlan:
    plan_id: str
    generated_at: int
    status: str
    execution_status: str
    pack: str
    allocator_version: str
    input_snapshot_at: int
    policy: dict[str, Any]
    resource: dict[str, Any]
    budget: Budget
    consumers: list[AllocationEntry]
    summary: dict[str, Any]
    constraints: list[str]
    rain_deferral_available: bool
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "generated_at": self.generated_at,
            "status": self.status,
            "execution_status": self.execution_status,
            "pack": self.pack,
            "allocator_version": self.allocator_version,
            "input_snapshot_at": self.input_snapshot_at,
            "policy": self.policy,
            "resource": self.resource,
            "budget": self.budget.as_dict(),
            "consumers": [entry.as_dict() for entry in self.consumers],
            "summary": self.summary,
            "constraints": self.constraints,
            "rain_deferral_available": self.rain_deferral_available,
            "error": self.error,
        }


def _round(value: float | None, digits: int = 6) -> float | None:
    return None if value is None else round(value, digits)


def _floor_micro(value: float) -> float:
    return math.floor(value * MICRO + 1e-9) / MICRO


# =====================================
# COMPONENT CALCULATIONS
# =====================================


def available_budget(
    volume_l: float | None, reserve_floor_l: float | None, *, capacity_l: float | None = None
) -> tuple[float | None, str | None]:
    """`max(0, volume - reserve_floor)` with explicit validation."""
    if volume_l is None:
        return None, "RESOURCE_VOLUME_UNAVAILABLE"
    if not math.isfinite(volume_l) or volume_l < 0.0:
        return None, "RESOURCE_VOLUME_INVALID"
    if reserve_floor_l is None:
        return None, "RESERVE_FLOOR_UNAVAILABLE"
    if not math.isfinite(reserve_floor_l) or reserve_floor_l < 0.0:
        return None, "RESERVE_FLOOR_INVALID"
    if capacity_l is not None and volume_l > capacity_l:
        return None, "RESOURCE_VOLUME_EXCEEDS_CAPACITY"
    return max(0.0, round(volume_l - reserve_floor_l, 6)), None


def consumer_need(
    target: float | None, moisture: float | None, pct_per_litre: float | None
) -> float:
    """Litres needed to reach the target. Never negative."""
    if target is None:
        raise AllocationConfigError(INVALID_CONFIGURATION, "Consumer target is missing.")
    if moisture is None:
        raise AllocationConfigError(STALE_DATA, "Consumer moisture is unavailable.")
    if pct_per_litre is None or not math.isfinite(pct_per_litre) or pct_per_litre <= 0.0:
        raise AllocationConfigError(
            MISSING_CONVERSION, "pct_per_litre must be a positive number."
        )
    return max(0.0, (target - moisture) / pct_per_litre)


def actuator_capacity(flow_lps: float | None, max_run_s: float | None) -> float:
    """`flow_lps * max_run_s` with explicit validation."""
    if flow_lps is None or not math.isfinite(flow_lps) or flow_lps <= 0.0:
        raise AllocationConfigError(ACTUATOR_UNAVAILABLE, "Actuator flow is not positive.")
    if max_run_s is None or not math.isfinite(max_run_s) or max_run_s <= 0.0:
        raise AllocationConfigError(ACTUATOR_UNAVAILABLE, "Actuator run limit is not positive.")
    return flow_lps * max_run_s


def plan_id_for(payload: Mapping[str, Any]) -> str:
    """Deterministic plan identity. Same inputs, same ID."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return "alloc-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


# =====================================
# MAIN ALGORITHM
# =====================================


def _entry(
    consumer: ConsumerInput,
    spec: ConsumerSpec | None,
    *,
    rank: int | None = None,
    eligible: bool = False,
    allocated: bool = False,
    request_litres: float | None = None,
    allocated_litres: float = 0.0,
    runtime_s: float | None = None,
    limiting_constraint: str | None = None,
    reason: str,
    detail: str | None = None,
) -> AllocationEntry:
    max_delivery = None
    if spec and spec.flow_lps is not None and spec.max_run_s is not None:
        try:
            max_delivery = actuator_capacity(spec.flow_lps, spec.max_run_s)
        except AllocationConfigError:
            max_delivery = None
    return AllocationEntry(
        node_id=consumer.node_id,
        rank=rank,
        eligible=eligible,
        allocated=allocated,
        urgency_score=consumer.urgency_score,
        urgency_status=consumer.urgency_status,
        current_moisture=consumer.moisture,
        target=None if spec is None else spec.target,
        critical=None if spec is None else spec.critical,
        pct_per_litre=None if spec is None else spec.pct_per_litre,
        request_litres=request_litres,
        allocated_litres=allocated_litres,
        flow_lps=None if spec is None else spec.flow_lps,
        max_run_s=None if spec is None else spec.max_run_s,
        max_delivery_l=max_delivery,
        runtime_s=runtime_s,
        limiting_constraint=limiting_constraint,
        reason=reason,
        detail=detail,
        quality=consumer.moisture_quality,
        provenance=consumer.provenance,
    )


def _consumer_eligibility(
    consumer: ConsumerInput, spec: ConsumerSpec | None, policy: AllocationPolicy
) -> tuple[bool, str | None, str | None]:
    """Return (eligible, reason, detail) for inputs that block allocation."""
    if consumer.deployment_status == "reserved":
        return False, RESERVED, "Reserved slot is not deployed and is not scored."
    if consumer.urgency_status != "scored" or consumer.urgency_score is None:
        reasons = ", ".join(consumer.urgency_reasons) or consumer.urgency_status
        return False, INSUFFICIENT_URGENCY, reasons
    if spec is None:
        return False, INVALID_CONFIGURATION, "Consumer is not in the active pack."
    if not spec.enabled:
        return False, CONSUMER_DISABLED, "Consumer is disabled in the active pack."
    if spec.errors:
        if any("pct_per_litre" in error for error in spec.errors):
            return False, MISSING_CONVERSION, "; ".join(spec.errors)
        if any(
            "actuator" in error or "flow_lps" in error or "max_on_s" in error
            for error in spec.errors
        ):
            return False, ACTUATOR_UNAVAILABLE, "; ".join(spec.errors)
        return False, INVALID_CONFIGURATION, "; ".join(spec.errors)
    if policy.critical_only:
        if not consumer.moisture_calibrated or consumer.moisture is None:
            return (
                False,
                DROUGHT_CRITICAL_ONLY_RESTRICTION,
                "Drought mode is active and calibrated moisture is unavailable.",
            )
        if consumer.moisture_quality != "valid":
            return (
                False,
                DROUGHT_CRITICAL_ONLY_RESTRICTION,
                f"Drought mode requires valid moisture; quality={consumer.moisture_quality}.",
            )
        if spec.critical is None or not math.isfinite(spec.critical):
            return (
                False,
                DROUGHT_CRITICAL_ONLY_RESTRICTION,
                "Drought mode is active, but no critical threshold is configured.",
            )
        if consumer.moisture >= spec.critical:
            return (
                False,
                DROUGHT_CRITICAL_ONLY_RESTRICTION,
                f"Drought mode is critical-only; moisture {consumer.moisture:g} % is "
                f"not below critical {spec.critical:g} %.",
            )
    if not consumer.moisture_calibrated or consumer.moisture is None:
        return False, STALE_DATA, f"moisture_quality={consumer.moisture_quality}"
    if consumer.moisture_quality != "valid":
        return False, STALE_DATA, f"moisture_quality={consumer.moisture_quality}"
    if spec.target is None:
        return False, INVALID_CONFIGURATION, "Consumer target is missing."
    return True, None, None


def allocate(
    *,
    now: float,
    policy: AllocationPolicy,
    resource: ResourceState,
    consumers: list[ConsumerInput],
) -> AllocationPlan:
    """Run the priority-greedy allocation. Pure and deterministic."""
    generated_at = int(now)
    resource_payload = {
        "volume_l": _round(resource.volume_l),
        "available": resource.available,
        "source": resource.source,
        "reason": resource.reason,
        "execution_status": EXECUTION_STATUS,
    }
    base_payload = {
        "policy": policy.as_dict(),
        "resource": resource_payload,
        "consumers": [
            {
                "node_id": item.node_id,
                "deployment_status": item.deployment_status,
                "urgency_status": item.urgency_status,
                "urgency_score": item.urgency_score,
                "moisture": item.moisture,
                "quality": item.moisture_quality,
                "rain_probability_pct": item.rain_probability_pct,
            }
            for item in consumers
        ],
    }

    if policy.error is not None:
        return AllocationPlan(
            plan_id=plan_id_for(base_payload),
            generated_at=generated_at,
            status=STATUS_INVALID_CONFIGURATION,
            execution_status=EXECUTION_STATUS,
            pack=policy.pack,
            allocator_version=ALLOCATOR_VERSION,
            input_snapshot_at=generated_at,
            policy=policy.as_dict(),
            resource=resource_payload,
            budget=Budget(
                volume_l=resource.volume_l,
                reserve_floor_l=policy.reserve_floor_l,
                available_l=None,
                allocated_l=0.0,
                remaining_l=None,
                source=resource.source,
                reason=policy.error,
            ),
            consumers=[
                _entry(
                    consumer,
                    policy.consumer(consumer.node_id),
                    reason=INVALID_CONFIGURATION,
                    detail=policy.error,
                )
                for consumer in consumers
            ],
            summary={
                "eligible_count": 0,
                "ineligible_count": len(consumers),
                "allocated_count": 0,
                "not_allocated_count": len(consumers),
                "total_available_l": None,
                "total_allocated_l": 0.0,
                "unallocated_l": None,
            },
            constraints=[INVALID_CONFIGURATION],
            rain_deferral_available=policy.rain_deferral is not None,
            error=policy.error,
        )

    budget_l, budget_reason = available_budget(
        resource.volume_l, policy.reserve_floor_l, capacity_l=policy.capacity_l
    )
    resource_budget_available = budget_l is not None
    if not resource_budget_available:
        budget_l = None

    entries: list[AllocationEntry] = []
    ranked: list[tuple[ConsumerInput, ConsumerSpec]] = []
    for consumer in consumers:
        spec = policy.consumer(consumer.node_id)
        eligible, reason, detail = _consumer_eligibility(consumer, spec, policy)
        if eligible:
            ranked.append((consumer, spec))  # type: ignore[arg-type]
            continue
        entries.append(
            _entry(consumer, spec, reason=reason or INVALID_CONFIGURATION, detail=detail)
        )

    # Highest urgency first; consumer ID ascending is the documented tie-break.
    ranked.sort(key=lambda pair: (-(pair[0].urgency_score or 0.0), pair[0].node_id))

    remaining = budget_l if budget_l is not None else 0.0
    allocated_total = 0.0
    concurrent = 0
    constraints: list[str] = []
    if not resource_budget_available:
        constraints.append(INSUFFICIENT_RESOURCE)
    if budget_l == 0.0:
        constraints.append(LIMIT_BUDGET)

    for rank, (consumer, spec) in enumerate(ranked, start=1):
        assert spec.target is not None
        target = spec.target
        moisture = consumer.moisture
        assert moisture is not None

        # Rain deferral exists only when the pack defines it and a real forecast
        # value is present. The pack has no deferral rule today.
        if (
            policy.rain_deferral is not None
            and consumer.rain_probability_pct is not None
            and consumer.rain_probability_pct > policy.rain_deferral.probability_pct
            and moisture > (spec.critical or 0.0) + policy.rain_deferral.margin_pct
        ):
            entries.append(
                _entry(
                    consumer,
                    spec,
                    rank=rank,
                    eligible=True,
                    reason=RAIN_WAIT,
                    detail="Trustworthy rain probability meets the configured deferral rule.",
                )
            )
            constraints.append(RAIN_WAIT)
            continue

        if moisture >= target:
            entries.append(
                _entry(
                    consumer,
                    spec,
                    rank=rank,
                    eligible=True,
                    request_litres=0.0,
                    reason=ABOVE_TARGET,
                    detail=f"Moisture {moisture:g} % is at or above target {target:g} %.",
                )
            )
            continue

        try:
            need = consumer_need(target, moisture, spec.pct_per_litre)
            max_delivery = actuator_capacity(spec.flow_lps, spec.max_run_s)
        except AllocationConfigError as exc:
            entries.append(
                _entry(
                    consumer,
                    spec,
                    rank=rank,
                    reason=exc.code,
                    detail=exc.message,
                )
            )
            continue

        if not resource_budget_available:
            entries.append(
                _entry(
                    consumer,
                    spec,
                    rank=rank,
                    eligible=True,
                    request_litres=need,
                    reason=INSUFFICIENT_RESOURCE,
                    detail=resource.reason,
                    limiting_constraint=LIMIT_RESOURCE,
                )
            )
            continue

        if remaining < policy.min_dose_l:
            entries.append(
                _entry(
                    consumer,
                    spec,
                    rank=rank,
                    eligible=True,
                    request_litres=need,
                    reason=NO_BUDGET,
                    detail=f"Remaining budget {remaining:.6g} L is below the minimum dose.",
                    limiting_constraint=LIMIT_BUDGET,
                )
            )
            continue

        if concurrent >= policy.max_concurrent:
            entries.append(
                _entry(
                    consumer,
                    spec,
                    rank=rank,
                    eligible=True,
                    request_litres=need,
                    reason=CONCURRENCY_LIMIT,
                    detail=(
                        f"Deferred: {policy.max_concurrent} actuators are already proposed "
                        "in this batch. Not scheduled."
                    ),
                    limiting_constraint=LIMIT_CONCURRENCY,
                )
            )
            continue

        grant = min(need, remaining, max_delivery)
        if need <= max_delivery and need <= remaining:
            limiting = LIMIT_NEED
        elif max_delivery <= remaining:
            limiting = LIMIT_ACTUATOR
        else:
            limiting = LIMIT_BUDGET

        grant = _floor_micro(grant)
        if grant < policy.min_dose_l:
            entries.append(
                _entry(
                    consumer,
                    spec,
                    rank=rank,
                    eligible=True,
                    request_litres=need,
                    reason=BELOW_MIN_DOSE,
                    detail=(
                        f"Grant {grant:.6g} L is below the minimum dose "
                        f"{policy.min_dose_l:g} L."
                    ),
                    limiting_constraint=LIMIT_MIN_DOSE,
                )
            )
            constraints.append(BELOW_MIN_DOSE)
            continue

        # The grant can never exceed the remaining budget.
        grant = min(grant, remaining)
        runtime_s = grant / spec.flow_lps if spec.flow_lps else None
        entries.append(
            _entry(
                consumer,
                spec,
                rank=rank,
                eligible=True,
                allocated=True,
                request_litres=need,
                allocated_litres=grant,
                runtime_s=runtime_s,
                reason=CRITICAL if moisture <= (spec.critical or -math.inf) else NEEDED,
                detail=(
                    "Moisture is at or below the critical threshold."
                    if moisture <= (spec.critical or -math.inf)
                    else "Moisture is below target."
                ),
                limiting_constraint=limiting,
            )
        )
        remaining = round(remaining - grant, 6)
        if remaining < 0.0:
            remaining = 0.0
        allocated_total = round(allocated_total + grant, 6)
        concurrent += 1
        constraints.append(limiting)

    # Deterministic output order: rank first, then node ID.
    entries.sort(
        key=lambda entry: (
            entry.rank is None,
            entry.rank if entry.rank is not None else 0,
            entry.node_id,
        )
    )

    allocated_count = sum(1 for entry in entries if entry.allocated)
    eligible_count = sum(1 for entry in entries if entry.eligible)
    summary = {
        "eligible_count": eligible_count,
        "ineligible_count": len(entries) - eligible_count,
        "allocated_count": allocated_count,
        "not_allocated_count": len(entries) - allocated_count,
        "total_available_l": _round(budget_l),
        "total_allocated_l": _round(allocated_total),
        "unallocated_l": None if budget_l is None else _round(max(0.0, remaining)),
    }
    status = STATUS_PREVIEW if resource_budget_available else STATUS_INSUFFICIENT_RESOURCE
    if resource_budget_available and allocated_total > (budget_l or 0.0) + BUDGET_TOLERANCE_L:
        # Defensive invariant: never return an overspent plan.
        raise AllocationConfigError("budget_overspent", "Allocated litres exceed the budget.")

    return AllocationPlan(
        plan_id=plan_id_for(base_payload),
        generated_at=generated_at,
        status=status,
        execution_status=EXECUTION_STATUS,
        pack=policy.pack,
        allocator_version=ALLOCATOR_VERSION,
        input_snapshot_at=generated_at,
        policy=policy.as_dict(),
        resource=resource_payload,
        budget=Budget(
            volume_l=resource.volume_l,
            reserve_floor_l=policy.reserve_floor_l,
            available_l=budget_l,
            allocated_l=allocated_total,
            remaining_l=None if budget_l is None else max(0.0, remaining),
            source=resource.source,
            reason=budget_reason or resource.reason,
        ),
        consumers=entries,
        summary=summary,
        constraints=list(dict.fromkeys(constraints)),
        rain_deferral_available=policy.rain_deferral is not None,
        error=None,
    )
