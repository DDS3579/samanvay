"""S-20 tests: reservoir measurement, net flow, volume mapping, forecast, S-15, sim."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from backend.app.calibration_service import CalibrationService
from backend.app.control_service import ControlService, DroughtConfig
from backend.app.db import Database
from backend.app.forecast.reservoir import (
    ForecastConfig,
    ReservoirForecastService,
    ReservoirVolumeMapping,
    VolumeMappingPoint,
    load_forecast_config,
)
from backend.app.ingest import IngestService
from backend.app.main import create_app
from backend.app.models import CommandRecord, Reading
from backend.app.state import WorldState
from backend.tests.conftest import (
    T0,
    ManualClock,
    encode,
    reservoir_telemetry,
    topic,
)
from sim.runtime import SimulationRuntime
from sim.scenarios import load_scenario

BASE = T0.replace(tzinfo=UTC).timestamp()


def naive(epoch: float) -> datetime:
    return datetime.fromtimestamp(epoch, UTC).replace(tzinfo=None)


def dist_for_level(level_pct: float) -> float:
    return 200.0 - (level_pct / 100.0) * 180.0


def mapping(version: str = "geom-v1") -> ReservoirVolumeMapping:
    return ReservoirVolumeMapping(
        reservoir_id="reservoir",
        version=version,
        points=(
            VolumeMappingPoint(0.0, 0.0),
            VolumeMappingPoint(50.0, 250.0),
            VolumeMappingPoint(100.0, 500.0),
        ),
    )


def cfg(
    *,
    floor: float = 15.0,
    horizon: float = 48.0,
    min_dep: float = 0.1,
    volume_mapping: ReservoirVolumeMapping | None = None,
    error: str | None = None,
    mapping_error: str | None = None,
) -> ForecastConfig:
    return ForecastConfig(
        reservoir_id="reservoir",
        reserve_floor_pct=floor,
        reserve_floor_source="min_level_pct",
        horizon_h=horizon,
        window_s=3600.0,
        min_depletion_pp_per_h=min_dep,
        volume_mapping=volume_mapping,
        error=error,
        mapping_error=mapping_error
        or ("VOLUME_MAPPING_NOT_CONFIGURED" if volume_mapping is None else None),
        pack_version="test",
    )


def add_reading(
    db: Database,
    epoch: float,
    level: float | None,
    *,
    quality: str = "valid",
    calibrated: bool = True,
    unit: str | None = "%",
    version: int | None = 1,
) -> None:
    with db.session() as session:
        session.add(
            Reading(
                ts=naive(epoch),
                node_id="reservoir",
                metric="dist_cm",
                raw=dist_for_level(level) if level is not None else None,
                value=level,
                unit="%" if calibrated else "cm",
                quality=quality,
                raw_unit="cm",
                calibrated=calibrated,
                calibrated_value=level if calibrated else None,
                calibrated_unit=unit if calibrated else None,
                calibration_id="cal-s20" if calibrated else None,
                calibration_version=version if calibrated else None,
            )
        )


class Events:
    def __init__(self) -> None:
        self.rows: list[tuple[str, dict]] = []

    def publish(self, event: str, data) -> bool:
        self.rows.append((event, dict(data)))
        return True


def make_service(db, settings, **kwargs):
    state = WorldState.from_settings(settings)
    clock = ManualClock(T0)
    events = Events()
    service = ReservoirForecastService(
        db,
        state,
        clock=lambda: clock.now,
        events=events,
        config_loader=kwargs.pop("config_loader", lambda _p, _r: cfg()),
        **kwargs,
    )
    return service, state, clock, events


def seed_linear(
    db: Database,
    *,
    start_level: float,
    rate_pp_h: float,
    minutes: int = 60,
    step_s: float = 60.0,
    end_epoch: float | None = None,
) -> float:
    end = BASE + minutes * 60.0 if end_epoch is None else end_epoch
    window_start = end - minutes * 60.0
    count = int(minutes * 60.0 / step_s) + 1
    for index in range(count):
        epoch = window_start + index * step_s
        elapsed_h = (epoch - window_start) / 3600.0
        level = start_level - rate_pp_h * elapsed_h
        add_reading(db, epoch, level)
    return end


# =====================================
# MEASUREMENT / FORECAST
# =====================================


def test_positive_depletion_forecast_formula_and_units(db, settings):
    end = seed_linear(db, start_level=60.0, rate_pp_h=4.0, minutes=60)
    service, *_ = make_service(db, settings)
    payload = service.forecast(now=end)
    assert payload["available"] is True
    assert payload["status"] == "valid"
    assert payload["reserve_floor_pct"] == 15.0
    assert payload["volume_basis"] == "percentage"
    assert payload["litres_per_hour"] is None
    assert payload["volume_mapping"]["available"] is False
    assert payload["net_depletion_rate_pp_per_hour"] == pytest.approx(4.0, abs=0.05)
    assert payload["current_level_pct"] == pytest.approx(56.0, abs=0.1)
    assert payload["time_to_floor_hours"] == pytest.approx((56.0 - 15.0) / 4.0, abs=0.2)
    assert payload["crossing_timestamp"] is not None
    assert payload["sample_count"] >= 4
    assert payload["confidence"] in ("medium", "high")
    assert payload["predicts_reserve_breach_before_refill"] is True
    assert payload["no_known_refill"] is True
    assert payload["expected_refill"]["status"] == "UNKNOWN"


def test_stable_reservoir_has_no_countdown(db, settings):
    end = seed_linear(db, start_level=50.0, rate_pp_h=0.0, minutes=60)
    service, *_ = make_service(db, settings)
    payload = service.forecast(now=end)
    assert payload["available"] is True
    assert payload["status"] == "stable"
    assert payload["time_to_floor_hours"] is None
    assert payload["predicts_reserve_breach_before_refill"] is False


def test_increasing_reservoir_has_no_countdown(db, settings):
    end = seed_linear(db, start_level=50.0, rate_pp_h=-2.0, minutes=60)
    service, *_ = make_service(db, settings)
    payload = service.forecast(now=end)
    assert payload["status"] == "increasing"
    assert payload["time_to_floor_hours"] is None
    assert payload["net_depletion_rate_pp_per_hour"] < 0


def test_reserve_floor_reached(db, settings):
    end = seed_linear(db, start_level=18.0, rate_pp_h=4.0, minutes=60)
    service, *_ = make_service(db, settings)
    payload = service.forecast(now=end)
    assert payload["status"] == "reserve_floor_reached"
    assert payload["time_to_floor_hours"] == 0.0
    assert payload["predicts_reserve_breach_before_refill"] is True


def test_beyond_horizon_reported_separately(db, settings):
    end = seed_linear(db, start_level=95.0, rate_pp_h=0.5, minutes=60)
    service, *_ = make_service(db, settings, config_loader=lambda _p, _r: cfg(horizon=24.0))
    payload = service.forecast(now=end)
    assert payload["status"] == "beyond_horizon"
    assert payload["horizon_exceeded"] is True
    assert payload["time_to_floor_hours"] > 24.0
    assert payload["confidence"] == "low"
    assert payload["predicts_reserve_breach_before_refill"] is False


def test_missing_observations_unavailable(db, settings):
    service, *_ = make_service(db, settings)
    payload = service.forecast(now=BASE)
    assert payload["available"] is False
    assert payload["reason"] == "NO_RESERVOIR_OBSERVATIONS"
    assert payload["time_to_floor_hours"] is None


def test_stale_observation_unavailable(db, settings):
    add_reading(db, BASE - 600.0, 50.0)
    service, *_ = make_service(db, settings)
    payload = service.forecast(now=BASE)
    assert payload["available"] is False
    assert payload["stale"] is True
    assert payload["reason"] == "RESERVOIR_STALE"
    assert payload["time_to_floor_hours"] is None


def test_invalid_and_out_of_range_and_uncalibrated(db, settings):
    for kwargs, expected in (
        ({"quality": "bad"}, "RESERVOIR_OUT_OF_RANGE"),
        ({"calibrated": False}, "RESERVOIR_UNCALIBRATED"),
        ({"unit": "raw"}, "RESERVOIR_UNCALIBRATED"),
    ):
        db2 = Database(db.path.with_name(f"{db.path.stem}-{expected}.db"))
        db2.initialize()
        if expected == "RESERVOIR_OUT_OF_RANGE":
            add_reading(db2, BASE, 120.0, quality="valid")
        else:
            add_reading(db2, BASE, 50.0, **kwargs)
        service, *_ = make_service(db2, settings)
        payload = service.forecast(now=BASE)
        assert payload["available"] is False
        assert payload["reason"] == expected
        assert payload["time_to_floor_hours"] is None
        db2.dispose()
    add_reading(db, BASE, 50.0, quality="bad")
    service, *_ = make_service(db, settings)
    assert service.forecast(now=BASE)["available"] is False


def test_insufficient_history_unavailable(db, settings):
    end = BASE + 300.0
    for index in range(3):
        add_reading(db, end - index * 60.0, 50.0 - index)
    service, *_ = make_service(db, settings)
    payload = service.forecast(now=end)
    assert payload["available"] is False
    assert payload["reason"] == "INSUFFICIENT_HISTORY"
    assert payload["input_timestamp"] is not None


def test_irregular_timestamps_and_noisy_levels(db, settings):
    end = BASE + 3600.0
    rng = __import__("random").Random(7)
    start = end - 3600.0
    epochs = [start, end - 3000, end - 2400, end - 1900, end - 1200, end - 700, end - 350, end]
    for epoch in epochs:
        true = 60.0 - 4.0 * ((epoch - start) / 3600.0)
        add_reading(db, epoch, true + rng.gauss(0.0, 0.25))
    service, *_ = make_service(db, settings)
    payload = service.forecast(now=end)
    assert payload["available"] is True
    assert payload["status"] == "valid"
    assert payload["net_depletion_rate_pp_per_hour"] == pytest.approx(4.0, abs=0.5)


def test_unstable_trend_unavailable(db, settings):
    end = BASE + 3600.0
    levels = [60, 20, 62, 18, 64, 15, 66, 12, 68, 10, 70]
    for index, level in enumerate(levels):
        add_reading(db, end - (len(levels) - 1 - index) * 300.0, float(level))
    service, *_ = make_service(db, settings)
    payload = service.forecast(now=end)
    assert payload["available"] is False
    assert payload["reason"] == "UNSTABLE_TREND"
    assert payload["time_to_floor_hours"] is None


@pytest.mark.parametrize(
    "override, expected",
    [
        ({"error": "INVALID_RESERVE_FLOOR"}, "INVALID_RESERVE_FLOOR"),
        ({"error": "INVALID_HORIZON"}, "INVALID_HORIZON"),
        ({"floor": 105.0}, "INVALID_RESERVE_FLOOR"),
    ],
)
def test_invalid_configuration_unavailable(db, settings, override, expected):
    service, *_ = make_service(db, settings, config_loader=lambda _p, _r: cfg(**override))
    payload = service.forecast(now=BASE)
    assert payload["available"] is False
    if expected == "INVALID_RESERVE_FLOOR" and override.get("floor") == 105.0:
        assert payload["reason"] == "INVALID_RESERVE_FLOOR"
    else:
        assert payload["reason"] == expected


# =====================================
# PUMP ATTRIBUTION / DOUBLE COUNTING
# =====================================


def add_command(
    db: Database,
    cmd_id: str,
    *,
    started: float,
    completed: float | None,
    duration_s: int | None = 60,
    lifecycle: str = "DONE",
    node_id: str = "farm_a",
) -> None:
    with db.session() as session:
        session.add(
            CommandRecord(
                cmd_id=cmd_id,
                ts=naive(started),
                node_id=node_id,
                actuator="pump",
                command="on",
                duration_s=duration_s,
                state="done",
                lifecycle_status=lifecycle,
                started_at=naive(started),
                completed_at=naive(completed) if completed is not None else None,
                completed=False if completed is None else None,
            )
        ) if False else session.add(
            CommandRecord(
                cmd_id=cmd_id,
                ts=naive(started),
                node_id=node_id,
                actuator="pump",
                command="on",
                duration_s=duration_s,
                state="done",
                lifecycle_status=lifecycle,
                started_at=naive(started),
                completed_at=naive(completed) if completed is not None else None,
            )
        )


def test_pump_attribution_completed_only_and_no_double_count(db, settings):
    end = seed_linear(db, start_level=60.0, rate_pp_h=4.0, minutes=60)
    start = end - 3600.0
    add_command(db, "done-1", started=start + 300, completed=start + 360, duration_s=60)
    add_command(db, "queued-1", started=start + 400, completed=None, lifecycle="QUEUED")
    add_command(db, "rejected-1", started=start + 500, completed=None, lifecycle="REJECTED")
    add_command(db, "badtime-1", started=start + 600, completed=start + 700, duration_s=30)
    service, *_ = make_service(db, settings)
    payload = service.forecast(now=end)
    pump = payload["pump"]
    assert pump["completed_commands"] == 1
    assert pump["incomplete_commands_ignored"] == 3
    assert pump["gross_consumption_l"] == pytest.approx(0.06 * 60.0, abs=0.01)
    assert pump["litres_per_hour"] == pytest.approx(3.6, abs=0.01)
    assert pump["attribution"][0]["command_id"] == "done-1"
    assert pump["double_counting_prevented"] is True
    assert pump["counted_in_depletion_rate"] is False
    # Measured rate is unchanged by pump volume (no added consumption).
    assert payload["net_depletion_rate_pp_per_hour"] == pytest.approx(4.0, abs=0.05)
    assert payload["litres_per_hour"] is None


def test_pump_crosscheck_with_mapping_and_refill_aware_decision(db, settings):
    end = seed_linear(db, start_level=60.0, rate_pp_h=4.0, minutes=60)
    start = end - 3600.0
    add_command(db, "done-1", started=start + 300, completed=start + 360, duration_s=60)
    service, *_ = make_service(
        db,
        settings,
        config_loader=lambda _p, _r: cfg(volume_mapping=mapping()),
        refill_provider=lambda **_: {
            "available": True,
            "expected_refill_at": end + 3600,
            "source": "configured_schedule",
            "evidence": "fixture",
        },
    )
    payload = service.forecast(now=end)
    assert payload["volume_basis"] == "litres"
    assert payload["litres_per_hour"] == pytest.approx(20.0, abs=0.5)
    assert payload["volume_mapping"]["version"] == "geom-v1"
    cross = payload["pump"]["crosscheck"]
    assert cross["available"] is True
    assert cross["observed_level_drop_pp"] == pytest.approx(4.0, abs=0.05)
    assert cross["expected_pump_consumption_l"] == pytest.approx(3.6, abs=0.01)
    assert cross["disagreement_l"] > 0
    assert payload["expected_refill"]["status"] == "AVAILABLE"
    assert payload["expected_refill"]["source"] == "configured_schedule"
    # Refill at +1h is before the ~11h crossing: no drought decision.
    assert payload["predicts_reserve_breach_before_refill"] is False
    assert payload["decision_reason"] == "REFILL_EXPECTED_BEFORE_BREACH"


def test_unknown_flow_calibration_explicit(db, settings):
    end = seed_linear(db, start_level=60.0, rate_pp_h=4.0, minutes=60)
    start = end - 3600.0
    add_command(db, "done-1", started=start + 300, completed=start + 360, node_id="farm_c")
    # farm_c is not active; no flow calibration. Add an active command with a
    # temporarily uncalibrated policy by using a fake policy error via unknown node.
    service, state, *_ = make_service(db, settings)
    state.active_farm_ids = list(state.active_farm_ids) + ["farm_c"]
    payload = service.forecast(now=end)
    pump = payload["pump"]
    assert pump["unknown_flow_commands"] == 1
    assert pump["gross_consumption_l"] is None
    assert pump["gross_consumption_complete"] is False
    assert pump["attribution"][0]["reason"] == "UNKNOWN_FLOW_CALIBRATION"


def test_no_consumption_no_false_countdown(db, settings):
    end = seed_linear(db, start_level=50.0, rate_pp_h=0.0, minutes=60)
    service, *_ = make_service(db, settings)
    payload = service.forecast(now=end)
    assert payload["time_to_floor_hours"] is None
    assert payload["pump"]["completed_commands"] == 0
    assert payload["drought_decision"] is False


# =====================================
# VOLUME CALIBRATION
# =====================================


def test_volume_mapping_interpolation_and_extrapolation_rejected():
    m = mapping("v9")
    assert m.volume_l(50.0) == pytest.approx(250.0)
    assert m.volume_l(25.0) == pytest.approx(125.0)
    assert m.version == "v9" and m.reservoir_id == "reservoir"
    with pytest.raises(ValueError, match="EXTRAPOLATION_REJECTED"):
        m.volume_l(101.0)
    with pytest.raises(ValueError, match="EXTRAPOLATION_REJECTED"):
        m.volume_l(-1.0)


def test_active_pack_default_has_no_volume_mapping():
    config = load_forecast_config("irrigation", "reservoir")
    assert config.error is None
    assert config.reserve_floor_pct == 15.0
    assert config.reserve_floor_source == "min_level_pct"
    assert config.volume_mapping is None
    assert config.mapping_error == "VOLUME_MAPPING_NOT_CONFIGURED"


def test_invalid_mapping_config_rejected(tmp_path, monkeypatch):
    from backend.app.forecast import reservoir as reservoir_module

    packs = tmp_path / "packs"
    packs.mkdir()
    (packs / "bad.yaml").write_text(
        """
