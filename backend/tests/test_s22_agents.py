"""S-22 multi-agent LangGraph integration tests."""

from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.agents.schemas import (
    CROP_AGENT_NOT_CONFIGURED,
    GRAPH_NODE_ORDER,
    SOIL_AGENT_NOT_CONFIGURED,
    GraphStateModel,
    validate_agent_proposal,
)
from backend.app.agents.service import AgentGraphService
from backend.app.main import create_app
from backend.tests.conftest import farm_telemetry, reservoir_telemetry
from backend.tests.test_api import FakeBridge, send
from backend.tests.test_sim_closed_loop import HEATWAVE, SimHarness, fixture_plan, make_scenario

T0 = datetime(2026, 1, 1, 12, 0, 0)


def make_client(settings, db, *, simulation_mode: bool = False):
    if simulation_mode:
        settings = settings.model_copy(
            update={
                "simulation_mode": True,
                "hardware": "sim",
                "app_env": "simulation",
            }
        )
    app = create_app(
        settings=settings,
        database=db,
        bridge_factory=lambda s, i: FakeBridge(),
        alert_monitor_enabled=False,
    )
    return TestClient(app)


def _calibrate(client: TestClient, farm_id: str = "farm_a") -> None:
    response = client.post(
        "/api/calibrations",
        json={
            "node_id": farm_id,
            "sensor": "soil_moisture",
            "dry_reference_raw": 3200,
            "wet_reference_raw": 1200,
            "activate": True,
        },
    )
    assert response.status_code == 200, response.text


# =====================================
# API, persistence and LLM-disabled run
# =====================================


def test_agent_graph_runs_with_llm_disabled_and_persists_record(settings, db):
    with make_client(settings, db) as client:
        assert client.app.state.agents is not None
        assert client.app.state.agents_monitor is None  # test env: no scheduler
        send(client, "farm_a", "telemetry", farm_telemetry("farm_a"))
        send(client, "reservoir", "telemetry", reservoir_telemetry())

        response = client.post("/api/agents/run", json={"trigger": "test"})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "completed", body
        assert body["provenance"] == "UNKNOWN"
        assert body["mode"] == "OBSERVE"
        assert [item["node"] for item in body["node_results"]] == list(GRAPH_NODE_ORDER)
        assert body["explanation"]["source"] == "deterministic_template"
        assert body["explanation"]["llm_enabled"] is False
        assert "no physical actuation" in body["explanation"]["system"].lower()
        assert body["advice"]["source"] == "deterministic_template"
        assert body["advice"]["note"] == "Advisory only. Not an executed command."
        assert body["world"] is not None
        assert body["snapshot_ref"].startswith("sha256:")
        assert body["forecast"]["provenance"]["sources"] == ["S-17", "S-20", "S-19"]
        # Crop and soil are explicitly not configured, never invented.
        by_agent = {}
        for proposal in body["proposals"]:
            by_agent.setdefault(proposal["agent"], []).append(proposal)
        crop = by_agent["crop"][0]
        soil = by_agent["soil"][0]
        assert crop["status"] == "unavailable"
        assert CROP_AGENT_NOT_CONFIGURED in crop["reason_codes"]
        assert crop["proposed_values"].get("request_l") is None
        assert soil["status"] == "unavailable"
        assert SOIL_AGENT_NOT_CONFIGURED in soil["reason_codes"]
        assert soil["proposed_values"].get("request_l") is None
        # Climate observations use valid environmental readings (not S-26 rules).
        climate = by_agent["climate"][0]
        assert climate["status"] == "valid"
        assert climate["proposed_values"]["air_temperature_c"] == 27.3
        assert climate["proposed_values"]["humidity_pct"] == 58.0

        # Stored decision is complete and immutable.
        cycle_id = body["cycle_id"]
        stored = client.get(f"/api/agents/decisions/{cycle_id}")
        assert stored.status_code == 200
        stored_body = stored.json()
        for key in (
            "cycle_id",
            "finished_at",
            "observed_at",
            "snapshot_ref",
            "forecast",
            "proposals",
            "plan",
            "safety",
            "commands",
            "explanation",
            "duration_ms",
            "status",
            "node_results",
            "errors",
        ):
            assert key in stored_body
        assert stored_body["cycle_id"] == cycle_id
        assert stored_body["status"] == "completed"
        assert stored_body["node_results"][-1]["summary"]["persisted"] is True

        listing = client.get("/api/agents/decisions").json()
        assert listing["count"] == 1
        assert listing["total"] == 1
        assert listing["decisions"][0]["cycle_id"] == cycle_id

        status = client.get("/api/agents/status").json()
        assert status["engine"] == "langgraph"
        assert status["llm_enabled"] is False
        assert status["nodes"] == list(GRAPH_NODE_ORDER)
        assert status["execution"]["status"] == "idle"
        assert status["total"] == 1
        assert status["latest"]["cycle_id"] == cycle_id
        assert status["isolation"]["production_mqtt_access"] is False

        # Repeating the same cycle ID must not rewrite or duplicate history.
        repeated = client.post("/api/agents/run", json={"cycle_id": cycle_id})
        assert repeated.status_code == 200
        assert repeated.json()["already_recorded"] is True
        assert client.get("/api/agents/decisions").json()["total"] == 1


