"""Shared test fixtures for backend tests. No live broker is used."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta

import pytest

from backend.app.calibration_service import CalibrationService
from backend.app.config import Settings
from backend.app.db import Database
from backend.app.event_bus import EventManager
from backend.app.ingest import IngestService
from backend.app.state import WorldState

T0 = datetime(2026, 1, 1, 12, 0, 0)


def farm_telemetry(
    node_id: str = "farm_a", seq: int = 0, uptime_s: int = 0, **overrides
) -> dict:
    payload = {
        "v": 1,
        "node_id": node_id,
        "seq": seq,
        "uptime_s": uptime_s,
        "soil_raw": 2310,
        "soil_temp_c": 24.1,
        "air_temp_c": 27.3,
        "humidity_pct": 58.0,
        "pump_on": False,
        "rssi": -61,
        "fw": "1.0.0",
        "err": [],
    }
    payload.update(overrides)
    return payload


def reservoir_telemetry(seq: int = 0, uptime_s: int = 0, **overrides) -> dict:
    payload = {
        "v": 1,
        "node_id": "reservoir",
        "seq": seq,
        "uptime_s": uptime_s,
        "dist_cm": 42.7,
        "lux": 18500,
        "rain_raw": 3980,
        "rssi": -58,
        "fw": "1.0.0",
        "err": [],
    }
    payload.update(overrides)
    return payload


def status_payload(state: str = "online", **overrides) -> dict:
    payload: dict = {"v": 1, "state": state}
    if state == "online":
        payload.update({"fw": "1.0.0", "ip": "10.0.0.5"})
    payload.update(overrides)
    return payload


def ack_payload(
    cmd_id: str = "c-1", node_id: str = "farm_a", state: str = "started", **overrides
) -> dict:
    payload = {
        "v": 1,
        "cmd_id": cmd_id,
        "node_id": node_id,
        "state": state,
        "pump_on": state in ("received", "started"),
    }
    if state == "rejected":
        payload["reason"] = "bad_format"
    payload.update(overrides)
    return payload


def topic(node_id: str, kind: str) -> str:
    return f"samanvay/irrigation/{node_id}/{kind}"


def encode(payload: dict | str) -> bytes:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return text.encode()


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        app_env="test",
        mqtt_host="127.0.0.1",
        mqtt_port=1883,
        mqtt_user="core",
        mqtt_password="test-password",
        mqtt_keepalive=30,
        mqtt_heartbeat_interval_s=5,
        mqtt_protocol="3.1.1",
        db_path=tmp_path / "samanvay.db",
        log_level="INFO",
    )


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database(tmp_path / "test.db")
    database.initialize()
    yield database
    database.dispose()


@pytest.fixture
def ingest(db) -> IngestService:
    return IngestService(db, clock=lambda: T0)


@pytest.fixture
def calibrations(db) -> CalibrationService:
    return CalibrationService(db, clock=lambda: T0)


@pytest.fixture
def world_state(settings) -> WorldState:
    return WorldState.from_settings(settings)


@pytest.fixture
def state_ingest(db, world_state) -> IngestService:
    return IngestService(db, clock=lambda: T0, state=world_state)


@pytest.fixture
def event_manager(world_state) -> EventManager:
    return EventManager(world_state, clock=lambda: 1000.0)


class FakeWebSocket:
    """Minimal WebSocket stand-in for event-manager tests."""

    def __init__(self, gate: asyncio.Event | None = None) -> None:
        self.sent: list[dict] = []
        self.accepted = False
        self.closed = False
        self.close_code: int | None = None
        self.gate = gate

    async def accept(self) -> None:
        self.accepted = True

    async def send_json(self, payload: dict) -> None:
        if self.gate is not None:
            await self.gate.wait()
        self.sent.append(payload)

    async def close(self, code: int = 1000) -> None:
        self.closed = True
        self.close_code = code


class ManualClock:
    """Datetime clock for state age tests."""

    def __init__(self, start: datetime = T0) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class FixedClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds
