"""S-21 policy adapters. Pure decisions over information available at decision time."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from backend.app.engine.allocator import (
    AllocationPolicy,
    ConsumerInput,
    ResourceState,
    allocate,
    consumer_need,
)
from backend.app.engine.urgency import (
    ForecastTtcInput,
    MoistureObservation,
    MoistureSample,
    RainObservation,
    UrgencyPolicy,
    WateringEvent,
    evaluate_urgency,
)

POLICIES = ("fixed_timer", "equal_split", "threshold_only", "samanvay")
POLICY_LABELS = {
    "fixed_timer": "Fixed Timer",
    "equal_split": "Equal Split",
    "threshold_only": "Threshold Only",
    "samanvay": "Samanvay",
}
POLICY_ALIASES = {
    "a": "fixed_timer",
    "fixed_timer": "fixed_timer",
    "fixed timer": "fixed_timer",
    "b": "equal_split",
    "equal_split": "equal_split",
    "equal split": "equal_split",
    "c": "threshold_only",
    "threshold_only": "threshold_only",
    "threshold only": "threshold_only",
    "d": "samanvay",
    "samanvay": "samanvay",
}


@dataclass(frozen=True)
class FarmView:
    """Information legitimately available to a policy at the current time."""

    node_id: str
    moisture_pct: float | None
    quality: str
    calibrated: bool
    observed_at: float
    connected: bool
    target_pct: float
    critical_pct: float
    wilt_pct: float
    flow_lps: float
    max_run_s: float
    pct_per_litre: float
    history: tuple[tuple[float, float], ...] = ()
    last_completed_at: float | None = None
    last_command_id: str | None = None
    observed_reservoir_level_pct: float | None = None
    forecast_available: bool = False
    forecast_ttc_hours: float | None = None
    forecast_model: str | None = None
    forecast_sample_count: int = 0
    forecast_generated_at: float | None = None
    forecast_source: str = "s17_exponential_decay"


@dataclass(frozen=True)
class DecisionContext:
    now: float
    elapsed_s: float
    previous_decision_elapsed_s: float
    decision_interval_s: float
    reservoir_volume_l: float
    reservoir_capacity_l: float
    reserve_floor_l: float
    min_level_pct: float
    drought_activation_pct: float
    farms: tuple[FarmView, ...]
    rain_probability_pct: float | None = None
    urgency_policy: UrgencyPolicy | None = None
    allocation_policy: AllocationPolicy | None = None

    @property
    def reservoir_level_pct(self) -> float:
        if self.reservoir_capacity_l <= 0:
            return 0.0
        return 100.0 * self.reservoir_volume_l / self.reservoir_capacity_l

    @property
    def available_budget_l(self) -> float:
        return max(
            0.0,
            min(
                self.reservoir_volume_l,
                self.reservoir_volume_l - self.reserve_floor_l,
            ),
        )

    @property
    def drought_active(self) -> bool:
        return self.reservoir_level_pct <= self.drought_activation_pct


@dataclass(frozen=True)
class PolicyConfig:
    fixed_timer_interval_s: float = 7200.0
    fixed_timer_dose_s: int = 60
    fixed_timer_offsets_s: dict[str, float] = field(default_factory=dict)
    threshold_pct: float | None = None  # None = farm target threshold


@dataclass(frozen=True)
class WaterCommand:
    node_id: str
    duration_s: int
    reason: str
    requested_litres: float
    priority_rank: int | None = None
    allocated_litres: float | None = None


def normalize_policy(value: str) -> str:
    key = (value or "").strip().lower()
    if key not in POLICY_ALIASES:
        raise ValueError(f"Unknown policy {value!r}. Choose one of: {', '.join(POLICIES)}.")
    return POLICY_ALIASES[key]


def _valid_demand(farm: FarmView) -> float | None:
    if not farm.connected or not farm.calibrated or farm.quality != "valid":
        return None
    if farm.moisture_pct is None or farm.pct_per_litre <= 0:
        return None
    need = consumer_need(farm.target_pct, farm.moisture_pct, farm.pct_per_litre)
    return need if need > 0 else 0.0


def _max_delivery(farm: FarmView) -> float:
    return max(0.0, farm.flow_lps * farm.max_run_s)


def _command_for_litres(
    farm: FarmView, litres: float, *, reason: str, rank: int | None = None
) -> WaterCommand | None:
    if litres <= 0 or farm.flow_lps <= 0:
        return None
    duration = int(min(farm.max_run_s, max(0.0, litres / farm.flow_lps + 1e-9)))
    if duration < 1:
        return None
    return WaterCommand(
        node_id=farm.node_id,
        duration_s=duration,
        reason=reason,
        requested_litres=round(duration * farm.flow_lps, 6),
        priority_rank=rank,
        allocated_litres=round(duration * farm.flow_lps, 6),
    )


def decide_fixed_timer(ctx: DecisionContext, config: PolicyConfig) -> list[WaterCommand]:
    """Fixed scheduled irrigation, independent of moisture or urgency."""
    commands: list[WaterCommand] = []
    interval = float(config.fixed_timer_interval_s)
    if interval <= 0:
        return commands
    for farm in sorted(ctx.farms, key=lambda item: item.node_id):
        offset = float(config.fixed_timer_offsets_s.get(farm.node_id, 0.0)) % interval
        prev = ctx.previous_decision_elapsed_s
        now = ctx.elapsed_s
        due = False
        if now + 1e-9 >= offset:
            last_slot = int((now - offset + 1e-9) // interval)
            slot_time = offset + last_slot * interval
            if prev < slot_time <= now + 1e-9:
                due = True
        if not due:
            continue
        duration = int(max(1, min(int(farm.max_run_s), config.fixed_timer_dose_s)))
        commands.append(
            WaterCommand(
                node_id=farm.node_id,
                duration_s=duration,
                reason="FIXED_SCHEDULE",
                requested_litres=round(duration * farm.flow_lps, 6),
                allocated_litres=round(duration * farm.flow_lps, 6),
            )
        )
    return commands


def decide_equal_split(ctx: DecisionContext, config: PolicyConfig) -> list[WaterCommand]:
    """Divide available water equally among farms with valid demand."""
    del config
    eligible: dict[str, tuple[FarmView, float, float]] = {}
    for farm in sorted(ctx.farms, key=lambda item: item.node_id):
        demand = _valid_demand(farm)
        if demand is None or demand <= 0:
            continue
        eligible[farm.node_id] = (farm, demand, _max_delivery(farm))
    if not eligible:
        return []
    budget = ctx.available_budget_l
    if budget <= 0:
        return []
    share = budget / len(eligible)
    grants = {
        node_id: min(demand, share, max_delivery)
        for node_id, (_, demand, max_delivery) in eligible.items()
    }
    remaining = max(0.0, budget - sum(grants.values()))
    # Documented deterministic rule: alphabetical round-robin for remainder.
    while remaining > 1e-9:
        progressed = False
        for node_id in sorted(eligible):
            _, demand, max_delivery = eligible[node_id]
            room = min(demand, max_delivery) - grants[node_id]
            if room <= 1e-9:
                continue
            add = min(room, remaining)
            grants[node_id] += add
            remaining -= add
            progressed = True
            if remaining <= 1e-9:
                break
        if not progressed:
            break
    commands: list[WaterCommand] = []
    for node_id in sorted(eligible):
        farm = eligible[node_id][0]
        command = _command_for_litres(farm, grants[node_id], reason="EQUAL_SPLIT")
        if command is not None:
            commands.append(command)
    return commands


def decide_threshold_only(ctx: DecisionContext, config: PolicyConfig) -> list[WaterCommand]:
    """First-come (farm_id sorted) threshold priority; no urgency or forecast."""
    budget = ctx.available_budget_l
    if budget <= 0:
        return []
    commands: list[WaterCommand] = []
    remaining = budget
    for rank, farm in enumerate(sorted(ctx.farms, key=lambda item: item.node_id), start=1):
        if remaining <= 0:
            break
        if not farm.connected or not farm.calibrated or farm.quality != "valid":
            continue
        if farm.moisture_pct is None:
            continue
        threshold = (
            float(config.threshold_pct)
            if config.threshold_pct is not None
            else float(farm.target_pct)
        )
        if farm.moisture_pct >= threshold:
            continue
        demand = _valid_demand(farm)
        if demand is None or demand <= 0:
            continue
        grant = min(demand, _max_delivery(farm), remaining)
        command = _command_for_litres(farm, grant, reason="THRESHOLD_FCFS", rank=rank)
        if command is None:
            continue
        commands.append(command)
        remaining = max(0.0, remaining - command.requested_litres)
    return commands


def decide_samanvay(ctx: DecisionContext, config: PolicyConfig) -> list[WaterCommand]:
    """Real S-10 urgency -> S-11 deterministic allocation pipeline."""
    del config
    if ctx.urgency_policy is None or ctx.allocation_policy is None:
        raise ValueError("Samanvay policy requires urgency and allocation policies.")
    urgency_results = []
    consumers: list[ConsumerInput] = []
    for farm in sorted(ctx.farms, key=lambda item: item.node_id):
        history = [MoistureSample(ts=ts, value=value) for ts, value in farm.history[-24:]]
        watering = (
            WateringEvent(
                completed_at=farm.last_completed_at,
                command_id=farm.last_command_id or "benchmark-command",
            )
            if farm.last_completed_at is not None
            else None
        )
        rain = (
            RainObservation(
                probability_pct=float(ctx.rain_probability_pct),
                source="scenario_weather_forecast",
                observed_at=ctx.now,
            )
            if ctx.rain_probability_pct is not None
            else None
        )
        forecast_input = (
            ForecastTtcInput(
                available=True,
                ttc_hours=farm.forecast_ttc_hours,
                model=farm.forecast_model or "s17_exponential_decay",
                status="valid",
                reason=None,
                source=farm.forecast_source,
                generated_at=farm.forecast_generated_at,
                valid=True,
                stale=False,
                sample_count=farm.forecast_sample_count,
            )
            if farm.forecast_available and farm.forecast_ttc_hours is not None
            else None
        )
        observation = MoistureObservation(
            value=farm.moisture_pct,
            unit="%",
            quality=farm.quality,
            calibrated=farm.calibrated,
            received_at=farm.observed_at if farm.calibrated else None,
        )
        result = evaluate_urgency(
            node_id=farm.node_id,
            deployment_status="active",
            node_online=farm.connected,
            now=ctx.now,
            moisture=observation,
            samples=history,
            watering=watering,
            rain=rain,
            policy=ctx.urgency_policy,
            provenance="SIMULATED",
            forecast=forecast_input,
            rain_unavailable_reason=None if rain else "WEATHER_PROBABILITY_UNAVAILABLE",
        )
        urgency_results.append(result)
        consumers.append(
            ConsumerInput(
                node_id=farm.node_id,
                deployment_status="active",
                urgency_status=result.status,
                urgency_score=result.score,
                urgency_reasons=tuple(result.reasons),
                moisture=farm.moisture_pct,
                moisture_quality=farm.quality,
                moisture_calibrated=farm.calibrated,
                moisture_received_at=farm.observed_at if farm.calibrated else None,
                provenance="SIMULATED",
                rain_probability_pct=(
                    float(ctx.rain_probability_pct)
                    if rain is not None and result.rain.adjusted
                    else None
                ),
            )
        )
    allocation_policy = replace(
        ctx.allocation_policy,
        capacity_l=ctx.reservoir_capacity_l,
        reserve_floor_l=ctx.reserve_floor_l,
    )
    if ctx.drought_active:
        allocation_policy = replace(allocation_policy, critical_only=True)
    plan = allocate(
        now=ctx.now,
        policy=allocation_policy,
        resource=ResourceState(
            volume_l=ctx.reservoir_volume_l,
            source="benchmark_current_reservoir_volume",
        ),
        consumers=consumers,
    )
    by_id = {farm.node_id: farm for farm in ctx.farms}
    commands: list[WaterCommand] = []
    for entry in plan.consumers:
        if not entry.allocated or entry.allocated_litres <= 0:
            continue
        farm = by_id.get(entry.node_id)
        if farm is None:
            continue
        duration = int(
            max(
                1,
                min(
                    farm.max_run_s,
                    round(entry.runtime_s or (entry.allocated_litres / farm.flow_lps)),
                ),
            )
        )
        diluted = min(entry.allocated_litres, duration * farm.flow_lps)
        commands.append(
            WaterCommand(
                node_id=farm.node_id,
                duration_s=duration,
                reason="SAMANVAY_ALLOCATION",
                requested_litres=round(duration * farm.flow_lps, 6),
                priority_rank=entry.rank,
                allocated_litres=round(diluted, 6),
            )
        )
    return commands


DECIDERS = {
    "fixed_timer": decide_fixed_timer,
    "equal_split": decide_equal_split,
    "threshold_only": decide_threshold_only,
    "samanvay": decide_samanvay,
}


def decide(
    policy: str, ctx: DecisionContext, config: PolicyConfig | None = None
) -> list[WaterCommand]:
    return DECIDERS[normalize_policy(policy)](ctx, config or PolicyConfig())