version: 1
resource:
  unit: litres
  capacity: 50
  reserve_floor: 5
  min_level_pct: 15
  volume_mapping:
    reservoir_id: reservoir
    version: geometry-v1
    geometry: unsupported_cone
    points:
      - {level_pct: 0, volume_l: 0}
      - {level_pct: 100, volume_l: 500}
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(reservoir_module, "REPO_ROOT", tmp_path)
    config = load_forecast_config("bad", "reservoir")
    assert config.volume_mapping is None
    assert config.mapping_error == "UNSUPPORTED_VOLUME_GEOMETRY"
    payload = ReservoirForecastService(
        None,  # type: ignore[arg-type]
        WorldState.from_settings(
            __import__("backend.app.config", fromlist=["Settings"]).Settings()
        ),
        config_loader=lambda _p, _r: config,
    ).forecast(now=BASE)
    assert payload["volume_basis"] == "percentage"
    assert payload["volume_mapping"]["available"] is False
    assert payload["volume_mapping"]["reason"] == "UNSUPPORTED_VOLUME_GEOMETRY"


def test_percentage_only_never_has_litres(db, settings):
    end = seed_linear(db, start_level=60.0, rate_pp_h=4.0, minutes=60)
    service, *_ = make_service(db, settings)
    payload = service.forecast(now=end)
    assert payload["volume_basis"] == "percentage"
    assert payload["litres_per_hour"] is None
    assert payload["volume_mapping"]["available"] is False


