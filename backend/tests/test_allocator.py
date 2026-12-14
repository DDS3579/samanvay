"""S-11 allocator: budget, need, priority, constraints and reason codes.

All tests are pure. They supply explicit resource-volume fixtures because the
repository has no validated reservoir volume model.
"""

from __future__ import annotations

import copy

import pytest

from backend.app.engine import allocator as engine
from backend.app.engine.allocator import (
    ABOVE_TARGET,
    ACTUATOR_UNAVAILABLE,
    BELOW_MIN_DOSE,
    CONCURRENCY_LIMIT,
    CRITICAL,
    INSUFFICIENT_RESOURCE,
    INSUFFICIENT_URGENCY,
    INVALID_CONFIGURATION,
    MISSING_CONVERSION,
    NEEDED,
    NO_BUDGET,
    RAIN_WAIT,
    RESERVED,
    STALE_DATA,
    STATUS_INSUFFICIENT_RESOURCE,
    STATUS_INVALID_CONFIGURATION,
    STATUS_PREVIEW,
    AllocationConfigError,
    ConsumerInput,
    ResourceState,
    actuator_capacity,
    allocate,
    available_budget,
    consumer_need,
    load_allocation_policy_data,
)

BASE = {
    "resource": {
        "id": "reservoir",
        "unit": "litres",
        "capacity": 50,
        "reserve_floor": 5,
        "min_level_pct": 15,
    },
    "consumers": [
        {"id": "farm_a", "enabled": True, "target": 60, "critical": 25, "pct_per_litre": 2.0},
        {"id": "farm_b", "enabled": True, "target": 60, "critical": 25, "pct_per_litre": 2.0},
        {"id": "farm_c", "enabled": True, "target": 60, "critical": 25, "pct_per_litre": 2.0},
    ],
    "actuators": [
        {"id": "pump_a", "node": "farm_a", "type": "relay", "max_on_s": 60, "flow_lps": 1.0},
        {"id": "pump_b", "node": "farm_b", "type": "relay", "max_on_s": 60, "flow_lps": 1.0},
        {"id": "pump_c", "node": "farm_c", "type": "relay", "max_on_s": 60, "flow_lps": 1.0},
    ],
    "policy": {
        "min_dose_l": 1.0,
        "safety": {"max_concurrent": 2},
    },
}


def policy_data(**changes):
    data = copy.deepcopy(BASE)
    for key, value in changes.items():
        data[key] = value
    return data


def policy(**changes):
    return load_allocation_policy_data(
        policy_data(**changes), pack="irrigation", source="test"
    )


def consumer(
    node_id: str = "farm_a",
    *,
    urgency: float | None = 0.8,
    urgency_status: str = "scored",
    moisture: float | None = 40.0,
    quality: str = "valid",
    calibrated: bool = True,
    deployment: str = "active",
    rain: float | None = None,
    reasons: tuple[str, ...] = (),
) -> ConsumerInput:
    return ConsumerInput(
        node_id=node_id,
        deployment_status=deployment,
        urgency_status=urgency_status,
        urgency_score=urgency,
        urgency_reasons=reasons,
        moisture=moisture,
        moisture_quality=quality,
        moisture_calibrated=calibrated,
        moisture_received_at=1000.0,
        provenance="sim",
        rain_probability_pct=rain,
    )


def volume(value: float | None = 20.0) -> ResourceState:
    if value is None:
        return ResourceState(None, None, "NO_VALIDATED_VOLUME_MODEL")
    return ResourceState(value, "fixture", None)


def run(consumers, *, resource=None, settings=None, now=1000.0):
    return allocate(
        now=now,
        policy=settings or policy(),
        resource=resource or volume(20.0),
        consumers=consumers,
    )


def entry(plan, node_id):
    return next(item for item in plan.consumers if item.node_id == node_id)


# =====================================
# A. BUDGET AND RESERVE FLOOR
# =====================================


def test_budget_is_volume_minus_reserve_floor():
    assert available_budget(20.0, 5.0) == (15.0, None)


def test_budget_is_zero_at_reserve_floor():
    assert available_budget(5.0, 5.0) == (0.0, None)


