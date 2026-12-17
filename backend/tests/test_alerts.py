"""Alert rules, lifecycle, persistence and the 90-second acceptance path."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from backend.app.alert_rules import (
    ALERT_LOW_RESERVOIR,
    ALERT_NODE_OFFLINE,
    ALERT_SAFETY_RULE_TRIGGERED,
    ALERT_SENSOR_FAULT,
    ALERT_STALE_DATA,
    ALERT_STUCK_SENSOR,
    SEVERITY_CRITICAL,
    SEVERITY_WARNING,
    STATUS_ACKNOWLEDGED,
    STATUS_ACTIVE,
    STATUS_RESOLVED,
    AlertCandidate,
    MetricObservation,
    NodeObservation,
    RuleConfig,
    build_candidates,
)
from backend.app.alert_service import AlertEngine, AlertService
from backend.app.config import RESERVOIR_NODE_ID
from backend.app.db import Database
from backend.app.ingest import IngestService, StatusUpdate
from backend.app.state import WorldState
from backend.tests.conftest import (
    T0,
    ManualClock,
    encode,
    farm_telemetry,
    reservoir_telemetry,
    status_payload,
    topic,
)

SOIL = {"dry_reference_raw": 3200, "wet_reference_raw": 1300}
LEVEL = {"empty_distance_cm": 38.0, "full_distance_cm": 22.0}


def epoch(value: datetime) -> int:
    return int(value.replace(tzinfo=UTC).timestamp())


def send(ingest: IngestService, node_id: str, kind: str, payload):
    return ingest.handle_message(topic(node_id, kind), encode(payload))


class Harness:
    def __init__(self, db, clock: ManualClock, *, config: RuleConfig | None = None):
        self.db = db
        self.clock = clock
        self.state = WorldState(clock=clock)
        self.state.hydrate(db)
        self.ingest = IngestService(db, clock=clock, state=self.state)
        self.service = AlertService(db, clock=clock)
        self.engine = AlertEngine(
            db,
            self.state,
            self.service,
            clock=clock,
            now_epoch=lambda: epoch(clock.now),
            config=config,
        )

    def send(self, node_id: str, kind: str, payload):
        return send(self.ingest, node_id, kind, payload)

    def run(self):
        return self.engine.run()

    def open_alerts(self, **kwargs):
        return self.service.list_alerts(status="open", **kwargs)


@pytest.fixture
def harness(db) -> Harness:
    return Harness(db, ManualClock(T0))


def current_stuck(harness: Harness) -> list:
    now = epoch(harness.clock.now)
    return harness.engine.stuck_findings(harness.engine.observations(now), now)


def candidate(alert_type: str = ALERT_NODE_OFFLINE, **overrides) -> AlertCandidate:
    values = dict(
        type=alert_type,
        severity=SEVERITY_WARNING,
        dedupe_key=f"{alert_type}:farm_a",
        title="Test alert",
        description="A test condition is true.",
        suggested_action="Check the node.",
        source="rule.test.v1",
        node_id="farm_a",
    )
    values.update(overrides)
    return AlertCandidate(**values)


# =====================================
# RULE UNIT TESTS
# =====================================


def observation(**overrides) -> NodeObservation:
    values = dict(
        node_id="farm_a",
        node_type="farm",
        deployment_status="active",
        connection_state="online",
        last_telemetry_epoch=1000,
        last_status_epoch=1000,
        metrics=(),
    )
    values.update(overrides)
    return NodeObservation(**values)


def test_offline_rule_only_uses_an_explicit_offline_state():
    offline = observation(connection_state="offline")
    candidates = build_candidates([offline], now=1010, config=RuleConfig())
    assert [item.type for item in candidates] == [ALERT_NODE_OFFLINE]
    assert candidates[0].severity == SEVERITY_CRITICAL


def test_missing_sensor_does_not_make_a_node_offline():
    node = observation(connection_state="online")
    candidates = build_candidates([node], now=1010, config=RuleConfig())
    assert candidates == []


def test_stale_rule_uses_the_shared_threshold():
    node = observation(last_telemetry_epoch=1000)
    candidates = build_candidates([node], now=1060, config=RuleConfig())
    assert candidates == []
    candidates = build_candidates([node], now=1061, config=RuleConfig())
    assert [item.type for item in candidates] == [ALERT_STALE_DATA]
    assert candidates[0].evidence["time_since_last_data_s"] == 61


def test_reserved_nodes_never_raise_alerts():
    node = observation(deployment_status="reserved", connection_state="offline")
    assert build_candidates([node], now=2000, config=RuleConfig()) == []


def test_stale_evidence_lists_other_reporting_nodes():
    stale = observation(node_id="farm_a", last_telemetry_epoch=1000)
    fresh = observation(node_id="farm_b", last_telemetry_epoch=1100)
    candidates = build_candidates([stale, fresh], now=1110, config=RuleConfig())
    stale_alert = next(item for item in candidates if item.type == ALERT_STALE_DATA)
    assert stale_alert.evidence["reporting_nodes"] == ["farm_b"]


def test_low_reservoir_rule_requires_a_configured_threshold():
    level = MetricObservation(
        metric="dist_cm",
        value=10.0,
        raw=36.0,
        unit="%",
        raw_unit="cm",
        quality="valid",
        calibrated=True,
        calibration_id="cal-reservoir-reservoir_level-v1",
        age_seconds=1,
    )
    node = observation(node_id="reservoir", node_type="reservoir", metrics=(level,))

    assert build_candidates([node], now=1010, config=RuleConfig()) == []

    candidates = build_candidates(
        [node], now=1010, config=RuleConfig(low_reservoir_threshold_pct=15)
    )
    assert [item.type for item in candidates] == [ALERT_LOW_RESERVOIR]
    assert candidates[0].severity == SEVERITY_CRITICAL


def test_low_reservoir_ignores_an_uncalibrated_distance():
    level = MetricObservation(
        metric="dist_cm",
        value=36.0,
        raw=36.0,
        unit="cm",
        raw_unit="cm",
        quality="uncalibrated",
        calibrated=False,
        calibration_id=None,
        age_seconds=1,
    )
    node = observation(node_id="reservoir", node_type="reservoir", metrics=(level,))
    candidates = build_candidates(
        [node], now=1010, config=RuleConfig(low_reservoir_threshold_pct=15)
    )
    assert candidates == []


# =====================================
# ENGINE: NODE OFFLINE AND STALE
# =====================================


def test_offline_status_creates_and_resolves_an_alert(harness):
    harness.send("farm_a", "telemetry", farm_telemetry(seq=0))
    harness.send("farm_a", "status", status_payload("offline"))
    result = harness.run()

    assert [alert.type for alert in result.created] == [ALERT_NODE_OFFLINE]
    assert result.created[0].status == STATUS_ACTIVE

    harness.clock.advance(10)
    harness.send("farm_a", "status", status_payload("online"))
    result = harness.run()
    assert [alert.type for alert in result.resolved] == [ALERT_NODE_OFFLINE]


def test_stale_alert_appears_after_the_threshold_and_clears_with_new_data(harness):
    harness.send("farm_a", "telemetry", farm_telemetry(seq=0))
    assert harness.run().created == []

    harness.clock.advance(61)
    result = harness.run()
    stale = [alert for alert in result.created if alert.type == ALERT_STALE_DATA]
    assert len(stale) == 1
    assert stale[0].node_id == "farm_a"

    harness.clock.advance(5)
    harness.send("farm_a", "telemetry", farm_telemetry(seq=1))
    result = harness.run()
    assert [alert.type for alert in result.resolved] == [ALERT_STALE_DATA]


def test_reserved_farms_never_create_alerts(harness):
    harness.run()
    assert harness.open_alerts() == []


# =====================================
# ENGINE: SENSOR FAULTS (S-08 QUALITY)
# =====================================


def test_missing_sensor_creates_a_warning_sensor_fault(harness):
    harness.send(
        "farm_a", "telemetry", farm_telemetry(seq=0, soil_temp_c=None, err=[])
    )
    result = harness.run()
    faults = [alert for alert in result.created if alert.type == ALERT_SENSOR_FAULT]
    assert len(faults) == 1
    assert faults[0].metric == "soil_temp_c"
    assert faults[0].severity == SEVERITY_WARNING
    assert faults[0].evidence["quality"] == "missing"


def test_reported_sensor_error_is_critical(harness):
    harness.send(
        "farm_a", "telemetry", farm_telemetry(seq=0, err=["humidity_pct"])
    )
    result = harness.run()
    fault = next(alert for alert in result.created if alert.type == ALERT_SENSOR_FAULT)
    assert fault.severity == SEVERITY_CRITICAL
    assert fault.metric == "humidity_pct"
    assert fault.evidence["quality"] == "sensor_error"


def test_out_of_range_quality_becomes_a_sensor_fault():
    metric = MetricObservation(
        metric="dist_cm",
        value=10.0,
        raw=10.0,
        unit="cm",
        raw_unit="cm",
        quality="out_of_range",
        calibrated=False,
        calibration_id=None,
        age_seconds=1,
    )
    node = observation(node_id="reservoir", node_type="reservoir", metrics=(metric,))
    candidates = build_candidates([node], now=1010, config=RuleConfig())
    fault = next(item for item in candidates if item.type == ALERT_SENSOR_FAULT)
    assert fault.evidence["quality"] == "out_of_range"


def test_sensor_fault_resolves_when_a_valid_value_returns(harness):
    harness.send("farm_a", "telemetry", farm_telemetry(seq=0, soil_temp_c=None))
    assert harness.run().created
    harness.clock.advance(10)
    harness.send("farm_a", "telemetry", farm_telemetry(seq=1))
    result = harness.run()
    assert ALERT_SENSOR_FAULT in [alert.type for alert in result.resolved]


# =====================================
# ENGINE: STUCK SENSOR
# =====================================


def test_stuck_sensor_detected_when_a_peer_farm_changes(harness):
    for step in range(21):
        harness.send(
            "farm_a",
            "telemetry",
            farm_telemetry(seq=step, uptime_s=step * 30, soil_raw=2000),
        )
        harness.send(
            "farm_b",
            "telemetry",
            farm_telemetry(
                node_id="farm_b",
                seq=step,
                uptime_s=step * 30,
                soil_raw=2000 + step * 20,
            ),
        )
        harness.clock.advance(30)

    harness.clock.advance(-30)  # the last message defined "now"
    result = harness.run()
    stuck = [alert for alert in result.created if alert.type == ALERT_STUCK_SENSOR]
    assert len(stuck) == 1
    assert stuck[0].node_id == "farm_a"
    assert stuck[0].metric == "soil_raw"
    assert "suspected" in stuck[0].title.lower()
    assert stuck[0].evidence["peer_node_id"] == "farm_b"
    assert stuck[0].evidence["sample_count"] >= 6


def test_stuck_sensor_needs_enough_evidence(harness):
    for step in range(3):
        harness.send(
            "farm_a", "telemetry", farm_telemetry(seq=step, uptime_s=step * 10, soil_raw=2000)
        )
        harness.send(
            "farm_b",
            "telemetry",
            farm_telemetry(
                node_id="farm_b", seq=step, uptime_s=step * 10, soil_raw=2000 + step * 50
            ),
        )
        harness.clock.advance(10)
    harness.clock.advance(-10)
    assert current_stuck(harness) == []


def test_stuck_sensor_needs_a_comparable_peer(harness):
    for step in range(21):
        harness.send(
            "farm_a", "telemetry", farm_telemetry(seq=step, uptime_s=step * 30, soil_raw=2000)
        )
        harness.clock.advance(30)
    harness.clock.advance(-30)
    assert current_stuck(harness) == []


def test_a_changing_sensor_is_not_stuck(harness):
    for step in range(21):
        harness.send(
            "farm_a",
            "telemetry",
            farm_telemetry(seq=step, uptime_s=step * 30, soil_raw=2000 + step * 15),
        )
        harness.send(
            "farm_b",
            "telemetry",
            farm_telemetry(
                node_id="farm_b", seq=step, uptime_s=step * 30, soil_raw=2100 + step * 5
            ),
        )
        harness.clock.advance(30)
    harness.clock.advance(-30)
    assert current_stuck(harness) == []


# =====================================
# ENGINE: LOW RESERVOIR WITH HYSTERESIS
# =====================================


@pytest.fixture
def level_harness(db, calibrations) -> Harness:
    calibrations.create_revision(
        node_id=RESERVOIR_NODE_ID,
        sensor="reservoir_level",
        parameters=LEVEL,
        activate=True,
    )
    clock = ManualClock(T0)
    harness = Harness(db, clock)
    harness.ingest.calibrations = calibrations
    return harness


def test_low_reservoir_uses_the_pack_threshold_and_hysteresis(level_harness):
    harness = level_harness
    harness.send("reservoir", "telemetry", reservoir_telemetry(seq=0, dist_cm=36.0))
    created = harness.run().created
    low = [alert for alert in created if alert.type == ALERT_LOW_RESERVOIR]
    assert len(low) == 1
    assert low[0].evidence["level_pct"] == 12.5
    assert low[0].evidence["threshold_pct"] == 15.0
    assert low[0].evidence["recovery_pct"] == 20.0

    # 18.75 % is above the threshold but inside the recovery band: stay open.
    harness.clock.advance(10)
    harness.send("reservoir", "telemetry", reservoir_telemetry(seq=1, dist_cm=35.0))
    result = harness.run()
    assert result.resolved == []
    assert [alert.type for alert in harness.open_alerts()] == [ALERT_LOW_RESERVOIR]

    # 22.5 % is above the recovery boundary: resolve.
    harness.clock.advance(10)
    harness.send("reservoir", "telemetry", reservoir_telemetry(seq=2, dist_cm=34.4))
    result = harness.run()
    assert [alert.type for alert in result.resolved] == [ALERT_LOW_RESERVOIR]


def test_unconfigured_threshold_never_creates_a_low_reservoir_alert(db, calibrations):
    calibrations.create_revision(
        node_id=RESERVOIR_NODE_ID,
        sensor="reservoir_level",
        parameters=LEVEL,
        activate=True,
    )
    clock = ManualClock(T0)
    harness = Harness(db, clock, config=RuleConfig(low_reservoir_threshold_pct=None))
    harness.ingest.calibrations = calibrations
    harness.send("reservoir", "telemetry", reservoir_telemetry(seq=0, dist_cm=36.0))
    assert [alert.type for alert in harness.run().created] == []


# =====================================
# DEDUPE, ACKNOWLEDGE, RESOLVE, REAPPEAR
# =====================================


def test_a_persistent_condition_is_deduplicated(harness):
    harness.send("farm_a", "status", status_payload("offline"))
    first = harness.run()
    second = harness.run()
    harness.clock.advance(5)
    third = harness.run()

    assert len(first.created) == 1
    assert second.created == []
    assert third.created == []
    assert len(harness.open_alerts()) == 1


def test_acknowledging_does_not_resolve_the_condition(harness):
    harness.send("farm_a", "status", status_payload("offline"))
    alert = harness.run().created[0]

    harness.clock.advance(5)
    acknowledged = harness.service.acknowledge(alert.id, actor="operator")
    assert acknowledged.status == STATUS_ACKNOWLEDGED
    assert acknowledged.acknowledged_by == "operator"
    assert acknowledged.acknowledged_at is not None

    result = harness.run()
    assert result.created == []
    assert result.resolved == []
    still_open = harness.service.get(alert.id)
    assert still_open is not None
    assert still_open.status == STATUS_ACKNOWLEDGED

    harness.clock.advance(5)
    harness.send("farm_a", "status", status_payload("online"))
    result = harness.run()
    assert [item.id for item in result.resolved] == [alert.id]
    assert harness.service.get(alert.id).status == STATUS_RESOLVED


def test_reappearance_after_resolution_creates_a_new_episode(harness):
    harness.send("farm_a", "status", status_payload("offline"))
    first = harness.run().created[0]

    harness.clock.advance(5)
    harness.send("farm_a", "status", status_payload("online"))
    harness.run()

    harness.clock.advance(5)
    harness.send("farm_a", "status", status_payload("offline"))
    second = harness.run().created
    assert len(second) == 1
    assert second[0].id != first.id
    assert len(harness.service.list_alerts(alert_type=ALERT_NODE_OFFLINE)) == 2


def test_a_resolved_alert_cannot_be_acknowledged(harness):
    harness.send("farm_a", "status", status_payload("offline"))
    alert = harness.run().created[0]
    harness.clock.advance(5)
    harness.send("farm_a", "status", status_payload("online"))
    harness.run()

    with pytest.raises(ValueError):
        harness.service.acknowledge(alert.id)

    with pytest.raises(LookupError):
        harness.service.acknowledge("alert-missing")


def test_alert_state_survives_a_database_restart(tmp_path):
    path = tmp_path / "alerts-restart.db"
    first = Database(path)
    first.initialize()
    try:
        clock = ManualClock(T0)
        state = WorldState(clock=clock)
        service = AlertService(first, clock=clock)
        engine = AlertEngine(
            first, state, service, clock=clock, now_epoch=lambda: epoch(clock.now)
        )
        state.apply_status(StatusUpdate("farm_a", T0, "offline"))
        created = engine.run().created
        assert len(created) == 1
        alert_id = created[0].id
    finally:
        first.dispose()

    second = Database(path)
    second.initialize()
    try:
        service = AlertService(second, clock=ManualClock(T0))
        open_alerts = service.list_alerts(status="open")
        assert [alert.id for alert in open_alerts] == [alert_id]
    finally:
        second.dispose()


# =====================================
# UNAVAILABLE SOURCES
# =====================================


def test_unavailable_rules_never_generate_alerts(harness):
    sources = harness.service.sources()
    # S-14 supplies safety/kill-switch safety states; no safety source is
    # listed as unavailable any more.
    assert sources["unavailable"] == {}
    assert ALERT_SAFETY_RULE_TRIGGERED in sources["available"]
    assert "kill_switch_active" in sources["available"]
    assert harness.run().created == []


# =====================================
# 90-SECOND ACCEPTANCE PATH (TEST FIXTURE, NOT PHYSICAL HARDWARE)
# =====================================


def test_whole_node_loss_raises_stale_data_within_ninety_seconds(harness):
    harness.send("farm_a", "telemetry", farm_telemetry(seq=0))
    harness.clock.advance(90)
    result = harness.run()
    stale = [alert for alert in result.created if alert.type == ALERT_STALE_DATA]
    assert len(stale) == 1
    assert stale[0].node_id == "farm_a"
    assert stale[0].evidence["time_since_last_data_s"] == 90


def test_sensor_fault_while_node_stays_connected_raises_within_ninety_seconds(harness):
    harness.send(
        "farm_a",
        "telemetry",
        farm_telemetry(seq=0, soil_temp_c=None, err=["soil_temp_c"]),
    )
    harness.clock.advance(5)
    result = harness.run()

    faults = [alert for alert in result.created if alert.type == ALERT_SENSOR_FAULT]
    assert len(faults) == 1
    assert faults[0].node_id == "farm_a"
    assert faults[0].metric == "soil_temp_c"
    assert all(alert.type != ALERT_STALE_DATA for alert in result.created)

    node = harness.state.node("farm_a")
    assert node is not None
    assert node.connection_state == "online"