# =====================================
# S-15 INTEGRATION
# =====================================


class Harness:
    def __init__(self, db, settings, *, service_config=None):
        self.db = db
        self.settings = settings
        self.clock = ManualClock(T0)
        self.state = WorldState.from_settings(settings)
        self.events = Events()
        self.calibrations = CalibrationService(db, clock=lambda: self.clock.now)
        self.calibrations.create_revision(
            node_id="reservoir",
            sensor="reservoir_level",
            parameters={"empty_distance_cm": 200.0, "full_distance_cm": 20.0},
            activate=True,
        )
        self.ingest = IngestService(
            db,
            clock=lambda: self.clock.now,
            state=self.state,
            reserved_node_ids=self.state.reserved_farm_ids,
            calibrations=self.calibrations,
        )
        self.service = ReservoirForecastService(
            db,
            self.state,
            clock=lambda: self.clock.now,
            events=self.events,
            config_loader=service_config or (lambda _p, _r: cfg(horizon=48.0)),
        )
        self.control = ControlService(
            db,
            self.state,
            events=self.events,
            clock=lambda: self.clock.now,
            drought_config_loader=lambda _p: DroughtConfig(
                pack="irrigation",
                activation_pct=30.0,
                reserve_floor_l=None,
                reserve_source=None,
            ),
            forecast=self.service,
            initialize_safe_defaults=True,
            initial_mode="AUTO",
            provenance="SIMULATED",
        )
        self.service.set_control(self.control)
        self._seq = 0

    def send(self, level: float, advance_s: float = 60.0) -> None:
        self.clock.advance(advance_s)
        self._seq += 1
        self.ingest.handle_message(
            topic("reservoir", "telemetry"),
            encode(reservoir_telemetry(seq=self._seq, dist_cm=dist_for_level(level))),
        )


