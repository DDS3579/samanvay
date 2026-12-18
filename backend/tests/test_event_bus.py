"""Event manager and ingest event producer tests. No broker is used."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from datetime import UTC

import pytest

from backend.app.config import SUPPORTED_FARM_IDS
from backend.app.event_bus import EVENT_TYPES, EventEnvelope, EventManager
from backend.app.ingest import IngestService
from backend.app.models import CommandRecord
from backend.app.state import WorldState
from backend.tests.conftest import (
    T0,
    FakeWebSocket,
    ack_payload,
    encode,
    farm_telemetry,
    reservoir_telemetry,
    status_payload,
    topic,
)


def run(coro):
    return asyncio.run(coro)


async def eventually(predicate, timeout: float = 2.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition was not met in time")
        await asyncio.sleep(0.005)


class RecordingSink:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def publish(self, event, data) -> bool:
        self.events.append((event, dict(data)))
        return True

    def named(self, name: str) -> list[dict]:
        return [data for event, data in self.events if event == name]


def make_ingest(db, sink=None, *, reserved=()) -> IngestService:
    return IngestService(
        db,
        clock=lambda: T0,
        events=sink,
        reserved_node_ids=reserved,
    )


def send(ingest: IngestService, node_id: str, kind: str, payload):
    return ingest.handle_message(topic(node_id, kind), encode(payload))


# =====================================
# ENVELOPE
# =====================================


def test_snapshot_envelope_has_documented_fields():
    async def scenario():
        manager = EventManager(WorldState(), clock=lambda: 1000.0)
        await manager.start()
        try:
            ws = FakeWebSocket()
            await manager.connect(ws)
            await eventually(lambda: ws.sent)
            envelope = ws.sent[0]
            assert set(envelope) == {"event_id", "event", "timestamp", "data"}
            assert envelope["event"] == "state_update"
            assert isinstance(envelope["event_id"], int)
            assert envelope["timestamp"] == 1000.0
            assert envelope["data"]["deployment"]["farm_capacity"] == 4
            assert isinstance(json.dumps(envelope), str)
        finally:
            await manager.stop()

    run(scenario())


def test_event_ids_increase_monotonically():
    async def scenario():
        manager = EventManager(WorldState(), clock=lambda: 1000.0)
        await manager.start()
        try:
            ws = FakeWebSocket()
            await manager.connect(ws)
            await eventually(lambda: len(ws.sent) == 1)
            for value in range(5):
                manager.publish("alert", {"index": value})
            await eventually(lambda: len(ws.sent) == 6)
            ids = [item["event_id"] for item in ws.sent]
            assert ids == sorted(ids)
            assert len(set(ids)) == len(ids)
        finally:
            await manager.stop()

    run(scenario())


def test_timestamps_are_valid_epoch_seconds():
    async def scenario():
        manager = EventManager(WorldState())
        await manager.start()
        try:
            ws = FakeWebSocket()
            await manager.connect(ws)
            await eventually(lambda: ws.sent)
            stamp = ws.sent[0]["timestamp"]
            assert isinstance(stamp, float)
            assert abs(stamp - time.time()) < 30
        finally:
            await manager.stop()

    run(scenario())


def test_unsupported_event_name_is_rejected():
    async def scenario():
        manager = EventManager(WorldState())
        await manager.start()
        try:
            ws = FakeWebSocket()
            await manager.connect(ws)
            await eventually(lambda: len(ws.sent) == 1)
            assert manager.publish("telemetry", {"fake": True}) is False
            assert manager.publish("", {}) is False
            manager.publish("alert", {"real": True})
            await eventually(lambda: len(ws.sent) == 2)
            assert ws.sent[-1]["event"] == "alert"
        finally:
            await manager.stop()

    run(scenario())


@pytest.mark.parametrize("event", sorted(EVENT_TYPES))
def test_all_documented_event_types_are_accepted(event):
    async def scenario():
        manager = EventManager(WorldState())
        await manager.start()
        try:
            ws = FakeWebSocket()
            await manager.connect(ws)
            assert manager.publish(event, {"ok": True}) is True
            await eventually(lambda: len(ws.sent) == 2)
            assert ws.sent[-1]["event"] == event
        finally:
            await manager.stop()

    run(scenario())


def test_event_type_count_is_exact():
    assert EVENT_TYPES == {
        "state_update",
        "reading",
        "decision",
        "command",
        "ack",
        "command_update",
        "advice_new",
        "advice_update",
        "alert",
        "alert_update",
        "urgency_update",
        "allocation_preview",
        "node_status",
        "mode_change",
        "pack_change",
        "bench_progress",
        "sim_state",
        "sim_started",
        "sim_paused",
        "sim_resumed",
        "sim_stopped",
        "sim_fault",
        "sim_reset",
        "safety_result",
        "safety_alert",
        "control_mode_changed",
        "drought_mode_changed",
        "reservoir_forecast_update",
        "weather_update",
        "kill_switch_activated",
        "kill_switch_released",
        "kill_switch_stop_update",
    }


def test_envelope_model_serializes():
    envelope = EventEnvelope(event_id=1, event="reading", timestamp=1.5, data={"a": 1})
    payload = envelope.model_dump_json()
    assert payload == '{"event_id":1,"event":"reading","timestamp":1.5,"data":{"a":1}}'


# =====================================
# CLIENTS
# =====================================


def test_multiple_clients_register():
    async def scenario():
        manager = EventManager(WorldState())
        await manager.start()
        try:
            sockets = [FakeWebSocket() for _ in range(4)]
            for ws in sockets:
                await manager.connect(ws)
            assert manager.client_count == 4
            assert all(ws.accepted for ws in sockets)
        finally:
            await manager.stop()

    run(scenario())


def test_one_event_reaches_every_client():
    async def scenario():
        manager = EventManager(WorldState())
        await manager.start()
        try:
            sockets = [FakeWebSocket() for _ in range(3)]
            for ws in sockets:
                await manager.connect(ws)
            await eventually(lambda: all(len(ws.sent) == 1 for ws in sockets))
            manager.publish("alert", {"water": "low"})
            await eventually(lambda: all(len(ws.sent) == 2 for ws in sockets))
            for ws in sockets:
                assert ws.sent[-1]["data"] == {"water": "low"}
            ids = {ws.sent[-1]["event_id"] for ws in sockets}
            assert len(ids) == 1
        finally:
            await manager.stop()

    run(scenario())


def test_event_order_is_preserved_per_client():
    async def scenario():
        manager = EventManager(WorldState(), queue_size=50)
        await manager.start()
        try:
            ws = FakeWebSocket()
            await manager.connect(ws)
            await eventually(lambda: len(ws.sent) == 1)
            for index in range(20):
                manager.publish("bench_progress", {"index": index})
            await eventually(lambda: len(ws.sent) == 21)
            received = [item["data"]["index"] for item in ws.sent[1:]]
            assert received == list(range(20))
        finally:
            await manager.stop()

    run(scenario())


def test_disconnect_removes_client():
    async def scenario():
        manager = EventManager(WorldState())
        await manager.start()
        try:
            ws = FakeWebSocket()
            client = await manager.connect(ws)
            assert manager.client_count == 1
            await manager.disconnect(client)
            assert manager.client_count == 0
            await manager.disconnect(client)  # idempotent
            assert manager.client_count == 0
        finally:
            await manager.stop()

    run(scenario())


def test_connection_count_is_accurate():
    async def scenario():
        manager = EventManager(WorldState())
        await manager.start()
        try:
            first = await manager.connect(FakeWebSocket())
            second = await manager.connect(FakeWebSocket())
            assert manager.client_count == 2
            await manager.disconnect(first)
            assert manager.client_count == 1
            await manager.disconnect(second)
            assert manager.client_count == 0
        finally:
            await manager.stop()

    run(scenario())


def test_slow_client_does_not_block_healthy_client():
    async def scenario():
        gate = asyncio.Event()
        manager = EventManager(WorldState(), queue_size=100)
        await manager.start()
        try:
            slow = FakeWebSocket(gate=gate)
            fast = FakeWebSocket()
            await manager.connect(slow)
            await manager.connect(fast)
            for index in range(5):
                manager.publish("reading", {"index": index})
            await eventually(lambda: len(fast.sent) == 6)
            assert [item["data"]["index"] for item in fast.sent[1:]] == list(range(5))
            assert len(slow.sent) == 0
        finally:
            gate.set()
            await manager.stop()

    run(scenario())


def test_queue_overflow_removes_slow_client():
    async def scenario():
        gate = asyncio.Event()
        manager = EventManager(WorldState(), queue_size=2)
        await manager.start()
        try:
            slow = FakeWebSocket(gate=gate)
            await manager.connect(slow)
            for index in range(10):
                manager.publish("reading", {"index": index})
            await eventually(lambda: manager.client_count == 0)
            await eventually(lambda: slow.closed)
            assert slow.close_code == 1013
        finally:
            gate.set()
            await manager.stop()

    run(scenario())


def test_payload_is_copied_and_detached():
    async def scenario():
        manager = EventManager(WorldState())
        await manager.start()
        try:
            ws = FakeWebSocket()
            await manager.connect(ws)
            payload = {"metric": "soil_raw", "value": 2310}
            manager.publish("reading", payload)
            payload["value"] = 0
            await eventually(lambda: len(ws.sent) == 2)
            assert ws.sent[-1]["data"]["value"] == 2310
            assert isinstance(ws.sent[-1]["data"], dict)
        finally:
            await manager.stop()

    run(scenario())


# =====================================
# STATE BROADCASTER
# =====================================


def test_default_state_interval_is_two_seconds(world_state):
    assert EventManager(world_state).state_interval_s == 2.0


def test_state_broadcaster_emits_periodically():
    async def scenario():
        manager = EventManager(WorldState(), state_interval_s=0.05)
        await manager.start()
        try:
            ws = FakeWebSocket()
            await manager.connect(ws)
            await eventually(lambda: len(ws.sent) >= 3)
            updates = [item for item in ws.sent if item["event"] == "state_update"]
            assert len(updates) >= 3
            stamps = [item["timestamp"] for item in updates]
            assert stamps == sorted(stamps)
            assert updates[-1]["data"]["deployment"]["active_farm_ids"] == ["farm_a", "farm_b"]
        finally:
            await manager.stop()

    run(scenario())


def test_state_broadcaster_stops_on_shutdown():
    async def scenario():
        manager = EventManager(WorldState(), state_interval_s=0.05)
        await manager.start()
        ws = FakeWebSocket()
        await manager.connect(ws)
        await eventually(lambda: len(ws.sent) >= 2)
        await manager.stop()
        count = len(ws.sent)
        await asyncio.sleep(0.15)
        assert len(ws.sent) == count
        assert manager._state_task is None
        assert manager.running is False
        assert manager.client_count == 0

    run(scenario())


def test_state_broadcaster_is_not_duplicated():
    async def scenario():
        manager = EventManager(WorldState(), state_interval_s=5.0)
        await manager.start()
        task = manager._state_task
        await manager.start()
        assert manager._state_task is task
        await manager.stop()

    run(scenario())


# =====================================
# CROSS-THREAD DELIVERY
# =====================================


def test_publish_is_safe_from_another_thread():
    async def scenario():
        manager = EventManager(WorldState())
        await manager.start()
        try:
            ws = FakeWebSocket()
            await manager.connect(ws)

            def worker():
                for index in range(5):
                    manager.publish("alert", {"thread_index": index})

            thread = threading.Thread(target=worker)
            thread.start()
            thread.join(timeout=2)
            await eventually(lambda: len(ws.sent) == 6)
            assert [item["data"]["thread_index"] for item in ws.sent[1:]] == list(range(5))
        finally:
            await manager.stop()

    run(scenario())


def test_publish_after_shutdown_is_dropped():
    async def scenario():
        manager = EventManager(WorldState())
        await manager.start()
        await manager.stop()
        assert manager.publish("alert", {"late": True}) is False

    run(scenario())


# =====================================
# INGEST PRODUCERS
# =====================================


def test_accepted_telemetry_emits_reading_events(db):
    sink = RecordingSink()
    ingest = make_ingest(db, sink)
    assert send(ingest, "farm_a", "telemetry", farm_telemetry(seq=0)).accepted is True

    readings = sink.named("reading")
    assert len(readings) == 4
    soil = next(item for item in readings if item["metric"] == "soil_raw")
    assert soil == {
        "node_id": "farm_a",
        "metric": "soil_raw",
        "value": 2310,
        "unit": "adc",
        "quality": "uncalibrated",
        "raw": 2310,
        "calibrated": False,
        "calibration_id": None,
        "calibration_version": None,
        "quality_reason": "no_active_calibration",
    }


def test_reservoir_telemetry_emits_three_readings(db):
    sink = RecordingSink()
    ingest = make_ingest(db, sink)
    send(ingest, "reservoir", "telemetry", reservoir_telemetry())
    assert {item["metric"] for item in sink.named("reading")} == {
        "dist_cm",
        "lux",
        "rain_raw",
    }


def test_missing_metric_is_labelled_missing(db):
    sink = RecordingSink()
    ingest = make_ingest(db, sink)
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=0, soil_temp_c=None))
    missing = next(item for item in sink.named("reading") if item["metric"] == "soil_temp_c")
    assert missing["value"] is None
    assert missing["quality"] == "missing"


def test_rejected_telemetry_emits_no_events(db):
    sink = RecordingSink()
    ingest = make_ingest(db, sink)
    assert send(ingest, "farm_a", "telemetry", farm_telemetry(v=2)).accepted is False
    assert sink.events == []
    assert ingest.handle_message(topic("farm_a", "telemetry"), b"{bad") is not None
    assert sink.events == []


def test_duplicate_sequence_emits_no_reading_event(db):
    sink = RecordingSink()
    ingest = make_ingest(db, sink)
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=3))
    before = len(sink.events)
    result = send(ingest, "farm_a", "telemetry", farm_telemetry(seq=3))
    assert result.accepted is False
    assert len(sink.events) == before


def test_status_transition_emits_node_status(db):
    sink = RecordingSink()
    ingest = make_ingest(db, sink)
    send(ingest, "farm_a", "status", status_payload("online"))
    send(ingest, "farm_a", "status", status_payload("offline"))

    events = sink.named("node_status")
    assert [item["state"] for item in events] == ["online", "offline"]
    assert events[-1]["node_id"] == "farm_a"
    assert events[-1]["last_seen"] == T0.replace(tzinfo=UTC).timestamp()


def test_repeated_status_emits_no_duplicate(db):
    sink = RecordingSink()
    ingest = make_ingest(db, sink)
    send(ingest, "farm_a", "status", status_payload("online"))
    send(ingest, "farm_a", "status", status_payload("online"))
    assert len(sink.named("node_status")) == 1


def test_reserved_node_is_never_reported_offline(db):
    sink = RecordingSink()
    ingest = make_ingest(db, sink, reserved=("farm_c", "farm_d"))
    send(ingest, "farm_c", "status", status_payload("offline"))
    assert sink.named("node_status") == []


def test_ack_emits_event(db):
    sink = RecordingSink()
    ingest = make_ingest(db, sink)
    with db.session() as session:
        session.add(
            CommandRecord(
                cmd_id="c-9",
                ts=T0,
                node_id="farm_a",
                actuator="pump",
                command="on",
                duration_s=10,
                state="pending",
            )
        )
    result = send(ingest, "farm_a", "ack", ack_payload(cmd_id="c-9", state="started"))
    assert result.accepted is True

    events = sink.named("ack")
    assert len(events) == 1
    assert events[0] == {
        "cmd_id": "c-9",
        "node_id": "farm_a",
        "state": "started",
        "pump_on": True,
    }


def test_rejected_ack_emits_reason(db):
    sink = RecordingSink()
    ingest = make_ingest(db, sink)
    with db.session() as session:
        session.add(
            CommandRecord(
                cmd_id="c-bad",
                ts=T0,
                node_id="farm_a",
                actuator="pump",
                command="on",
                duration_s=90,
                state="pending",
            )
        )
    payload = ack_payload(cmd_id="c-bad", state="rejected", reason="max_duration")
    send(ingest, "farm_a", "ack", payload)
    assert sink.named("ack")[0]["reason"] == "max_duration"


def test_unknown_ack_emits_no_event(db):
    sink = RecordingSink()
    ingest = make_ingest(db, sink)
    result = send(ingest, "farm_a", "ack", ack_payload(cmd_id="c-missing"))
    assert result.accepted is False
    assert sink.named("ack") == []


def test_all_supported_nodes_can_emit_readings(db):
    sink = RecordingSink()
    ingest = make_ingest(db, sink, reserved=("farm_c", "farm_d"))
    for index, farm_id in enumerate(SUPPORTED_FARM_IDS):
        payload = farm_telemetry(node_id=farm_id, seq=index)
        send(ingest, farm_id, "telemetry", payload)
    assert {item["node_id"] for item in sink.named("reading")} == set(SUPPORTED_FARM_IDS)