def test_agent_api_errors_and_filters(settings, db):
    with make_client(settings, db) as client:
        assert client.get("/api/agents/decisions/dec-missing").status_code == 404
        assert client.get("/api/agents/decisions", params={"status": "bogus"}).status_code == 400
        first = client.post("/api/agents/run").json()
        client.post("/api/agents/run")
        mode_filtered = client.get("/api/agents/decisions", params={"mode": "OBSERVE"}).json()
        assert mode_filtered["count"] == 2
        status_filtered = client.get("/api/agents/decisions", params={"status": "completed"}).json()
        assert status_filtered["count"] == 2
        assert (
            first["cycle_id"]
            != client.get("/api/agents/decisions").json()["decisions"][0]["cycle_id"]
        )


def test_agent_run_is_non_overlapping(settings, db):
    with make_client(settings, db) as client:
        service = client.app.state.agents
        entered = threading.Event()
        release = threading.Event()
        original = service.graph.invoke

        def slow_invoke(state, config=None):
            entered.set()
            release.wait(timeout=5)
            return original(state, config=config)

        service.graph.invoke = slow_invoke
        result_box: dict[str, Any] = {}

        def runner():
            result_box["first"] = service.run_cycle(trigger="thread")

        thread = threading.Thread(target=runner)
        thread.start()
        assert entered.wait(timeout=3)
        busy = service.run_cycle(trigger="overlap")
        assert busy["status"] == "busy"
        assert busy["reason"] == "CYCLE_IN_PROGRESS"
        release.set()
        thread.join(timeout=5)
        assert result_box["first"]["status"] == "completed"
        assert service.status()["execution"]["status"] == "idle"
        assert service.get_decisions()["total"] == 1


def test_dashboard_receives_graph_events(settings, db):
    with make_client(settings, db) as client:
        events = []
        manager = client.app.state.event_manager
        original_publish = manager.publish

        def capture(event, data):
            events.append((event, dict(data)))
            return original_publish(event, data)

        manager.publish = capture
        body = client.post("/api/agents/run").json()
        cycle_events = [data for name, data in events if name == "decision"]
        assert cycle_events, "no decision event was published"
        assert any(
            item.get("status") == "completed" and item.get("cycle_id") == body["cycle_id"]
            for item in cycle_events
        )
        assert any(
            item.get("status") == "running" and item.get("active_node") for item in cycle_events
        )
        # Unavailable agents are advisory events, never executed commands.
        advice_events = [data for name, data in events if name == "advice_new"]
        assert advice_events
        assert advice_events[-1]["cycle_id"] == body["cycle_id"]
        assert advice_events[-1]["advice"]["items"]