def test_s15_valid_forecast_triggers_early_drought_before_refill(db, settings):
    env = Harness(db, settings)
    # Start at 45%, fall 4 pp/h to ~41%: still well above 30% fallback.
    for index in range(11):
        env.send(45.0 - 4.0 * index / 60.0 * 1.0)
    state = env.control.evaluate_drought()
    forecast = env.service.forecast()
    assert forecast["current_level_pct"] > 30.0
    assert forecast["predicts_reserve_breach_before_refill"] is True
    assert state["active"] is True
    assert state["activation_source"] == "S20_FORECAST"
    assert state["forecast_status"] == "AVAILABLE"
    assert state["critical_only"] is True
    assert state["reserve_escalation_status"] == "CONFIGURATION_INCOMPLETE"
    assert state["evidence"]["forecast"]["status"] == "valid"
    assert state["evidence"]["forecast"]["time_to_floor_hours"] > 0
    # Repeated cycles do not create duplicate transitions or alerts.
    before = (
        env.events.rows.count(("drought_mode_changed", env.events.rows[-1][1]))
        if env.events.rows
        else 0
    )
    names_before = [n for n, _ in env.events.rows].count("drought_mode_changed")
    env.control.evaluate_drought()
    env.control.evaluate_drought()
    assert [n for n, _ in env.events.rows].count("drought_mode_changed") == names_before
    assert before >= 0