def test_budget_is_zero_for_an_empty_reservoir():
    assert available_budget(0.0, 5.0) == (0.0, None)


def test_budget_is_zero_below_the_reserve_floor():
    assert available_budget(2.0, 5.0) == (0.0, None)


def test_budget_requires_a_resource_volume():
    budget, reason = available_budget(None, 5.0)
    assert budget is None
    assert reason == "RESOURCE_VOLUME_UNAVAILABLE"


def test_budget_rejects_a_negative_volume():
    assert available_budget(-1.0, 5.0) == (None, "RESOURCE_VOLUME_INVALID")


def test_budget_rejects_a_negative_reserve_floor():
    assert available_budget(20.0, -1.0) == (None, "RESERVE_FLOOR_INVALID")


def test_budget_rejects_a_volume_above_capacity():
    assert available_budget(60.0, 5.0, capacity_l=50.0) == (
        None,
        "RESOURCE_VOLUME_EXCEEDS_CAPACITY",
    )


def test_allocator_never_consumes_the_reserve_floor():
    plan = run([consumer("farm_a", moisture=0.0)], resource=volume(5.0))
    assert plan.budget.available_l == 0.0
    assert plan.budget.allocated_l == 0.0
    assert entry(plan, "farm_a").reason == NO_BUDGET


# =====================================
# B. CONSUMER NEED
# =====================================


def test_need_is_the_target_gap_divided_by_conversion():
    assert consumer_need(60.0, 40.0, 2.0) == pytest.approx(10.0)


def test_need_is_zero_at_or_above_target():
    assert consumer_need(60.0, 60.0, 2.0) == 0.0
    assert consumer_need(60.0, 70.0, 2.0) == 0.0


def test_need_requires_a_positive_conversion():
    with pytest.raises(AllocationConfigError) as caught:
        consumer_need(60.0, 40.0, 0.0)
    assert caught.value.code == MISSING_CONVERSION
    with pytest.raises(AllocationConfigError):
        consumer_need(60.0, 40.0, None)


def test_need_requires_moisture_and_target():
    with pytest.raises(AllocationConfigError):
        consumer_need(None, 40.0, 2.0)
    with pytest.raises(AllocationConfigError):
        consumer_need(60.0, None, 2.0)


def test_actuator_delivery_capacity_is_flow_times_run_limit():
    assert actuator_capacity(0.05, 60) == pytest.approx(3.0)


def test_actuator_capacity_requires_positive_values():
    with pytest.raises(AllocationConfigError) as caught:
        actuator_capacity(0.0, 60)
    assert caught.value.code == ACTUATOR_UNAVAILABLE
    with pytest.raises(AllocationConfigError):
        actuator_capacity(0.05, 0)


# =====================================
# C. PRIORITY ORDER
# =====================================


def test_highest_urgency_is_allocated_first():
    plan = run(
        [
            consumer("farm_a", urgency=0.2, moisture=40.0),
            consumer("farm_b", urgency=0.9, moisture=40.0),
        ],
        resource=volume(17.0),  # 17 - 5 = 12 L usable
    )
    assert entry(plan, "farm_b").allocated_litres == pytest.approx(10.0)
    assert entry(plan, "farm_a").allocated_litres == pytest.approx(2.0)


def test_equal_urgency_breaks_ties_by_node_id():
    plan = run(
        [
            consumer("farm_b", urgency=0.5),
            consumer("farm_a", urgency=0.5),
        ],
        resource=volume(17.0),
    )
    assert entry(plan, "farm_a").rank == 1
    assert entry(plan, "farm_b").rank == 2


def test_repeated_runs_are_identical():
    consumers = [
        consumer("farm_a", urgency=0.4),
        consumer("farm_b", urgency=0.4),
        consumer("farm_c", urgency=0.6),
    ]
    first = run(consumers, resource=volume(20.0)).as_dict()
    second = run(consumers, resource=volume(20.0)).as_dict()
    assert first["plan_id"] == second["plan_id"]
    assert first["consumers"] == second["consumers"]
    assert first["budget"] == second["budget"]