# =====================================
# Schemas and validation
# =====================================


def _valid_irrigation(**overrides):
    payload = {
        "agent": "irrigation",
        "target_type": "farm",
        "target_id": "farm_a",
        "proposal_type": "irrigation",
        "proposed_values": {
            "request_l": 25.0,
            "urgency": 0.87,
            "band": "critical",
            "moisture_pct": 22.0,
        },
        "reason_codes": ["critical", "ttc_2h"],
        "evidence": {"moisture": {"quality": "valid"}},
        "forecast_refs": {"status": "ok"},
        "evidence_quality": "valid",
        "provenance": "SIMULATED",
        "timestamp": 1000.0,
        "status": "valid",
        "validation_errors": [],
    }
    payload.update(overrides)
    return payload


def test_structured_proposal_schema_accepts_valid_irrigation():
    proposal = validate_agent_proposal(
        _valid_irrigation(),
        allowed_targets={
            "farm": {"farm_a"},
            "system": {"crop", "soil", "system"},
            "environment": {"environment"},
            "reservoir": {"reservoir"},
        },
    )
    assert proposal.agent == "irrigation"
    assert proposal.proposed_values.request_l == 25.0
    assert proposal.status == "valid"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.update({"target_id": "farm_unknown"}),
        lambda p: p.update({"agent": "bogus"}),
        lambda p: p.update({"unexpected": True}),
        lambda p: p["proposed_values"].update({"request_l": float("nan")}),
        lambda p: p["proposed_values"].update({"request_l": float("inf")}),
        lambda p: p.update({"timestamp": float("nan")}),
        lambda p: p.update({"proposed_values": {}}),
        lambda p: p.update({"evidence_quality": "unavailable"}),
        lambda p: p.update({"proposal_type": "climate_observation"}),
        lambda p: p.update({"agent": "crop", "proposal_type": "crop_advisory"}),
        lambda p: p.update(
            {
                "agent": "soil",
                "proposal_type": "soil_advisory",
                "target_type": "system",
                "target_id": "soil",
            }
        ),
        lambda p: p.update({"command": "on"}),
    ],
)
def test_invalid_proposals_are_rejected(mutate):
    payload = _valid_irrigation()
    mutate(payload)
    with pytest.raises((ValueError, ValidationError)):
        validate_agent_proposal(
            payload,
            allowed_targets={
                "farm": {"farm_a"},
                "system": {"crop", "soil", "system"},
                "environment": {"environment"},
                "reservoir": {"reservoir"},
            },
        )


def test_graph_state_rejects_invalid_state():
    with pytest.raises(ValidationError):
        GraphStateModel.model_validate({"cycle_id": "x"})
    with pytest.raises(ValidationError):
        GraphStateModel.model_validate(
            {
                "cycle_id": "x",
                "trigger": "t",
                "started_at": 1.0,
                "proposals": [{"agent": "bogus"}],
                "unknown_field": 1,
            }
        )


def test_graph_structure_and_isolated_cycles(settings, db):
    with make_client(settings, db) as client:
        service = client.app.state.agents
        graph = service.graph.get_graph()
        # All 11 nodes exist; order is wired as a linear chain.
        node_ids = set(graph.nodes)
        assert set(GRAPH_NODE_ORDER) <= node_ids
        edges = {(edge.source, edge.target) for edge in graph.edges}
        expected = [
            ("__start__", "observe"),
            *zip(GRAPH_NODE_ORDER, GRAPH_NODE_ORDER[1:], strict=False),
            ("log", "__end__"),
        ]
        assert all(pair in edges for pair in expected)
        first = service.run_cycle(trigger="one")
        second = service.run_cycle(trigger="two")
        assert first["cycle_id"] != second["cycle_id"]
        assert first["snapshot_ref"].startswith("sha256:")
        assert second["snapshot_ref"].startswith("sha256:")
        assert first["world"]["timestamp"] <= second["world"]["timestamp"]
        assert len(first["node_results"]) == len(GRAPH_NODE_ORDER)
        assert len(second["node_results"]) == len(GRAPH_NODE_ORDER)