def test_s15_invalid_forecast_does_not_masquerade_valid(db, settings):
    env = Harness(db, settings)
    env.ingest.handle_message(
        topic("reservoir", "telemetry"),
        encode(reservoir_telemetry(seq=1, dist_cm=dist_for_level(20.0))),
    )
    # Age telemetry beyond freshness so forecast is stale.
    env.clock.advance(300)
    state = env.control.evaluate_drought()
    assert state["forecast_status"] == "UNKNOWN"
    assert state["active"] is False
    assert state["activation_source"] is None
    assert state["forecast_reason"] == "RESERVOIR_STALE"
    # Forecaster never issues pump commands.
    assert not any(name in ("command_update", "command") for name, _ in env.events.rows)


def test_s15_manual_release_rules_preserved(db, settings):
    env = Harness(db, settings)
    for index in range(11):
        env.send(45.0 - 4.0 * index / 60.0)
    assert env.control.evaluate_drought()["active"] is True
    state = env.control.deactivate_drought(confirm=True, reason="operator check", actor="alice")
    assert state["active"] is False
    assert state["operator_suppressed"] is True
    assert state["effective_reserve_floor_l"] is None
    assert env.control.evaluate_drought()["active"] is False


def test_s15_no_known_refill_conservative_decision(db, settings):
    env = Harness(db, settings)
    for index in range(11):
        env.send(45.0 - 4.0 * index / 60.0)
    forecast = env.service.forecast()
    assert forecast["decision_reason"] == "BREACH_BEFORE_UNKNOWN_REFILL"
    assert forecast["no_known_refill"] is True
    assert forecast["expected_refill"]["status"] == "UNKNOWN"


