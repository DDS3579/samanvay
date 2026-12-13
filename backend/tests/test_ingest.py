"""Ingest pipeline tests: validation, sequences, persistence and status."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from backend.app.ingest import IngestService
from backend.app.models import CommandRecord, NodeStatusRecord, Reading
from backend.app.schemas import AcknowledgementMessage
from backend.tests.conftest import (
    T0,
    ack_payload,
    encode,
    farm_telemetry,
    reservoir_telemetry,
    status_payload,
    topic,
)


def send(ingest: IngestService, node_id: str, kind: str, payload):
    return ingest.handle_message(topic(node_id, kind), encode(payload))


def get_readings(db, node_id: str) -> list[Reading]:
    with db.session() as session:
        return list(
            session.scalars(
                select(Reading).where(Reading.node_id == node_id).order_by(Reading.id)
            )
        )


def get_status(db, node_id: str) -> NodeStatusRecord | None:
    with db.session() as session:
        return session.get(NodeStatusRecord, node_id)


def add_command(db, **overrides):
    values = {
        "cmd_id": "c-1",
        "ts": T0,
        "node_id": "farm_a",
        "actuator": "pump",
        "command": "on",
        "duration_s": 30,
        "source": "manual",
        "cycle_id": None,
        "state": "pending",
    }
    values.update(overrides)
    with db.session() as session:
        session.add(CommandRecord(**values))
    return values


# =====================================
# VALIDATION
# =====================================


def test_valid_farm_a_telemetry_accepted(ingest):
    result = send(ingest, "farm_a", "telemetry", farm_telemetry())
    assert result.accepted is True
    assert result.node_id == "farm_a"
    assert result.kind == "telemetry"


def test_valid_farm_b_telemetry_accepted(ingest):
    result = send(ingest, "farm_b", "telemetry", farm_telemetry(node_id="farm_b"))
    assert result.accepted is True


def test_valid_reservoir_telemetry_accepted(ingest):
    result = send(ingest, "reservoir", "telemetry", reservoir_telemetry())
    assert result.accepted is True


def test_wrong_node_id_is_rejected(ingest, db):
    result = send(ingest, "farm_a", "telemetry", farm_telemetry(node_id="farm_b"))
    assert result.accepted is False
    assert result.reason == "node_mismatch"
    assert get_readings(db, "farm_a") == []


def test_unknown_node_is_rejected(ingest, db):
    payload = farm_telemetry(node_id="farm_z")
    result = ingest.handle_message(topic("farm_z", "telemetry"), encode(payload))
    assert result.accepted is False
    assert result.reason == "unknown_node"
    assert get_status(db, "farm_z") is None


def test_invalid_json_is_rejected(ingest):
    result = ingest.handle_message(topic("farm_a", "telemetry"), b"{not json")
    assert result.accepted is False
    assert result.reason == "invalid_json"


def test_wrong_contract_version_is_rejected(ingest, db):
    result = send(ingest, "farm_a", "telemetry", farm_telemetry(v=2))
    assert result.accepted is False
    assert result.reason == "invalid_payload"
    assert get_readings(db, "farm_a") == []


def test_out_of_range_values_are_rejected(ingest, db):
    result = send(ingest, "farm_a", "telemetry", farm_telemetry(soil_raw=99999))
    assert result.accepted is False
    assert result.reason == "invalid_payload"
    assert get_status(db, "farm_a") is None


def test_null_sensor_values_are_stored_as_missing(ingest, db):
    payload = farm_telemetry(soil_temp_c=None, err=["soil_temp_c"])
    assert send(ingest, "farm_a", "telemetry", payload).accepted is True

    rows = {row.metric: row for row in get_readings(db, "farm_a")}
    missing = rows["soil_temp_c"]
    assert missing.raw is None
    assert missing.value is None
    assert missing.quality == "missing"
    assert rows["soil_raw"].quality == "uncalibrated"


# =====================================
# SEQUENCE HANDLING
# =====================================


def test_first_message_is_accepted(ingest):
    assert send(ingest, "farm_a", "telemetry", farm_telemetry(seq=0)).accepted is True


def test_normal_next_sequence_is_accepted(ingest, db):
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=0, uptime_s=0))
    result = send(ingest, "farm_a", "telemetry", farm_telemetry(seq=1, uptime_s=10))
    assert result.accepted is True
    assert get_status(db, "farm_a").last_seq == 1


def test_sequence_gap_is_detected_and_accepted(ingest, db):
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=0, uptime_s=0))
    result = send(ingest, "farm_a", "telemetry", farm_telemetry(seq=5, uptime_s=50))
    assert result.accepted is True
    assert get_status(db, "farm_a").last_seq == 5


def test_exact_duplicate_is_rejected(ingest, db):
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=3, uptime_s=30))
    result = send(ingest, "farm_a", "telemetry", farm_telemetry(seq=3, uptime_s=40))
    assert result.accepted is False
    assert result.reason == "duplicate_sequence"
    assert len(get_readings(db, "farm_a")) == 4


def test_lower_sequence_without_reboot_is_rejected(ingest, db):
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=10, uptime_s=100))
    result = send(ingest, "farm_a", "telemetry", farm_telemetry(seq=8, uptime_s=120))
    assert result.accepted is False
    assert result.reason == "out_of_order"
    assert get_status(db, "farm_a").last_seq == 10


def test_sequence_reset_with_uptime_reset_is_reboot(ingest, db):
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=10, uptime_s=1000))
    result = send(ingest, "farm_a", "telemetry", farm_telemetry(seq=0, uptime_s=5))
    assert result.accepted is True
    assert result.note == "reboot"
    assert get_status(db, "farm_a").last_seq == 0
    assert get_status(db, "farm_a").last_uptime_s == 5


def test_farm_sequences_are_independent(ingest, db):
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=100, uptime_s=1000))
    result = send(ingest, "farm_b", "telemetry", farm_telemetry(node_id="farm_b", seq=0))
    assert result.accepted is True
    assert get_status(db, "farm_a").last_seq == 100
    assert get_status(db, "farm_b").last_seq == 0


# =====================================
# DATABASE
# =====================================


def test_farm_metrics_persist_correctly(ingest, db):
    send(ingest, "farm_a", "telemetry", farm_telemetry())
    rows = {row.metric: row for row in get_readings(db, "farm_a")}
    assert set(rows) == {"soil_raw", "soil_temp_c", "air_temp_c", "humidity_pct"}
    assert rows["soil_raw"].raw == 2310
    assert rows["soil_raw"].value == 2310
    assert rows["soil_raw"].unit == "adc"
    assert rows["soil_temp_c"].unit == "C"
    assert rows["humidity_pct"].unit == "%"
    assert rows["soil_raw"].quality == "uncalibrated"
    assert rows["soil_raw"].calibrated is False
    assert all(
        row.quality == "valid"
        for metric, row in rows.items()
        if metric != "soil_raw"
    )
    assert "pump_on" not in rows


def test_reservoir_metrics_persist_correctly(ingest, db):
    send(ingest, "reservoir", "telemetry", reservoir_telemetry())
    rows = {row.metric: row for row in get_readings(db, "reservoir")}
    assert set(rows) == {"dist_cm", "lux", "rain_raw"}
    assert rows["dist_cm"].unit == "cm"
    assert rows["lux"].unit == "lux"
    assert rows["rain_raw"].unit == "adc"


def test_receipt_timestamps_come_from_the_backend(ingest, db):
    send(ingest, "farm_a", "telemetry", farm_telemetry())
    assert all(row.ts == T0 for row in get_readings(db, "farm_a"))


def test_node_status_is_updated_from_telemetry(ingest, db):
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=7, uptime_s=70, rssi=-55))
    status = get_status(db, "farm_a")
    assert status.state == "online"
    assert status.last_seen == T0
    assert status.fw == "1.0.0"
    assert status.rssi == -55
    assert status.last_seq == 7
    assert status.last_uptime_s == 70


def test_online_status_is_persisted(ingest, db):
    result = send(ingest, "farm_a", "status", status_payload("online"))
    assert result.accepted is True
    status = get_status(db, "farm_a")
    assert status.state == "online"
    assert status.fw == "1.0.0"
    assert status.ip == "10.0.0.5"
    assert status.last_seen == T0


def test_offline_status_is_persisted(ingest, db):
    send(ingest, "farm_a", "status", status_payload("online"))
    result = send(ingest, "farm_a", "status", status_payload("offline"))
    assert result.accepted is True
    status = get_status(db, "farm_a")
    assert status.state == "offline"
    assert status.fw == "1.0.0"  # last known firmware is preserved


def test_ack_updates_existing_command(ingest, db):
    add_command(db, cmd_id="c-42")
    result = send(ingest, "farm_a", "ack", ack_payload(cmd_id="c-42", state="started"))
    assert result.accepted is True
    with db.session() as session:
        command = session.get(CommandRecord, "c-42")
        assert command.state == "started"
        assert command.updated == T0
        assert command.reason is None


def test_rejected_ack_stores_reason(ingest, db):
    add_command(db, cmd_id="c-bad")
    payload = ack_payload(cmd_id="c-bad", state="rejected", reason="max_duration")
    assert send(ingest, "farm_a", "ack", payload).accepted is True
    with db.session() as session:
        command = session.get(CommandRecord, "c-bad")
        assert command.state == "rejected"
        assert command.reason == "max_duration"


def test_unknown_ack_does_not_crash_or_create_command(ingest, db):
    result = send(ingest, "farm_a", "ack", ack_payload(cmd_id="c-missing"))
    assert result.accepted is False
    assert result.reason == "unknown_command"
    with db.session() as session:
        assert session.get(CommandRecord, "c-missing") is None
        assert session.scalars(select(CommandRecord)).all() == []


def test_ack_payload_validates_against_contract_model():
    AcknowledgementMessage.model_validate(ack_payload(state="done"))


def test_unknown_topic_is_ignored(ingest):
    result = ingest.handle_message("samanvay/other/topic", b"{}")
    assert result.accepted is False
    assert result.reason == "unknown_topic"


def test_ingest_never_raises_on_broken_payloads(ingest):
    for payload in (b"", b"null", b"[]", b"\xff\xfe", b'{"v": 1}'):
        result = ingest.handle_message(topic("farm_a", "telemetry"), payload)
        assert result.accepted is False


def test_status_for_unknown_node_is_rejected(ingest, db):
    payload = status_payload("online")
    result = ingest.handle_message(topic("farm_z", "status"), encode(payload))
    assert result.accepted is False
    assert result.reason == "unknown_node"
    assert get_status(db, "farm_z") is None


def test_ingest_clock_is_injectable(db):
    stamp = datetime(2030, 6, 1, 8, 30, 0)
    service = IngestService(db, clock=lambda: stamp)
    service.handle_message(topic("farm_a", "telemetry"), encode(farm_telemetry()))
    assert get_readings(db, "farm_a")[0].ts == stamp
