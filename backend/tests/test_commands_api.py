"""S-12: read-only command API, ingest wiring and safety boundary."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.actuation_service import ActuationService
from backend.app.engine import actuation as engine
from backend.app.ingest import IngestService
from backend.app.main import create_app
from backend.app.models import CommandRecord
from backend.app.state import WorldState
from backend.tests.conftest import ack_payload, encode, topic
from backend.tests.test_actuation import Events, Harness, fixture_safety, plan


def seed_command(db) -> CommandRecord:
    row = CommandRecord(
        cmd_id="cmd-api-1",
        node_id="farm_a",
        actuator="pump",
        command="on",
        duration_s=10,
        state="started",
        allocation_plan_id="alloc-api",
        dispatch_mode="simulation",
        lifecycle_status=engine.STARTED,
        dispatch_attempts=1,
        retry_count=0,
        provenance="simulation",
        payload='{"v":1}',
    )
    with db.session() as session:
        session.add(row)
    return row


@pytest.fixture
def client(settings, db):
    app = create_app(settings=settings, database=db, alert_monitor_enabled=False)
    with TestClient(app) as test_client:
        yield test_client


def test_commands_are_read_only_and_simulation_only(client, db):
    seed_command(db)
    response = client.get("/api/commands")
    assert response.status_code == 200
    body = response.json()
    assert body["simulation_only"] is True
    assert body["count"] == 1
    record = body["commands"][0]
    assert record["cmd_id"] == "cmd-api-1"
    assert record["lifecycle_status"] == engine.STARTED
    assert record["dispatch_mode"] == "simulation"
    assert record["provenance"] == "simulation"
    assert record["execution_status"] == "SIMULATED"
    assert record["simulation_only"] is True


def test_command_detail_and_unknown_id(client, db):
    seed_command(db)
    assert client.get("/api/commands/cmd-api-1").status_code == 200
    missing = client.get("/api/commands/cmd-missing")
    assert missing.status_code == 404
    assert missing.json()["code"] == "UNKNOWN_COMMAND"


def test_command_filters(client, db):
    seed_command(db)
    assert client.get("/api/commands?node_id=farm_b").json()["count"] == 0
    assert client.get("/api/commands?node_id=farm_a").json()["count"] == 1
    assert client.get("/api/commands?lifecycle_status=DONE").json()["count"] == 0
    bad = client.get("/api/commands?lifecycle_status=NOPE")
    assert bad.status_code == 400


def test_actuation_status_is_simulation_only(client, db):
    seed_command(db)
    body = client.get("/api/actuation/status").json()
    assert body["simulation_only"] is True
    assert body["dispatch_mode"] == "simulation"
    assert body["transport"] == "recording"
    assert body["transport_simulated"] is True
    assert body["in_flight"] == 1
    assert body["counts"]["STARTED"] == 1


def test_no_public_command_or_dispatch_endpoint(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert "/api/commands" in paths
    assert set(paths["/api/commands"]) == {"get"}
    assert set(paths["/api/commands/{cmd_id}"]) == {"get"}
    assert set(paths["/api/actuation/status"]) == {"get"}

    for path in (
        "/api/commands",
        "/api/commands/dispatch",
        "/api/actuation/dispatch",
        "/api/actuation/run",
    ):
        response = client.post(path, json={"node_id": "farm_a", "duration_s": 10})
        assert response.status_code in (404, 405), path

    # The bridge has no command publish method and no command topic subscription.
    for candidate in (
        "/api/pump",
        "/api/actuation/command",
        "/api/actuation/on",
    ):
        assert candidate not in paths


def test_ingest_routes_acknowledgements_through_the_command_manager(db, settings):
    harness = Harness(db, settings)
    harness.service.convert_plan(
        plan(nodes=[{"node_id": "farm_a", "eligible": True, "allocated": True,
                     "proposed_runtime_s": 10.0}])
    )
    row = harness.rows()[0]
    ingest = IngestService(
        db,
        clock=lambda: harness.clock.now,
        state=harness.state,
        events=harness.events,
        ack_handler=harness.service.handle_ack,
    )

    result = ingest.handle_message(
        topic("farm_a", "ack"), encode(ack_payload(cmd_id=row.cmd_id, state="started"))
    )
    assert result.accepted is True
    assert result.kind == "ack"
    assert harness.service.get(row.cmd_id).lifecycle_status == engine.STARTED
    assert "ack" in harness.events.names()
    assert "command_update" in harness.events.names()


def test_ingest_rejects_an_ack_for_a_reserved_or_unknown_command(db, settings):
    harness = Harness(db, settings)
    ingest = IngestService(
        db,
        clock=lambda: harness.clock.now,
        state=harness.state,
        ack_handler=harness.service.handle_ack,
    )
    result = ingest.handle_message(
        topic("farm_c", "ack"),
        encode(ack_payload(cmd_id="cmd-unknown", node_id="farm_c", state="started")),
    )
    assert result.accepted is False
    assert result.reason == "unknown_command"


def test_world_state_does_not_change_from_a_simulated_command(db, settings):
    harness = Harness(db, settings)
    before = harness.state.snapshot().model_dump()
    harness.service.convert_plan(
        plan(nodes=[{"node_id": "farm_a", "eligible": True, "allocated": True,
                     "proposed_runtime_s": 10.0}])
    )
    row = harness.rows()[0]
    harness.clock.advance(1)
    harness.service.handle_ack(ack_payload(cmd_id=row.cmd_id, state="started"))
    after = harness.state.snapshot().model_dump()
    # A simulated command never becomes telemetry or a physical pump state.
    assert before["farms"] == after["farms"]
    assert before["timestamp"] <= after["timestamp"]


def test_actuation_monitor_recovers_timeout_after_restart(db, settings):
    harness = Harness(db, settings)
    harness.service.convert_plan(
        plan(nodes=[{"node_id": "farm_a", "eligible": True, "allocated": True,
                     "proposed_runtime_s": 10.0}])
    )
    harness.clock.advance(11)
    restarted_state = WorldState.from_settings(settings)
    restarted_events = Events()
    restarted_safety = fixture_safety(
        db, restarted_state, harness.clock, harness.alerts, restarted_events
    )
    restarted = ActuationService(
        db, restarted_state, clock=lambda: harness.clock.now,
        alerts=harness.alerts, events=restarted_events, safety=restarted_safety,
    )
    # First tick after restart performs the single retry, the second times out.
    assert restarted.monitor_once()[0]["retry_count"] == 1
    harness.clock.advance(6)
    changed = restarted.monitor_once()
    assert changed[0]["lifecycle_status"] == engine.START_TIMEOUT
    with db.session() as session:
        row = session.scalars(select(CommandRecord)).one()
    assert row.lifecycle_status == engine.START_TIMEOUT


def test_allocation_preview_does_not_create_commands(client, db):
    client.get("/api/allocation/preview")
    with db.session() as session:
        assert list(session.scalars(select(CommandRecord))) == []