def test_websocket_events_change_only(db, settings):
    end = seed_linear(db, start_level=60.0, rate_pp_h=4.0, minutes=60)
    service, *_ = make_service(db, settings)
    first = service.refresh(now=end)
    assert first["status"] == "valid"
    assert [n for n, _ in service.events.rows] == ["reservoir_forecast_update"]
    service.refresh(now=end)
    assert len(service.events.rows) == 1
    # New observation changes signature -> one more event.
    add_reading(db, end + 30.0, 57.5)
    service.refresh(now=end + 30.0)
    assert len(service.events.rows) == 2
    assert service.events.rows[0][0] == "reservoir_forecast_update"


# =====================================
# API
# =====================================


class FakeBridge:
    def start(self):
        pass

    def stop(self):
        pass


def test_reservoir_forecast_api_equivalent(settings, db):
    app = create_app(settings=settings, database=db, bridge_factory=lambda s, i: FakeBridge())
    with TestClient(app) as client:
        response = client.get("/api/forecast/reservoir")
        assert response.status_code == 200
        body = response.json()
        for key in (
            "reservoir_id",
            "current_level_pct",
            "reserve_floor_pct",
            "net_depletion_rate_pp_per_hour",
            "net_depletion_rate_unit",
            "litres_per_hour",
            "time_to_floor_hours",
            "crossing_timestamp",
            "expected_refill",
            "data_quality",
            "status",
            "confidence",
            "method",
            "input_timestamp",
            "last_update",
            "drought",
        ):
            assert key in body
        assert body["status"] == "unavailable"
        assert body["volume_basis"] == "percentage"
        assert body["litres_per_hour"] is None
        assert "exception" not in response.text.lower()