def test_insufficient_urgency_is_excluded_not_treated_as_zero():
    plan = run(
        [
            consumer(
                "farm_a",
                urgency=None,
                urgency_status="insufficient_data",
                reasons=("MOISTURE_STALE",),
            ),
            consumer("farm_b", urgency=0.3),
        ],
        resource=volume(20.0),
    )
    assert entry(plan, "farm_a").reason == INSUFFICIENT_URGENCY
    assert entry(plan, "farm_a").allocated_litres == 0.0
    assert entry(plan, "farm_a").rank is None
    assert entry(plan, "farm_b").rank == 1


def test_reserved_consumers_are_not_ranked():
    plan = run(
        [
            consumer(
                "farm_c",
                deployment="reserved",
                urgency=None,
                urgency_status="reserved",
                moisture=None,
            ),
            consumer("farm_a", urgency=0.3),
        ]
    )
    reserved = entry(plan, "farm_c")
    assert reserved.reason == RESERVED
    assert reserved.rank is None
    assert reserved.allocated_litres == 0.0


def test_offline_or_stale_consumers_are_not_ranked():
    plan = run(
        [
            consumer(
                "farm_a",
                urgency=None,
                urgency_status="insufficient_data",
                moisture=None,
                calibrated=False,
                quality="stale",
            ),
        ]
    )
    item = entry(plan, "farm_a")
    assert item.allocated_litres == 0.0
    assert item.reason in {INSUFFICIENT_URGENCY, STALE_DATA}


# =====================================
# D. GRANTS AND CONSTRAINTS
# =====================================


def test_consumer_need_limits_the_grant():
    plan = run([consumer("farm_a", moisture=40.0)], resource=volume(20.0))
    item = entry(plan, "farm_a")
    assert item.allocated_litres == pytest.approx(10.0)
    assert item.request_litres == pytest.approx(10.0)
    assert item.limiting_constraint == engine.LIMIT_NEED
    assert item.reason == NEEDED


def test_critical_consumer_gets_the_critical_reason():
    plan = run([consumer("farm_a", moisture=25.0)], resource=volume(20.0))
    item = entry(plan, "farm_a")
    assert item.reason == CRITICAL
    assert item.request_litres == pytest.approx(17.5)
    assert item.allocated_litres == pytest.approx(15.0)


def test_above_target_consumer_gets_no_water():
    plan = run([consumer("farm_a", moisture=65.0)], resource=volume(20.0))
    item = entry(plan, "farm_a")
    assert item.reason == ABOVE_TARGET
    assert item.allocated_litres == 0.0
    assert item.request_litres == 0.0


def test_actuator_delivery_caps_the_grant():
    settings = policy()
    data = policy_data()
    data["actuators"][0]["flow_lps"] = 0.05
    data["actuators"][0]["max_on_s"] = 60
    settings = load_allocation_policy_data(data, pack="irrigation", source="test")
    plan = run([consumer("farm_a", moisture=40.0)], settings=settings)
    item = entry(plan, "farm_a")
    assert item.max_delivery_l == pytest.approx(3.0)
    assert item.allocated_litres == pytest.approx(3.0)
    assert item.runtime_s == pytest.approx(60.0)
    assert item.limiting_constraint == engine.LIMIT_ACTUATOR


def test_remaining_budget_caps_the_grant():
    plan = run(
        [
            consumer("farm_a", urgency=0.9, moisture=40.0),
            consumer("farm_b", urgency=0.8, moisture=40.0),
        ],
        resource=volume(17.0),
    )
    assert entry(plan, "farm_a").allocated_litres == pytest.approx(10.0)
    second = entry(plan, "farm_b")
    assert second.allocated_litres == pytest.approx(2.0)
    assert second.limiting_constraint == engine.LIMIT_BUDGET


def test_budget_exhaustion_reports_no_budget():
    plan = run(
        [
            consumer("farm_a", urgency=0.9, moisture=40.0),
            consumer("farm_b", urgency=0.8, moisture=40.0),
        ],
        resource=volume(15.0),
    )
    assert entry(plan, "farm_a").allocated_litres == pytest.approx(10.0)
    assert entry(plan, "farm_b").reason == NO_BUDGET