# =====================================
# Real services integration with simulation
# =====================================


def _sim_harness(tmp_path):
    scenario = make_scenario(
        HEATWAVE,
        duration_s=4800.0,
        active_farms=["farm_a", "farm_b"],
        faults=[],
    )
    harness = SimHarness(tmp_path, scenario)
    harness.calibrate()
    harness.runtime.start()
    harness.runtime.advance_virtual(360)
    return harness


def _agent_service_for_harness(
    harness: SimHarness, *, control=None, events=None
) -> AgentGraphService:
    if control is None:
        from backend.app.control_service import ControlService

        control = ControlService(
            harness.database,
            harness.state,
            actuation=harness.actuation,
            alerts=harness.alerts,
            clock=harness.clock.now_dt,
            simulation_status=lambda: harness.runtime.status_payload(),
            initialize_safe_defaults=True,
            initial_mode=str(harness.state.mode or "observe").upper(),
            provenance="SIMULATED",
        )
        harness.allocation.set_control(control)
    return AgentGraphService(
        harness.database,
        harness.state,
        forecast=None,
        reservoir_forecast=None,
        weather=None,
        urgency=harness.urgency,
        allocation=harness.allocation,
        safety=harness.safety,
        actuation=harness.actuation,
        control=control,
        simulation_status=lambda: harness.runtime.status_payload(),
        events=events,
        clock=harness.clock.now_dt,
        hardware="sim",
    )


def test_graph_uses_real_s11_allocator_and_deterministic_equivalent_plan(tmp_path):
    harness = _sim_harness(tmp_path)
    try:
        # Create verified watering history so S-10 can score the farm.
        harness.state.mode = "auto"
        initial = harness.actuation.convert_plan(fixture_plan(seconds=30))
        assert len(initial["created"]) == 1
        harness.runtime.advance_virtual(1900)
        service = _agent_service_for_harness(harness)
        first = service.run_cycle(trigger="test")
        assert first["status"] == "completed", first["errors"]
        assert first["plan"]["allocator_version"] == "1.0.0"
        assert first["plan"]["status"] in ("PREVIEW", "PARTIAL_ALLOCATION", "ALLOCATED")
        assert first["resource"]["available"] is True
        assert first["resource"]["volume_l"] == pytest.approx(
            harness.runtime.reservoir.tank.volume_l, abs=1e-6
        )
        plan = first["plan"]
        assert first["mode"] == "AUTO"
        # Equivalent to calling the real S-11 pipeline with the same frozen inputs.
        from dataclasses import replace

        from backend.app.engine.allocator import ResourceState
        from backend.app.pack_config import load_allocation_policy

        pack_policy = load_allocation_policy(harness.state.pack)
        capacity = harness.runtime.reservoir.tank.capacity_l
        ratio = pack_policy.reserve_floor_l / pack_policy.capacity_l
        override = replace(
            pack_policy, capacity_l=capacity, reserve_floor_l=round(ratio * capacity, 6)
        )
        reference = harness.allocation.build_plan(
            urgency_payload=first["urgency"],
            now=first["observed_at"],
            resource=ResourceState(
                volume_l=first["resource"]["volume_l"], source="simulation_runtime_status"
            ),
            policy_override=override,
        )
        assert plan["plan_id"] == reference["plan_id"]
        assert plan["consumers"] == reference["consumers"]
        assert plan["budget"] == reference["budget"]
        assert plan["summary"] == reference["summary"]

        # Same graph inputs again: identical plan (plan_id deterministic by inputs).
        second = service.run_cycle(trigger="test-again")
        assert second["plan"]["plan_id"] == plan["plan_id"]
        assert second["plan"]["consumers"] == plan["consumers"]
    finally:
        harness.close()


