"""S-11 allocation preview: service wiring, REST and event integration.

The live service has no validated reservoir volume, so the preview must report
insufficient resource data and propose no grants. Grant arithmetic is tested
separately with explicit fixtures in test_allocator.py.
"""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.main import create_app
from backend.app.models import CommandRecord
from backend.tests.conftest import encode, farm_telemetry, topic


class FakeBridge:
    def start(self):
        self.connected = True
        self.published: list[tuple[str, str]] = []

    def stop(self):
        self.connected = False


def make_client(settings, db) -> TestClient:
    app = create_app(
        settings=settings,
        database=db,
        bridge_factory=lambda s, i: FakeBridge(),
        alert_monitor_enabled=False,
    )
    return TestClient(app)


def preview(client: TestClient) -> dict:
    response = client.get("/api/allocation/preview")
    assert response.status_code == 200
    return response.json()


def test_preview_is_proposed_and_not_executed(settings, db):
    with make_client(settings, db) as client:
        body = preview(client)

    assert body["status"] == "INSUFFICIENT_RESOURCE_DATA"
    assert body["execution_status"] == "NOT_EXECUTED"
    assert body["plan_id"].startswith("alloc-")
    assert body["allocator_version"] == "1.0.0"
    assert body["pack"] == "irrigation"
    assert body["resource"]["available"] is False
    assert body["resource"]["reason"] == "NO_VALIDATED_VOLUME_MODEL"
    assert body["budget"]["volume_l"] is None
    assert body["budget"]["available_l"] is None
    assert body["budget"]["allocated_l"] == 0.0


def test_every_slot_has_a_clear_zero_grant_result(settings, db):
    with make_client(settings, db) as client:
        body = preview(client)

    consumers = {item["node_id"]: item for item in body["consumers"]}
    assert set(consumers) == {"farm_a", "farm_b", "farm_c", "farm_d"}
    for item in consumers.values():
        assert item["allocated_litres"] == 0.0
        assert item["execution_status"] == "NOT_EXECUTED"
        assert item["reason"]
    assert consumers["farm_c"]["reason"] == "reserved"
    assert consumers["farm_c"]["priority_rank"] is None
    assert body["summary"]["allocated_count"] == 0
    assert body["summary"]["total_allocated_l"] == 0.0
    assert "insufficient_resource_data" in body["constraints"]


def test_preview_does_not_create_a_command_or_publish_a_command(settings, db):
    with make_client(settings, db) as client:
        preview(client)
        preview(client)
        with client.app.state.database.session() as session:
            commands = list(session.scalars(select(CommandRecord)))
        bridge = client.app.state.mqtt_bridge

    assert commands == []
    assert getattr(bridge, "published", []) == []


def test_preview_consumes_real_urgency_results(settings, db):
    with make_client(settings, db) as client:
        # Without calibrated telemetry the urgency engine reports insufficient
        # data, and the allocator must not turn that into a zero score.
        urgency = client.get("/api/urgency").json()
        body = preview(client)

    urgency_nodes = {item["node_id"]: item for item in urgency["nodes"]}
    consumers = {item["node_id"]: item for item in body["consumers"]}
    for node_id in ("farm_a", "farm_b"):
        assert urgency_nodes[node_id]["status"] == "insufficient_data"
        assert consumers[node_id]["urgency_status"] == "insufficient_data"
        assert consumers[node_id]["reason"] == "insufficient_urgency_data"


def test_preview_follows_calibrated_telemetry(settings, db):
    with make_client(settings, db) as client:
        client.post(
            "/api/calibrations",
            json={
                "node_id": "farm_a",
                "sensor": "soil_moisture",
                "dry_reference_raw": 3200,
                "wet_reference_raw": 1300,
                "activate": True,
            },
        )
        client.app.state.ingest.handle_message(
            topic("farm_a", "telemetry"), encode(farm_telemetry(soil_raw=2310))
        )
        body = client.app.state.allocation.snapshot()

    farm_a = next(item for item in body["consumers"] if item["node_id"] == "farm_a")
    assert farm_a["current_moisture"] is not None
    assert farm_a["quality"] == "valid"
    # The urgency engine still lacks a trend and watering history, so the
    # allocator refuses to rank this farm.
    assert farm_a["reason"] == "insufficient_urgency_data"
    assert farm_a["allocated_litres"] == 0.0


def test_preview_event_is_published_once_when_unchanged(settings, db):
    class FakeEvents:
        def __init__(self) -> None:
            self.events: list[tuple[str, dict]] = []

        def publish(self, event, data) -> bool:  # noqa: ANN001
            self.events.append((event, dict(data)))
            return True

    events = FakeEvents()
    with make_client(settings, db) as client:
        service = client.app.state.allocation
        service.events = events
        service._signature = None
        service.refresh()
        service.refresh()

    previews = [item for item in events.events if item[0] == "allocation_preview"]
    assert len(previews) == 1
    assert previews[0][1]["execution_status"] == "NOT_EXECUTED"


def test_preview_is_deterministic_across_requests(settings, db):
    with make_client(settings, db) as client:
        first = preview(client)
        second = preview(client)

    assert first["plan_id"] == second["plan_id"]
    assert first["consumers"] == second["consumers"]
    assert first["budget"] == second["budget"]


def test_existing_s10_endpoints_still_work(settings, db):
    with make_client(settings, db) as client:
        urgency = client.get("/api/urgency")
        state = client.get("/api/state")
        analytics = client.get(
            "/api/analytics/series",
            params={"node_id": "farm_a", "metric": "soil_raw", "start": 0, "end": 60},
        )

    assert urgency.status_code == 200
    assert urgency.json()["count"] == 4
    assert state.status_code == 200
    assert state.json()["intelligence"]["urgency"]["available"] is True
    assert analytics.status_code == 200