def test_grant_below_minimum_dose_is_rejected_not_rounded_up():
    plan = run([consumer("farm_a", moisture=59.0)], resource=volume(20.0))
    item = entry(plan, "farm_a")
    assert item.reason == BELOW_MIN_DOSE
    assert item.allocated_litres == 0.0
    assert BELOW_MIN_DOSE in plan.constraints


def test_minimum_dose_comes_from_the_pack():
    data = policy_data()
    data["policy"]["min_dose_l"] = 0.25
    plan = run(
        [consumer("farm_a", moisture=59.0)],
        resource=volume(20.0),
        settings=load_allocation_policy_data(data, pack="irrigation", source="test"),
    )
    assert entry(plan, "farm_a").allocated_litres == pytest.approx(0.5)


def test_concurrency_limit_defers_consumers_without_scheduling_them():
    plan = run(
        [
            consumer("farm_a", urgency=0.9),
            consumer("farm_b", urgency=0.8),
            consumer("farm_c", urgency=0.7),
        ],
        resource=volume(30.0),
        settings=policy(),
    )
    assert entry(plan, "farm_a").allocated is True
    assert entry(plan, "farm_b").allocated is True
    third = entry(plan, "farm_c")
    assert third.reason == CONCURRENCY_LIMIT
    assert third.allocated_litres == 0.0
    assert third.rank == 3
    assert third.limiting_constraint == engine.LIMIT_CONCURRENCY


def test_missing_conversion_blocks_the_farm():
    data = policy_data()
    del data["consumers"][0]["pct_per_litre"]
    plan = run(
        [consumer("farm_a")],
        settings=load_allocation_policy_data(data, pack="irrigation", source="test"),
    )
    item = entry(plan, "farm_a")
    assert item.reason == MISSING_CONVERSION
    assert item.allocated_litres == 0.0


def test_missing_actuator_blocks_the_farm():
    data = policy_data()
    data["actuators"] = [item for item in data["actuators"] if item["node"] != "farm_a"]
    plan = run(
        [consumer("farm_a")],
        settings=load_allocation_policy_data(data, pack="irrigation", source="test"),
    )
    assert entry(plan, "farm_a").reason == ACTUATOR_UNAVAILABLE


def test_missing_flow_calibration_blocks_the_farm():
    data = policy_data()
    del data["actuators"][0]["flow_lps"]
    plan = run(
        [consumer("farm_a")],
        settings=load_allocation_policy_data(data, pack="irrigation", source="test"),
    )
    assert entry(plan, "farm_a").reason == ACTUATOR_UNAVAILABLE


def test_disabled_consumer_is_not_allocated():
    data = policy_data()
    data["consumers"][0]["enabled"] = False
    plan = run(
        [consumer("farm_a")],
        settings=load_allocation_policy_data(data, pack="irrigation", source="test"),
    )
    assert entry(plan, "farm_a").reason == engine.CONSUMER_DISABLED


def test_resource_volume_unavailable_produces_no_grants():
    plan = run([consumer("farm_a", moisture=20.0)], resource=volume(None))
    assert plan.status == STATUS_INSUFFICIENT_RESOURCE
    assert plan.budget.available_l is None
    item = entry(plan, "farm_a")
    assert item.reason == INSUFFICIENT_RESOURCE
    assert item.allocated_litres == 0.0
    assert item.request_litres == pytest.approx(20.0)
    assert INSUFFICIENT_RESOURCE in plan.constraints


def test_invalid_pack_produces_a_configuration_error_plan():
    data = policy_data()
    del data["policy"]["min_dose_l"]
    plan = run(
        [consumer("farm_a")],
        settings=load_allocation_policy_data(data, pack="irrigation", source="test"),
    )
    assert plan.status == STATUS_INVALID_CONFIGURATION
    assert plan.error is not None
    assert entry(plan, "farm_a").reason == INVALID_CONFIGURATION
    assert plan.budget.allocated_l == 0.0


def test_reserve_floor_above_capacity_is_invalid_configuration():
    data = policy_data()
    data["resource"]["reserve_floor"] = 60
    settings = load_allocation_policy_data(data, pack="irrigation", source="test")
    assert settings.error is not None