def test_auto_dispatch_uses_s12_simulation_and_records_lifecycle(tmp_path):
    harness = _sim_harness(tmp_path)
    try:
        harness.state.mode = "auto"
        harness.actuation.convert_plan(fixture_plan(seconds=30))
        harness.runtime.advance_virtual(1900)
        service = _agent_service_for_harness(harness)
        cycle = service.run_cycle(trigger="auto")
        assert cycle["status"] == "completed", cycle["errors"]
        assert cycle["mode"] == "AUTO"
        assert cycle["plan"]["status"] == "PREVIEW"
        assert cycle["plan"]["summary"]["allocated_count"] >= 1
        evaluations = cycle["safety"]["evaluations"]
        assert evaluations
        assert all(item["safety_outcome"] in ("ALLOW", "CLAMP", "BLOCK") for item in evaluations)
        # Every allocated ON has an S-14 evaluation and command record.
        assert len(cycle["commands"]) >= 1
        for command in cycle["commands"]:
            assert command["simulation_only"] is True
            assert command["execution_status"] == "SIMULATED"
            # Confirmation requires DONE ack, not merely dispatch.
            assert command["confirmed_complete"] == (command["lifecycle_status"] == "DONE")
        assert cycle["commands"][0]["dispatched"] is True
        row = harness.actuation.get(cycle["commands"][0]["cmd_id"])
        assert row is not None
        assert row.source == "s12_allocator"
    finally:
        harness.close()


def test_observe_and_manual_do_not_dispatch_autonomous_commands(tmp_path):
    harness = _sim_harness(tmp_path)
    try:
        harness.state.mode = "auto"
        harness.actuation.convert_plan(fixture_plan(seconds=30))
        harness.runtime.advance_virtual(1900)
        service = _agent_service_for_harness(harness)
        # MANUAL: analysis continues, no autonomous dispatch.
        service.control.set_mode("MANUAL", reason="test", actor="tester")
        manual = service.run_cycle(trigger="manual")
        assert manual["status"] == "completed"
        assert manual["mode"] == "MANUAL"
        assert manual["plan"]["summary"]["allocated_count"] >= 1
        assert all(not command["dispatched"] for command in manual["commands"])
        assert all(
            command["lifecycle_status"] in ("NOT_DISPATCHED", "CONTROL_BLOCKED")
            for command in manual["commands"]
        )
        # OBSERVE: no ON requests; S-14 control gate blocks them.
        service.control.set_mode("OBSERVE", reason="test", actor="tester")
        observe = service.run_cycle(trigger="observe")
        assert observe["mode"] == "OBSERVE"
        assert all(not command["dispatched"] for command in observe["commands"])
        assert all(
            command["lifecycle_status"] == "CONTROL_BLOCKED" for command in observe["commands"]
        )
        assert all(not item["control_allowed"] for item in observe["safety"]["evaluations"])
        # No command rows were created by either cycle.
        from sqlalchemy import select

        from backend.app.models import CommandRecord

        with harness.database.session() as session:
            rows = list(session.scalars(select(CommandRecord)))
        assert len(rows) == 1  # only the earlier fixture command
    finally:
        harness.close()


