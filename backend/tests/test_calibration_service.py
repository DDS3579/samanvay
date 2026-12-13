"""Calibration persistence, revisions, activation and restart survival."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from backend.app.calibration import CalibrationError
from backend.app.calibration_service import CalibrationService
from backend.app.db import Database
from backend.app.ingest import IngestService
from backend.app.models import Calibration, Reading
from backend.app.state import WorldState
from backend.tests.conftest import (
    T0,
    encode,
    farm_telemetry,
    reservoir_telemetry,
    topic,
)

SOIL = {"dry_reference_raw": 3200, "wet_reference_raw": 1300}
RESERVOIR = {"empty_distance_cm": 38.0, "full_distance_cm": 22.0}


def send(ingest: IngestService, node_id: str, kind: str, payload):
    return ingest.handle_message(topic(node_id, kind), encode(payload))


def rows(db, node_id: str) -> list[Reading]:
    with db.session() as session:
        return list(
            session.scalars(
                select(Reading)
                .where(Reading.node_id == node_id)
                .order_by(Reading.id)
            )
        )


# =====================================
# CREATION AND REVISIONS
# =====================================


def test_create_first_revision(calibrations):
    record = calibrations.create_revision(
        node_id="farm_a", sensor="soil_moisture", parameters=SOIL
    )
    assert record.version == 1
    assert record.id == "cal-farm_a-soil_moisture-v1"
    assert record.metric == "soil_raw"
    assert record.method == "two_point_linear_adc"
    assert record.parameters == {"dry_reference_raw": 3200.0, "wet_reference_raw": 1300.0}
    assert record.is_active is False
    assert record.created_at == T0
    assert record.activated_at is None


def test_each_save_creates_a_new_revision(calibrations):
    first = calibrations.create_revision(
        node_id="farm_a", sensor="soil_moisture", parameters=SOIL
    )
    second = calibrations.create_revision(
        node_id="farm_a",
        sensor="soil_moisture",
        parameters={"dry_reference_raw": 3100, "wet_reference_raw": 1200},
        activate=True,
    )
    assert (first.version, second.version) == (1, 2)
    assert second.is_active is True
    assert second.activated_at == T0

    history = calibrations.list_revisions(node_id="farm_a", sensor="soil_moisture")
    assert [record.version for record in history] == [2, 1]
    assert [record.is_active for record in history] == [True, False]


def test_activating_a_revision_deactivates_the_previous_one(calibrations):
    first = calibrations.create_revision(
        node_id="farm_a", sensor="soil_moisture", parameters=SOIL, activate=True
    )
    second = calibrations.create_revision(
        node_id="farm_a", sensor="soil_moisture", parameters=REVERSED_SOIL
    )
    assert calibrations.active_for_sensor("farm_a", "soil_moisture").id == first.id

    activated = calibrations.activate(second.id)
    assert activated.is_active is True
    active = calibrations.active_for_sensor("farm_a", "soil_moisture")
    assert active.id == second.id
    assert active.version == 2

    stored = {record.id: record for record in calibrations.list_revisions()}
    assert stored[first.id].is_active is False


def test_reservoir_revision_is_stored(calibrations):
    record = calibrations.create_revision(
        node_id="reservoir", sensor="reservoir_level", parameters=RESERVOIR, activate=True
    )
    assert record.metric == "dist_cm"
    assert record.method == "two_point_distance_cm"
    active = calibrations.active_for_node("reservoir")
    assert active["reservoir_level"].calibration_id == record.id


# =====================================
# VALIDATION
# =====================================


def test_unknown_node_is_rejected(calibrations):
    with pytest.raises(CalibrationError) as info:
        calibrations.create_revision(
            node_id="farm_z", sensor="soil_moisture", parameters=SOIL
        )
    assert info.value.code == "unknown_node"


def test_sensor_must_match_the_node_type(calibrations):
    with pytest.raises(CalibrationError) as info:
        calibrations.create_revision(
            node_id="reservoir", sensor="soil_moisture", parameters=SOIL
        )
    assert info.value.code == "unsupported_sensor"


def test_identical_references_are_not_persisted(calibrations, db):
    with pytest.raises(CalibrationError) as info:
        calibrations.create_revision(
            node_id="farm_a",
            sensor="soil_moisture",
            parameters={"dry_reference_raw": 2000, "wet_reference_raw": 2000},
        )
    assert info.value.code == "identical_references"
    with db.session() as session:
        assert session.scalars(select(Calibration)).all() == []


def test_reversed_reservoir_references_are_rejected(calibrations):
    with pytest.raises(CalibrationError) as info:
        calibrations.create_revision(
            node_id="reservoir",
            sensor="reservoir_level",
            parameters={"empty_distance_cm": 22.0, "full_distance_cm": 38.0},
        )
    assert info.value.code == "reversed_references"


# =====================================
# ISOLATION AND RESTART
# =====================================


def test_calibrations_are_isolated_per_node_and_sensor(calibrations):
    calibrations.create_revision(
        node_id="farm_a", sensor="soil_moisture", parameters=SOIL, activate=True
    )
    calibrations.create_revision(
        node_id="reservoir", sensor="reservoir_level", parameters=RESERVOIR, activate=True
    )
    assert set(calibrations.active_for_node("farm_a")) == {"soil_moisture"}
    assert calibrations.active_for_node("farm_b") == {}
    assert calibrations.active_for_sensor("farm_a", "reservoir_level") is None


def test_calibration_survives_a_database_restart(tmp_path):
    path = tmp_path / "calibration-restart.db"
    first = Database(path)
    first.initialize()
    service = CalibrationService(first, clock=lambda: T0)
    created = service.create_revision(
        node_id="farm_b", sensor="soil_moisture", parameters=SOIL, activate=True
    )
    first.dispose()

    second = Database(path)
    second.initialize()
    try:
        reloaded = CalibrationService(second, clock=lambda: T0)
        active = reloaded.active_for_node("farm_b")
        assert active["soil_moisture"].calibration_id == created.id
        assert active["soil_moisture"].version == 1
        assert active["soil_moisture"].parameters["dry_reference_raw"] == 3200.0
    finally:
        second.dispose()


def test_old_revision_rows_are_kept(db, calibrations):
    calibrations.create_revision(
        node_id="farm_a", sensor="soil_moisture", parameters=SOIL, activate=True
    )
    calibrations.create_revision(
        node_id="farm_a", sensor="soil_moisture", parameters=REVERSED_SOIL
    )
    with db.session() as session:
        versions = list(
            session.scalars(select(Calibration.version).order_by(Calibration.version))
        )
    assert versions == [1, 2]


# =====================================
# TELEMETRY INTEGRATION
# =====================================


def test_ingest_applies_the_active_calibration(db, calibrations):
    calibrations.create_revision(
        node_id="farm_a", sensor="soil_moisture", parameters=SOIL, activate=True
    )
    state = WorldState(clock=lambda: T0)
    ingest = IngestService(
        db, clock=lambda: T0, state=state, calibrations=calibrations
    )

    assert send(ingest, "farm_a", "telemetry", farm_telemetry(seq=0)).accepted is True

    stored = {row.metric: row for row in rows(db, "farm_a")}
    soil = stored["soil_raw"]
    assert soil.raw == 2310
    assert soil.raw_unit == "adc"
    assert soil.calibrated is True
    assert soil.calibrated_value == 46.84
    assert soil.calibrated_unit == "%"
    assert soil.value == 46.84
    assert soil.unit == "%"
    assert soil.quality == "valid"
    assert soil.calibration_id == "cal-farm_a-soil_moisture-v1"
    assert soil.calibration_version == 1

    snapshot = state.snapshot()
    farm_a = next(farm for farm in snapshot.farms if farm.node_id == "farm_a")
    metric = {item.metric: item for item in farm_a.metrics}["soil_raw"]
    assert metric.calibrated is True
    assert metric.value == 46.84
    assert metric.calibration_version == 1


def test_reservoir_ingest_applies_the_level_calibration(db, calibrations):
    calibrations.create_revision(
        node_id="reservoir",
        sensor="reservoir_level",
        parameters=RESERVOIR,
        activate=True,
    )
    ingest = IngestService(db, clock=lambda: T0, calibrations=calibrations)
    send(ingest, "reservoir", "telemetry", reservoir_telemetry(seq=0, dist_cm=30.0))

    stored = {row.metric: row for row in rows(db, "reservoir")}
    level = stored["dist_cm"]
    assert level.raw == 30.0
    assert level.value == 50.0
    assert level.unit == "%"
    assert level.quality == "valid"


def test_new_calibration_does_not_rewrite_history(db, calibrations):
    ingest = IngestService(db, clock=lambda: T0, calibrations=calibrations)
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=0))
    before = {row.metric: row for row in rows(db, "farm_a")}["soil_raw"]
    assert before.calibrated is False
    assert before.quality == "uncalibrated"

    calibrations.create_revision(
        node_id="farm_a", sensor="soil_moisture", parameters=SOIL, activate=True
    )
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=1))

    history = [row for row in rows(db, "farm_a") if row.metric == "soil_raw"]
    assert len(history) == 2
    assert history[0].id == before.id
    assert history[0].calibrated is False
    assert history[0].value == 2310
    assert history[0].calibration_id is None
    assert history[1].calibrated is True
    assert history[1].value == 46.84
    assert history[1].calibration_id == "cal-farm_a-soil_moisture-v1"


def test_calibration_of_one_farm_does_not_touch_another(db, calibrations):
    calibrations.create_revision(
        node_id="farm_a", sensor="soil_moisture", parameters=SOIL, activate=True
    )
    ingest = IngestService(db, clock=lambda: T0, calibrations=calibrations)
    send(ingest, "farm_b", "telemetry", farm_telemetry(node_id="farm_b", seq=0))
    farm_b = {row.metric: row for row in rows(db, "farm_b")}["soil_raw"]
    assert farm_b.calibrated is False
    assert farm_b.value == 2310


REVERSED_SOIL = {"dry_reference_raw": 1300, "wet_reference_raw": 3200}


def test_stale_measurement_is_reported_without_changing_the_stored_status(db, calibrations):
    calibrations.create_revision(
        node_id="farm_a", sensor="soil_moisture", parameters=SOIL, activate=True
    )
    now = [datetime(2026, 1, 1, 12, 0, 0)]
    state = WorldState(clock=lambda: now[0])
    ingest = IngestService(
        db, clock=lambda: now[0], state=state, calibrations=calibrations
    )
    send(ingest, "farm_a", "telemetry", farm_telemetry(seq=0))

    now[0] = now[0] + timedelta(seconds=61)
    snapshot = state.snapshot()
    farm_a = next(farm for farm in snapshot.farms if farm.node_id == "farm_a")
    metric = {item.metric: item for item in farm_a.metrics}["soil_raw"]
    assert metric.quality == "stale"
    assert metric.quality_reason == "stale_telemetry"
    assert metric.value == 46.84  # the last known estimate is kept, not zeroed

    stored = {row.metric: row for row in rows(db, "farm_a")}["soil_raw"]
    assert stored.quality == "valid"  # history keeps its ingest classification
