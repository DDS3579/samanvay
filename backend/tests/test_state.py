"""World state tests: registry, updates, hydration and concurrency."""

from __future__ import annotations

import threading
import time
from datetime import UTC, timedelta

from backend.app.config import SUPPORTED_FARM_IDS
from backend.app.ingest import (
    IngestService,
    MetricValue,
    StatusUpdate,
    TelemetryUpdate,
)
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

NODES = [*SUPPORTED_FARM_IDS, "reservoir"]


def epoch(value) -> int:
    return int(value.replace(tzinfo=UTC).timestamp())


def send(ingest: IngestService, node_id: str, kind: str, payload):
    return ingest.handle_message(topic(node_id, kind), encode(payload))


def node(state: WorldState, node_id: str):
    snapshot = state.node(node_id)
    assert snapshot is not None
    return snapshot


def metrics(state: WorldState, node_id: str) -> dict:
    snapshot = state.snapshot()
    if node_id == "reservoir":
        return {item.metric: item for item in snapshot.reservoir.metrics}
    for farm in snapshot.farms:
        if farm.node_id == node_id:
            return {item.metric: item for item in farm.metrics}
    raise AssertionError(node_id)


# =====================================
# REGISTRY
# =====================================


def test_world_state_initializes_with_the_full_registry(world_state):
    assert [node(world_state, nid).node_id for nid in NODES] == NODES
    assert world_state.farm_capacity == 4


def test_two_farms_are_active_by_default(world_state):
    assert world_state.active_farm_ids == ("farm_a", "farm_b")
    snapshot = world_state.snapshot()
    assert snapshot.deployment.active_farm_ids == ["farm_a", "farm_b"]


def test_farm_c_and_d_remain_reserved(world_state):
    assert world_state.reserved_farm_ids == ("farm_c", "farm_d")
    for farm_id in ("farm_c", "farm_d"):
        snapshot = node(world_state, farm_id)
        assert snapshot.deployment_status == "reserved"
        assert snapshot.connection_state == "unknown"


def test_reservoir_is_a_separate_active_resource(world_state):
    reservoir = world_state.snapshot().reservoir
    assert reservoir is not None
    assert reservoir.node_id == "reservoir"
    assert reservoir.node_type == "reservoir"
    assert reservoir.deployment_status == "active"


def test_active_node_without_messages_is_unknown_not_offline(world_state):
    snapshot = node(world_state, "farm_a")
    assert snapshot.connection_state == "unknown"
    assert snapshot.deployment_status == "active"
    assert snapshot.last_seen is None


# =====================================
# TELEMETRY UPDATES
# =====================================


def test_valid_telemetry_updates_latest_state(state_ingest):
    assert send(state_ingest, "farm_a", "telemetry", farm_telemetry()).accepted is True
    snapshot = node(state_ingest.state, "farm_a")
    assert snapshot.connection_state == "online"
    assert snapshot.last_seen == epoch(T0)
    assert snapshot.firmware_version == "1.0.0"
    assert snapshot.rssi == -61
    assert snapshot.last_seq == 0
    assert snapshot.metric_count == 4


def test_all_farm_metrics_are_stored(state_ingest):
    send(state_ingest, "farm_a", "telemetry", farm_telemetry())
    stored = metrics(state_ingest.state, "farm_a")
    assert set(stored) == {"soil_raw", "soil_temp_c", "air_temp_c", "humidity_pct"}
    assert stored["soil_raw"].value == 2310
    assert stored["soil_raw"].unit == "adc"
    assert stored["humidity_pct"].unit == "%"


def test_reservoir_metrics_are_stored(state_ingest):
    send(state_ingest, "reservoir", "telemetry", reservoir_telemetry())
    stored = metrics(state_ingest.state, "reservoir")
    assert set(stored) == {"dist_cm", "lux", "rain_raw"}
    assert stored["dist_cm"].value == 42.7
    assert stored["lux"].unit == "lux"