def test_safety_block_prevents_s12_dispatch_and_kill_switch_blocks_on(tmp_path):
    harness = _sim_harness(tmp_path)
    try:
        harness.state.mode = "auto"
        harness.actuation.convert_plan(fixture_plan(seconds=30))
        harness.runtime.advance_virtual(1900)
        service = _agent_service_for_harness(harness)
        kill = service.control.activate_kill_switch(actor="tester", reason="test", confirm=True)
        assert kill["kill_switch"]["active"] is True
        assert service.control.status()["kill_switch"]["state"] in ("active", "on")
        from sqlalchemy import select

        from backend.app.models import CommandRecord

        with harness.database.session() as session:
            before_count = len(list(session.scalars(select(CommandRecord))))
        cycle = service.run_cycle(trigger="kill-switch")
        assert cycle["status"] == "completed", cycle["errors"]
        assert cycle["plan"]["summary"]["allocated_count"] >= 1
        assert cycle["commands"]
        for command in cycle["commands"]:
            assert command["dispatched"] is False
            assert command["lifecycle_status"] == "CONTROL_BLOCKED"
            assert command["failure_reason"].startswith("CONTROL_BLOCK")
        assert all(not item["control_allowed"] for item in cycle["safety"]["evaluations"])
        assert all(
            item["control_code"] == "KILL_SWITCH_ACTIVE" for item in cycle["safety"]["evaluations"]
        )
        # Blocked ON commands never reached S-12 create/dispatch.
        with harness.database.session() as session:
            rows = list(session.scalars(select(CommandRecord)))
        assert len(rows) == before_count
    finally:
        harness.close()


def test_graph_requires_saved_state_for_actor_failure_isolation(tmp_path):
    """Agent errors are recorded, the remaining nodes still run and history saves."""
    from backend.app.agents.graph import GraphDependencies, build_agent_graph
    from backend.app.config import Settings
    from backend.app.state import WorldState

    database = None
    settings = Settings(app_env="test", db_path=tmp_path / "x.db")
    state = WorldState.from_settings(settings)
    state.mode = "observe"

    class BrokenUrgency:
        def evaluate_all(self, *args, **kwargs):
            raise RuntimeError("urgency exploded")

    saved: list[dict] = []

    def persist(payload):
        saved.append(payload)
        return payload["cycle_id"]

    deps = GraphDependencies(
        database=database,
        state=state,
        urgency=BrokenUrgency(),
        persist_decision=persist,
        hardware="unknown",
    )
    graph = build_agent_graph(deps)
    result = graph.invoke(
        {
            "cycle_id": "dec-isolate",
            "trigger": "test",
            "started_at": 1000.0,
            "started_monotonic": time.monotonic(),
            "observed_at": None,
            "executed_at": None,
            "finished_at": None,
            "duration_ms": None,
            "active_node": "observe",
            "mode": None,
            "provenance": "UNKNOWN",
            "snapshot_ref": None,
            "world": None,
            "resource": {},
            "forecast": {},
            "policy": {},
            "urgency": {},
            "proposals": [],
            "plan": None,
            "safety": None,
            "commands": [],
            "explanation": None,
            "advice": None,
            "node_results": [],
            "errors": [],
            "status": "running",
        }
    )
    assert any(item["code"] == "URGENCY_EVALUATION_FAILED" for item in result["errors"])
    assert result["status"] in ("partial", "failed")
    assert len(result["node_results"]) == len(GRAPH_NODE_ORDER)
    # Crop/soil/climate still produced structured results after irrigation error.
    agents = {item["agent"] for item in result["proposals"]}
    assert {"climate", "crop", "soil"} <= agents
    assert saved and saved[0]["cycle_id"] == "dec-isolate"