# =====================================
# SIMULATOR SCENARIOS
# =====================================


def _run_scenario(scenario_id: str, seconds: float, *, pump_commands: bool = False):
    scenario = load_scenario(scenario_id)
    runtime = SimulationRuntime(scenario, speed=1)
    runtime.start()
    elapsed = 0
    while elapsed < seconds:
        step = min(30.0, seconds - elapsed)
        if pump_commands and elapsed % 60 == 0:
            runtime.deliver(
                "samanvay/irrigation/farm_a/cmd",
                f'{{"v":1,"cmd_id":"sim-a-{int(elapsed)}","node_id":"farm_a",'
                '"actuator":"pump","command":"on","duration_s":10}',
            )
            runtime.deliver(
                "samanvay/irrigation/farm_b/cmd",
                f'{{"v":1,"cmd_id":"sim-b-{int(elapsed)}","node_id":"farm_b",'
                '"actuator":"pump","command":"on","duration_s":10}',
            )
        runtime.advance_virtual(step)
        elapsed += step
    return runtime


def _replay_to_service(db, settings, runtime, *, now_epoch: float, service_config=None):
    service, _state, _clock = _build_replay(
        db, settings, runtime, now_epoch=now_epoch, service_config=service_config
    )
    return service.forecast(now=now_epoch)


def _build_replay(db, settings, runtime, *, now_epoch: float, service_config=None):
    clock = ManualClock(T0)
    state = WorldState.from_settings(settings)
    calibrations = CalibrationService(db, clock=lambda: clock.now)
    calibrations.create_revision(
        node_id="reservoir",
        sensor="reservoir_level",
        parameters={"empty_distance_cm": 200.0, "full_distance_cm": 20.0},
        activate=True,
    )
    ingest = IngestService(
        db,
        clock=lambda: clock.now,
        state=state,
        reserved_node_ids=state.reserved_farm_ids,
        calibrations=calibrations,
    )
    seq = 0
    start = runtime.start_epoch_s
    seen = 0
    messages = runtime.published
    for message in messages:
        topic_name = message["topic"]
        if not topic_name.endswith("/telemetry"):
            continue
        node_id = topic_name.split("/")[-2]
        if node_id != "reservoir":
            continue
        payload = __import__("json").loads(message["payload"])
        seq = max(seq, int(payload.get("seq", seq)) + 1)
        clock.now = datetime.fromtimestamp(
            start + min(now_epoch - start, now_epoch - start), UTC
        ).replace(tzinfo=None)
        # Use a monotonic replay time derived from the scenario start and telemetry seq.
        ts = start + (seen * runtime.scenario.reservoir_interval_s)
        seen += 1
        clock.now = naive(ts)
        ingest.handle_message(topic_name, encode(payload))
    clock.now = naive(now_epoch)
    service = ReservoirForecastService(
        db,
        state,
        clock=lambda: clock.now,
        config_loader=service_config or (lambda _p, _r: cfg()),
    )
    return service, state, clock