def test_rain_deferral_is_only_used_when_the_pack_defines_it():
    plan = run(
        [consumer("farm_a", moisture=40.0, rain=90.0)],
        resource=volume(20.0),
    )
    # No deferral rule in the pack: the rain value does not defer.
    assert entry(plan, "farm_a").reason == NEEDED

    data = policy_data()
    data["policy"]["rain_deferral"] = {"probability": 60, "margin": 10}
    settings = load_allocation_policy_data(data, pack="irrigation", source="test")
    deferred = run(
        [consumer("farm_a", moisture=40.0, rain=90.0)],
        resource=volume(20.0),
        settings=settings,
    )
    assert deferred.rain_deferral_available is True
    assert entry(deferred, "farm_a").reason == RAIN_WAIT
    assert entry(deferred, "farm_a").allocated_litres == 0.0


def test_stale_moisture_is_reported_as_stale_data():
    plan = run(
        [consumer("farm_a", moisture=40.0, quality="stale")],
        resource=volume(20.0),
    )
    assert entry(plan, "farm_a").reason == STALE_DATA


def test_uncalibrated_moisture_is_not_allocated():
    plan = run(
        [consumer("farm_a", moisture=2000.0, calibrated=False, quality="uncalibrated")],
        resource=volume(20.0),
    )
    assert entry(plan, "farm_a").reason == STALE_DATA


def test_plan_is_never_executed():
    plan = run([consumer("farm_a")], resource=volume(20.0))
    assert plan.execution_status == "NOT_EXECUTED"
    assert plan.status == STATUS_PREVIEW
    payload = plan.as_dict()
    assert payload["execution_status"] == "NOT_EXECUTED"
    assert all(item["execution_status"] == "NOT_EXECUTED" for item in payload["consumers"])


def test_allocated_total_never_exceeds_the_budget():
    data = policy_data()
    data["policy"]["min_dose_l"] = 0.001
    data["policy"]["safety"]["max_concurrent"] = 3
    for entry_data in data["consumers"]:
        entry_data["pct_per_litre"] = 0.01  # large needs
    settings = load_allocation_policy_data(data, pack="irrigation", source="test")
    plan = run(
        [
            consumer("farm_a", moisture=10.0),
            consumer("farm_b", moisture=10.0),
            consumer("farm_c", moisture=10.0),
        ],
        resource=volume(10.1),
        settings=settings,
    )
    assert plan.budget.available_l == pytest.approx(5.1)
    assert plan.budget.allocated_l <= plan.budget.available_l + engine.BUDGET_TOLERANCE_L
    assert plan.budget.allocated_l == pytest.approx(5.1)
    assert plan.summary["total_allocated_l"] == pytest.approx(5.1)


def test_float_precision_does_not_overspend():
    data = policy_data()
    data["policy"]["min_dose_l"] = 0.000001
    data["policy"]["safety"]["max_concurrent"] = 3
    data["consumers"][0]["pct_per_litre"] = 3.0
    data["consumers"][1]["pct_per_litre"] = 7.0
    data["consumers"][2]["pct_per_litre"] = 11.0
    settings = load_allocation_policy_data(data, pack="irrigation", source="test")
    plan = run(
        [
            consumer("farm_a", moisture=42.123456),
            consumer("farm_b", moisture=43.987654),
            consumer("farm_c", moisture=41.111111),
        ],
        resource=volume(9.999999),
        settings=settings,
    )
    total = sum(item.allocated_litres for item in plan.consumers)
    assert total <= plan.budget.available_l + 1e-9
    assert plan.budget.remaining_l >= 0.0


# =====================================
# E. FOUR-CONSUMER WORKED EXAMPLE
# =====================================


@pytest.mark.skip(
    reason=(
        "Figure 1 and its input values are not in the repository (no blueprint "
        "PDF). The published grants total 50 L in a 50 L tank while the pack "
        "defines a 5 L reserve floor, so the source is ambiguous about whether "
        "50 L is volume, capacity or usable budget. Reproducing it would require "
        "inventing inputs."
    )
)
def test_documented_four_consumer_example() -> None:
    """A 5 L, B 25 L, C 0 L, D 20 L from the original Figure 1 inputs."""