def test_graph_handles_missing_forecast_sources_without_zeroing(tmp_path):
    from backend.app.agents.graph import GraphDependencies, build_agent_graph
    from backend.app.config import Settings
    from backend.app.state import WorldState
    from backend.app.urgency_service import UrgencyService

    settings = Settings(app_env="test", db_path=tmp_path / "x.db")
    state = WorldState.from_settings(settings)
    state.mode = "observe"
    urgency = UrgencyService(None, state, hardware="unknown")
    deps = GraphDependencies(
        database=None,
        state=state,
        urgency=urgency,
        persist_decision=lambda p: p["cycle_id"],
        hardware="unknown",
    )
    graph = build_agent_graph(deps)
    result = graph.invoke(
        {
            "cycle_id": "dec-no-forecast",
            "trigger": "test",
            "started_at": 1000.0,
            "started_monotonic": time.monotonic(),
            "observed_at": None,
            "executed_at": None,
            "finished_at": None,
            "duration_ms": None,
            "active_node": "observe",
            "mode": None,
            "provenance": "UNKNOWN",
            "snapshot_ref": None,
            "world": None,
            "resource": {},
            "forecast": {},
            "policy": {},
            "urgency": {},
            "proposals": [],
            "plan": None,
            "safety": None,
            "commands": [],
            "explanation": None,
            "advice": None,
            "node_results": [],
            "errors": [],
            "status": "running",
        }
    )
    forecast = result["forecast"]
    assert forecast["farm_forecast_count"] == 0
    assert forecast["farm_forecasts"] == {}
    assert forecast["farm_forecast_service_available"] is False
    assert forecast["farm_forecast_unavailable_reason"] == "FORECAST_SERVICE_UNAVAILABLE"
    assert forecast["reservoir_forecast"]["available"] is False
    assert "RESERVOIR_FORECAST_SERVICE_UNAVAILABLE" in forecast["reservoir_forecast"]["reason"]
    assert forecast["weather"]["available"] is False
    assert forecast["weather"]["value"] is None
    assert forecast["weather"]["reason"] == "WEATHER_SERVICE_UNAVAILABLE"
    # No unavailable forecast becomes zero; crop/soil remain unavailable.
    crop = next(p for p in result["proposals"] if p["agent"] == "crop")
    assert crop["status"] == "unavailable"


def test_drought_restrictions_remain_enforced(tmp_path):
    """Drought critical-only policy and control gate block non-critical ON."""
    harness = _sim_harness(tmp_path)
    try:
        harness.state.mode = "auto"
        harness.actuation.convert_plan(fixture_plan(seconds=30))
        harness.runtime.advance_virtual(1900)

        class DroughtControl:
            def status(self):
                return {
                    "mode": {"mode": "AUTO"},
                    "drought": {"available": True, "active": True},
                    "kill_switch": {
                        "state": "off",
                        "authoritative": True,
                        "source": "test_drought",
                    },
                }

            def authorize_command(self, *, source, command, node_id):
                return (
                    False,
                    "DROUGHT_CRITICAL_ONLY_RESTRICTION",
                    "Drought mode is critical-only.",
                )

            def drought_policy(self):
                return {
                    "active": True,
                    "reserve_escalation_status": "NOT_ACTIVE",
                    "configuration_complete": False,
                    "effective_reserve_floor_l": None,
                    "critical_only": True,
                }

        control = DroughtControl()
        harness.allocation.set_control(control)
        service = _agent_service_for_harness(harness, control=control)
        from sqlalchemy import select

        from backend.app.models import CommandRecord

        with harness.database.session() as session:
            before_count = len(list(session.scalars(select(CommandRecord))))
        cycle = service.run_cycle(trigger="drought")
        assert cycle["status"] == "completed", cycle["errors"]
        assert cycle["policy"]["drought"]["active"] is True
        assert cycle["mode"] == "AUTO"
        # Non-critical farm is either not allocated under critical_only or
        # blocked by the S-15 drought gate; neither reaches S-12 dispatch.
        assert cycle["plan"] is not None
        assert all(not command["dispatched"] for command in cycle["commands"])
        evaluations = cycle["safety"]["evaluations"]
        if evaluations:
            assert all(item["control_allowed"] is False for item in evaluations)
            assert all(
                item["control_code"] == "DROUGHT_CRITICAL_ONLY_RESTRICTION" for item in evaluations
            )
        else:
            assert cycle["plan"]["summary"]["allocated_count"] == 0
        with harness.database.session() as session:
            rows = list(session.scalars(select(CommandRecord)))
        assert len(rows) == before_count
    finally:
        harness.close()