def test_newer_reading_replaces_older_reading(db):
    clock = ManualClock(T0)
    state = WorldState(clock=clock)
    ingest = IngestService(db, clock=clock, state=state)

    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=0, soil_raw=2000))
    clock.advance(10)
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=1, soil_raw=2100))

    stored = metrics(state, "farm_a")["soil_raw"]
    assert stored.value == 2100
    assert stored.received_at == epoch(T0 + timedelta(seconds=10))


def test_older_updates_cannot_overwrite_newer_state():
    clock = ManualClock(T0)
    state = WorldState(clock=clock)
    newer = TelemetryUpdate(
        node_id="farm_a",
        received_at=T0,
        seq=5,
        uptime_s=50,
        fw="1.0.0",
        rssi=-50,
        metrics=(MetricValue("soil_raw", 2000, "adc", "raw"),),
    )
    older = TelemetryUpdate(
        node_id="farm_a",
        received_at=T0 - timedelta(seconds=30),
        seq=4,
        uptime_s=40,
        fw="0.9.0",
        rssi=-40,
        metrics=(MetricValue("soil_raw", 1111, "adc", "raw"),),
    )
    state.apply_telemetry(newer)
    state.apply_telemetry(older)
    stored = metrics(state, "farm_a")["soil_raw"]
    assert stored.value == 2000
    assert node(state, "farm_a").firmware_version == "1.0.0"


def test_duplicate_sequence_does_not_change_state(state_ingest):
    send(state_ingest, "farm_a", "telemetry", farm_telemetry(seq=3, soil_raw=2000))
    before = metrics(state_ingest.state, "farm_a")["soil_raw"]
    result = send(state_ingest, "farm_a", "telemetry", farm_telemetry(seq=3, soil_raw=1500))
    after = metrics(state_ingest.state, "farm_a")["soil_raw"]
    assert result.accepted is False
    assert result.reason == "duplicate_sequence"
    assert after.value == before.value == 2000


def test_invalid_telemetry_never_updates_state(state_ingest):
    result = send(state_ingest, "farm_a", "telemetry", farm_telemetry(soil_raw=99999))
    assert result.accepted is False
    snapshot = node(state_ingest.state, "farm_a")
    assert snapshot.connection_state == "unknown"
    assert snapshot.last_seen is None
    assert snapshot.metric_count == 0


def test_measurement_age_is_calculated(db):
    clock = ManualClock(T0)
    state = WorldState(clock=clock)
    ingest = IngestService(db, clock=clock, state=state)
    send(ingest, "farm_a", "telemetry", farm_telemetry())
    clock.advance(45)

    stored = metrics(state, "farm_a")["soil_raw"]
    assert stored.age_seconds == 45.0
    assert node(state, "farm_a").seconds_since_last_seen == 45.0


def test_missing_sensor_values_are_unavailable_not_zero(state_ingest):
    payload = farm_telemetry(soil_temp_c=None, err=["soil_temp_c"])
    send(state_ingest, "farm_a", "telemetry", payload)
    stored = metrics(state_ingest.state, "farm_a")["soil_temp_c"]
    assert stored.value is None
    assert stored.quality == "missing"
    assert stored.calibrated is False


def test_raw_values_are_not_presented_as_calibrated(state_ingest):
    send(state_ingest, "farm_a", "telemetry", farm_telemetry())
    stored = metrics(state_ingest.state, "farm_a")
    assert all(item.calibrated is False for item in stored.values())
    assert stored["soil_raw"].value == stored["soil_raw"].raw == 2310


def test_reserved_farms_never_acquire_readings(world_state, db):
    snapshot = world_state.snapshot()
    by_id = {farm.node_id: farm for farm in snapshot.farms}
    for farm_id in ("farm_c", "farm_d"):
        assert by_id[farm_id].metrics == []
        assert by_id[farm_id].firmware_version is None
        assert by_id[farm_id].last_seen is None


def test_status_message_sets_connectivity(state_ingest):
    send(state_ingest, "farm_b", "status", status_payload("online"))
    assert node(state_ingest.state, "farm_b").connection_state == "online"

    clock = ManualClock(T0)
    state = world_state_with_clock(clock)
    state.apply_status(
        StatusUpdate("farm_b", T0, "offline")
    )
    assert node(state, "farm_b").connection_state == "offline"


