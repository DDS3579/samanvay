"""S-13 API and service tests: simulation control, isolation and events."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.db import Database
from backend.app.main import create_app
from backend.app.simulation_service import SimulationError, SimulationService
from sim.runtime import LoopbackTransport


class Events:
    def __init__(self) -> None:
        self.items: list[tuple[str, dict]] = []

    def publish(self, event: str, data) -> bool:
        self.items.append((event, dict(data)))
        return True

    def names(self) -> list[str]:
        return [name for name, _ in self.items]


class StubBridge:
    def __init__(self) -> None:
        self.connected = False
        self.started = False
        self.stopped = False

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.stopped = True


def sim_settings(tmp_path: Path, **overrides) -> Settings:
    values = {
        "app_env": "simulation",
        "simulation_mode": True,
        "mqtt_host": "127.0.0.1",
        "mqtt_port": 18884,
        "mqtt_user": "core",
        "mqtt_password": "core-password",
        "sim_mqtt_host": "127.0.0.1",
        "sim_mqtt_port": 18884,
        "sim_user": "sim",
        "sim_password": "sim-password",
        "db_path": tmp_path / "samanvay_sim.db",
        "sim_db_path": tmp_path / "samanvay_sim.db",
        "hardware": "sim",
    }
    values.update(overrides)
    return Settings(**values)


def hardware_settings(tmp_path: Path) -> Settings:
    return Settings(
        app_env="test",
        mqtt_host="127.0.0.1",
        mqtt_port=1883,
        mqtt_user="core",
        mqtt_password="core-password",
        db_path=tmp_path / "samanvay.db",
    )


def make_service(tmp_path: Path, events: Events | None = None) -> SimulationService:
    return SimulationService(
        sim_settings(tmp_path),
        events=events,
        transport_factory=lambda scenario: LoopbackTransport(),
        state_publish_interval_s=0.01,
        wall_tick_s=10.0,
    )


# =====================================
# SERVICE
# =====================================


def test_hardware_mode_cannot_run_simulation(tmp_path):
    service = SimulationService(hardware_settings(tmp_path))
    status = service.status()
    assert status["simulation_mode"] is False
    assert status["available"] is False
    assert status["state"] == "unavailable"
    with pytest.raises(SimulationError) as excinfo:
        service.scenarios()
    assert excinfo.value.code == "SIMULATION_ONLY"
    for call in (
        lambda: service.start("heatwave"),
        lambda: service.pause(),
        lambda: service.resume(),
        lambda: service.stop(),
        lambda: service.reset(),
        lambda: service.set_speed(10),
        lambda: service.report(),
    ):
        with pytest.raises(SimulationError) as excinfo:
            call()
        assert excinfo.value.code == "SIMULATION_ONLY"
    assert service.runtime is None


def test_simulation_service_controls_and_validates(tmp_path):
    events = Events()
    service = make_service(tmp_path, events)
    try:
        assert len(service.scenarios()) == 10
        with pytest.raises(SimulationError) as excinfo:
            service.start("does_not_exist")
        assert excinfo.value.code == "INVALID_SCENARIO"
        with pytest.raises(SimulationError) as excinfo:
            service.start("heatwave", speed=0)
        assert excinfo.value.code == "INVALID_SPEED"
        with pytest.raises(SimulationError) as excinfo:
            service.start("heatwave", speed=61)
        assert excinfo.value.code == "INVALID_SPEED"
        with pytest.raises(SimulationError) as excinfo:
            service.start("heatwave", seed="abc")  # type: ignore[arg-type]
        assert excinfo.value.code == "INVALID_SEED"
        with pytest.raises(SimulationError) as excinfo:
            service.start("heatwave", seed=True)  # type: ignore[arg-type]
        assert excinfo.value.code == "INVALID_SEED"

        payload = service.start("heatwave", seed=42, speed=1)
        assert payload["state"] == "running"
        assert payload["run_id"] is not None
        assert payload["scenario_id"] == "heatwave"
        assert payload["provenance"] == "SIMULATED"
        assert payload["seed"] == 42
        assert payload["simulation_only"] is True
        run_id = payload["run_id"]

        with pytest.raises(SimulationError) as excinfo:
            service.start("drought")
        assert excinfo.value.code == "INVALID_STATE"

        paused = service.pause()
        assert paused["state"] == "paused" and paused["paused"] is True
        with pytest.raises(SimulationError) as excinfo:
            service.pause()
        assert excinfo.value.code == "INVALID_STATE"

        resumed = service.resume()
        assert resumed["state"] == "running"
        with pytest.raises(SimulationError) as excinfo:
            service.resume()
        assert excinfo.value.code == "INVALID_STATE"

        advanced = service.set_speed(30)
        assert advanced["speed"] == 30.0
        with pytest.raises(SimulationError) as excinfo:
            service.set_speed(100)
        assert excinfo.value.code == "INVALID_SPEED"

        stopped = service.stop()
        assert stopped["state"] == "stopped"
        with pytest.raises(SimulationError) as excinfo:
            service.start("heatwave")
        assert excinfo.value.code == "INVALID_STATE"
        report = service.report()
        assert report["run_id"] == run_id
        assert report["provenance"] == "SIMULATED"
        assert report["scenario_id"] == "heatwave"
        assert "reservoir_mass_balance" in report

        reset = service.reset()
        assert reset["state"] == "idle"
        assert reset["run_id"] is None
        with pytest.raises(SimulationError) as excinfo:
            service.report()
        assert excinfo.value.code == "NO_RUN"
        # Reset allows a fresh run with a new run ID.
        second = service.start("drought", speed=10)
        assert second["run_id"] != run_id
        service.stop()
    finally:
        service.shutdown()
    names = events.names()
    for expected in (
        "sim_started",
        "sim_paused",
        "sim_resumed",
        "sim_stopped",
        "sim_state",
        "sim_reset",
    ):
        assert expected in names
    # Fault events are only published when faults occur (none in heatwave).
    assert "sim_fault" not in names


def test_simulation_service_publishes_fault_events(tmp_path):
    events = Events()
    service = SimulationService(
        sim_settings(tmp_path),
        events=events,
        transport_factory=lambda scenario: LoopbackTransport(),
        state_publish_interval_s=0.01,
        wall_tick_s=10.0,
    )
    try:
        service.start("sensor_failure", seed=1, speed=1)
        service.advance_virtual(3700)
        service.stop()
    finally:
        service.shutdown()
    fault_events = [data for name, data in events.items if name == "sim_fault"]
    assert fault_events
    assert any(item.get("transition") == "injected" for item in fault_events)
    assert all(item.get("fault", {}).get("provenance") == "simulated" for item in fault_events)


def test_simulation_reports_invalid_state_transitions(tmp_path):
    service = make_service(tmp_path)
    try:
        for call in (service.pause, service.resume, service.stop, service.reset):
            with pytest.raises(SimulationError) as excinfo:
                call()
            assert excinfo.value.code == "NO_RUN"
    finally:
        service.shutdown()


# =====================================
# HTTP API
# =====================================


def test_status_endpoint_in_hardware_mode_and_control_endpoints_refused(tmp_path):
    hardware_db = tmp_path / "hardware.db"
    database = Database(hardware_db)
    app = create_app(
        settings=hardware_settings(tmp_path),
        database=database,
        bridge_factory=lambda settings, ingest: StubBridge(),
        alert_monitor_enabled=False,
    )
    with TestClient(app) as client:
        status = client.get("/api/sim/status")
        assert status.status_code == 200
        body = status.json()
        assert body["simulation_mode"] is False
        assert body["available"] is False
        assert body["simulation_only"] is True

        scenarios = client.get("/api/sim/scenarios")
        assert scenarios.status_code == 403
        assert scenarios.json()["code"] == "SIMULATION_ONLY"

        start = client.post("/api/sim/start", json={"scenario_id": "heatwave"})
        assert start.status_code == 403
        assert start.json()["code"] == "SIMULATION_ONLY"

        for path in ("/api/sim/pause", "/api/sim/resume", "/api/sim/stop", "/api/sim/reset"):
            response = client.post(path)
            assert response.status_code == 403
            assert response.json()["code"] == "SIMULATION_ONLY"
        speed = client.post("/api/sim/speed", json={"speed": 10})
        assert speed.status_code == 403

        assert app.state.simulation.runtime is None
        # Hardware deployment state remains on its own database.
        assert app.state.database.path == hardware_db
        assert not (tmp_path / "samanvay_sim.db").exists()


def test_simulation_api_full_lifecycle_uses_isolated_database(tmp_path):
    sim_db = tmp_path / "samanvay_sim.db"
    database = Database(sim_db)
    app = create_app(
        settings=sim_settings(tmp_path),
        database=database,
        bridge_factory=lambda settings, ingest: StubBridge(),
        alert_monitor_enabled=False,
    )
    with TestClient(app) as client:
        service = SimulationService(
            sim_settings(tmp_path),
            events=app.state.event_manager,
            transport_factory=lambda scenario: LoopbackTransport(),
            state_publish_interval_s=0.01,
            wall_tick_s=10.0,
        )
        app.state.simulation = service
        try:
            status = client.get("/api/sim/status")
            assert status.status_code == 200
            assert status.json()["simulation_mode"] is True
            assert status.json()["state"] == "idle"

            scenarios = client.get("/api/sim/scenarios")
            assert scenarios.status_code == 200
            body = scenarios.json()
            assert body["count"] == 10
            assert {item["id"] for item in body["scenarios"]} == {
                "normal_week",
                "drought",
                "heatwave",
                "rain_forecast",
                "sensor_failure",
                "reservoir_depletion",
                "reservoir_drought",
                "reservoir_refill",
                "reservoir_no_consumption",
                "reservoir_sensor_failure",
            }
            assert all(item["provenance"] == "SIMULATED" for item in body["scenarios"])

            invalid = client.post("/api/sim/start", json={"scenario_id": "missing"})
            assert invalid.status_code == 400
            assert invalid.json()["code"] == "INVALID_SCENARIO"
            bad_speed = client.post(
                "/api/sim/start", json={"scenario_id": "heatwave", "speed": 61}
            )
            assert bad_speed.status_code == 400
            assert bad_speed.json()["code"] == "INVALID_SPEED"

            started = client.post(
                "/api/sim/start",
                json={"scenario_id": "heatwave", "seed": 11, "speed": 10},
            )
            assert started.status_code == 200
            started_body = started.json()
            assert started_body["state"] == "running"
            assert started_body["run_id"] is not None
            assert started_body["provenance"] == "SIMULATED"
            assert started_body["active_nodes"] == ["farm_a", "farm_b", "reservoir"]
            assert started_body["reservoir"]["volume_l"] >= 0
            assert started_body["reservoir"]["geometry"] == "constant_cross_section"
            assert "air_temp_c" in started_body["weather"]

            again = client.post("/api/sim/start", json={"scenario_id": "heatwave"})
            assert again.status_code == 409

            paused = client.post("/api/sim/pause")
            assert paused.status_code == 200
            assert paused.json()["state"] == "paused"
            resumed = client.post("/api/sim/resume")
            assert resumed.status_code == 200
            assert resumed.json()["state"] == "running"
            speed = client.post("/api/sim/speed", json={"speed": 60})
            assert speed.status_code == 200
            assert speed.json()["speed"] == 60.0

            stopped = client.post("/api/sim/stop")
            assert stopped.status_code == 200
            assert stopped.json()["state"] == "stopped"
            report = client.get("/api/sim/report")
            assert report.status_code == 200
            assert report.json()["provenance"] == "SIMULATED"
            assert report.json()["run_id"] == started_body["run_id"]

            reset = client.post("/api/sim/reset")
            assert reset.status_code == 200
            assert reset.json()["state"] == "idle"
            assert reset.json()["run_id"] is None

            # No command dispatch endpoint exists on the API.
            assert client.post("/api/commands").status_code == 405
            assert client.post("/api/sim/commands").status_code == 404
        finally:
            service.shutdown()

    # Backend database is the isolated simulation file, not the hardware path.
    assert app.state.database is not None
    assert sim_db.exists()
    assert not (tmp_path / "data" / "samanvay.db").exists()


def test_ws_event_types_include_simulation_events():
    from backend.app.event_bus import EVENT_TYPES

    for name in (
        "sim_state",
        "sim_started",
        "sim_paused",
        "sim_resumed",
        "sim_stopped",
        "sim_fault",
        "sim_reset",
    ):
        assert name in EVENT_TYPES