def test_sim_scenario_normal_depletion_forecast(db, settings):
    runtime = _run_scenario("reservoir_depletion", 3600.0, pump_commands=True)
    assert runtime.reservoir.tank.volume_l < 275.0
    payload = _replay_to_service(db, settings, runtime, now_epoch=runtime.start_epoch_s + 3595.0)
    assert payload["available"] is True
    assert payload["status"] in ("valid", "beyond_horizon")
    assert payload["net_depletion_rate_pp_per_hour"] > 0
    assert payload["time_to_floor_hours"] is not None


def test_sim_scenario_drought_early_activation(db, settings):
    runtime = _run_scenario("reservoir_drought", 660.0, pump_commands=True)
    endpoint = runtime.start_epoch_s + 655.0
    payload = _replay_to_service(db, settings, runtime, now_epoch=endpoint)
    # Level stays above 30 while forecast expects a reserve-floor breach.
    assert payload["available"] is True
    assert payload["current_level_pct"] > 30.0
    assert payload["predicts_reserve_breach_before_refill"] is True


def test_sim_scenario_drought_activates_s15_before_30_fallback(db, settings):
    runtime = _run_scenario("reservoir_drought", 660.0, pump_commands=True)
    endpoint = runtime.start_epoch_s + 655.0
    service, state, clock = _build_replay(db, settings, runtime, now_epoch=endpoint)
    events = Events()
    service.events = events
    control = ControlService(
        db,
        state,
        events=events,
        clock=lambda: clock.now,
        drought_config_loader=lambda _p: DroughtConfig(
            pack="irrigation", activation_pct=30.0, reserve_floor_l=None, reserve_source=None
        ),
        forecast=service,
        initialize_safe_defaults=True,
        initial_mode="AUTO",
        provenance="SIMULATED",
    )
    service.set_control(control)
    state_drought = control.evaluate_drought()
    forecast = service.forecast(now=endpoint)
    assert forecast["current_level_pct"] > 30.0
    assert state_drought["active"] is True
    assert state_drought["activation_source"] == "S20_FORECAST"
    assert state_drought["critical_only"] is True
    assert state_drought["forecast_status"] == "AVAILABLE"
    assert "drought_mode_changed" in [name for name, _ in events.rows]


def test_sim_scenario_refill_changes_trend(db, settings):
    runtime = _run_scenario("reservoir_refill", 7200.0, pump_commands=False)
    # Refill starts at 3600s for 3600s, adding 360 L to the tank.
    assert runtime.reservoir.tank.volume_l > 200.0
    payload = _replay_to_service(db, settings, runtime, now_epoch=runtime.start_epoch_s + 7195.0)
    assert payload["available"] is True
    assert payload["status"] in ("stable", "increasing", "insufficient_history")
    if payload["status"] in ("stable", "increasing"):
        assert payload["time_to_floor_hours"] is None


def test_sim_scenario_stable_no_countdown(db, settings):
    runtime = _run_scenario("reservoir_no_consumption", 1500.0)
    payload = _replay_to_service(db, settings, runtime, now_epoch=runtime.start_epoch_s + 1495.0)
    assert payload["available"] is True
    assert payload["status"] == "stable"
    assert payload["time_to_floor_hours"] is None


def test_sim_scenario_sensor_failure_stale_unavailable(db, settings):
    runtime = _run_scenario("reservoir_sensor_failure", 7000.0)
    last_telemetry = [m for m in runtime.published if m["topic"].endswith("/reservoir/telemetry")]
    # After the DROPPED_NODE fault begins at 6300s no new reservoir telemetry appears.
    assert last_telemetry
    payload = _replay_to_service(db, settings, runtime, now_epoch=runtime.start_epoch_s + 7000.0)
    assert payload["available"] is False
    assert payload["reason"] == "RESERVOIR_STALE"
    assert payload["time_to_floor_hours"] is None


def test_sim_scenarios_deterministic_repeated_runs():
    first = _run_scenario("reservoir_drought", 600.0, pump_commands=True)
    second = _run_scenario("reservoir_drought", 600.0, pump_commands=True)
    assert first.reservoir.tank.volume_l == second.reservoir.tank.volume_l
    assert first.reservoir.tank.mass_balance() == second.reservoir.tank.mass_balance()
    assert [m["topic"] + m["payload"] for m in first.published] == [
        m["topic"] + m["payload"] for m in second.published
    ]