def world_state_with_clock(clock: ManualClock) -> WorldState:
    return WorldState(clock=clock)


# =====================================
# HYDRATION
# =====================================


def test_hydration_restores_persisted_measurements(ingest, db):
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=4, soil_raw=2200))
    send(ingest, "reservoir", "telemetry", reservoir_telemetry(seq=9))

    state = WorldState(clock=ManualClock(T0))
    state.hydrate(db)

    stored = metrics(state, "farm_a")
    assert stored["soil_raw"].value == 2200
    assert set(stored) == {"soil_raw", "soil_temp_c", "air_temp_c", "humidity_pct"}
    assert set(metrics(state, "reservoir")) == {"dist_cm", "lux", "rain_raw"}


def test_hydration_preserves_timestamp_age(ingest, db):
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=2))
    clock = ManualClock(T0)
    clock.advance(120)

    state = WorldState(clock=clock)
    state.hydrate(db)

    stored = metrics(state, "farm_a")["soil_raw"]
    assert stored.received_at == epoch(T0)
    assert stored.age_seconds == 120.0
    assert node(state, "farm_a").seconds_since_last_seen == 120.0


def test_hydration_restores_node_metadata(ingest, db):
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=7, uptime_s=70, rssi=-55))
    state = WorldState(clock=ManualClock(T0))
    state.hydrate(db)

    snapshot = node(state, "farm_a")
    assert snapshot.connection_state == "online"
    assert snapshot.firmware_version == "1.0.0"
    assert snapshot.rssi == -55
    assert snapshot.last_seq == 7
    assert snapshot.uptime_s == 70


def test_hydration_does_not_invent_missing_readings(ingest, db):
    send(ingest, "farm_a", "telemetry", farm_telemetry())
    state = WorldState(clock=ManualClock(T0))
    state.hydrate(db)

    assert metrics(state, "farm_b") == {}
    assert node(state, "farm_b").connection_state == "unknown"


def test_hydration_survives_an_unavailable_database():
    class BrokenDatabase:
        def session(self):
            raise RuntimeError("database unavailable")

    state = WorldState(clock=ManualClock(T0))
    state.hydrate(BrokenDatabase())

    assert node(state, "farm_a").connection_state == "unknown"
    assert state.snapshot().database.connected is False


# =====================================
# CONCURRENCY
# =====================================


def test_concurrent_reads_and_writes_stay_consistent():
    state = WorldState(clock=lambda: T0)
    errors: list[BaseException] = []
    stop = threading.Event()

    def writer(offset: int) -> None:
        try:
            for step in range(60):
                state.apply_telemetry(
                    TelemetryUpdate(
                        node_id="farm_a",
                        received_at=T0 + timedelta(seconds=offset * 100 + step),
                        seq=offset * 100 + step,
                        uptime_s=offset * 100 + step,
                        fw="1.0.0",
                        rssi=-60,
                        metrics=(MetricValue("soil_raw", 1000 + step, "adc", "raw"),),
                    )
                )
                time.sleep(0)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def reader() -> None:
        try:
            while not stop.is_set():
                snapshot = state.snapshot()
                assert len(snapshot.farms) == 4
                assert snapshot.reservoir is not None
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    readers = [threading.Thread(target=reader) for _ in range(3)]
    writers = [threading.Thread(target=writer, args=(index,)) for index in range(4)]
    for thread in readers:
        thread.start()
    for thread in writers:
        thread.start()
    for thread in writers:
        thread.join()
    stop.set()
    for thread in readers:
        thread.join()

    assert errors == []
    final = metrics(state, "farm_a")["soil_raw"]
    assert final.value is not None
    assert 1000 <= final.value <= 1059


def test_snapshot_data_is_detached_from_internal_state(state_ingest):
    send(state_ingest, "farm_a", "telemetry", farm_telemetry())
    first = state_ingest.state.snapshot()
    first.farms[0].metrics.clear()
    second = state_ingest.state.snapshot()
    assert len(second.farms[0].metrics) == 4
