"""FastAPI application with database, world state, MQTT and WebSocket lifecycle."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.actuation_service import ActuationMonitor, ActuationService
from backend.app.agents.service import AgentCycleMonitor, AgentGraphService
from backend.app.alert_service import AlertEngine, AlertMonitor, AlertService
from backend.app.allocation_service import AllocationService
from backend.app.api.errors import install_error_handlers
from backend.app.api.models import MqttSnapshot
from backend.app.api.routes_agents import router as agents_router
from backend.app.api.routes_alerts import router as alerts_router
from backend.app.api.routes_allocation import router as allocation_router
from backend.app.api.routes_analytics import router as analytics_router
from backend.app.api.routes_bench import router as bench_router
from backend.app.api.routes_calibrations import router as calibrations_router
from backend.app.api.routes_commands import router as commands_router
from backend.app.api.routes_control import router as control_router
from backend.app.api.routes_forecast import router as forecast_router
from backend.app.api.routes_safety import router as safety_router
from backend.app.api.routes_sim import router as sim_router
from backend.app.api.routes_state import router as state_router
from backend.app.api.routes_urgency import router as urgency_router
from backend.app.api.routes_weather import router as weather_router
from backend.app.api.ws import router as ws_router
from backend.app.calibration_service import CalibrationService
from backend.app.config import (
    APP_VERSION,
    ConfigurationError,
    Settings,
    cors_origins_from_env,
)
from backend.app.control_service import ControlService, PersistentSafetyStateProvider
from backend.app.db import Database
from backend.app.event_bus import EventManager
from backend.app.forecast.reservoir import (
    ReservoirForecastMonitor,
    ReservoirForecastService,
)
from backend.app.forecast.service import ForecastRetrainMonitor, ForecastService
from backend.app.ingest import IngestService
from backend.app.logging_setup import configure_logging
from backend.app.mqtt_bridge import MqttBridge
from backend.app.safety_service import SafetyService, provenance_from_hardware
from backend.app.simulation_service import SimulationService
from backend.app.state import WorldState
from backend.app.urgency_service import UrgencyService
from backend.app.weather.open_meteo import OpenMeteoProvider
from backend.app.weather.service import WeatherService

LOG = logging.getLogger("samanvay.app")

BridgeFactory = Callable[[Settings, IngestService], Any]


def create_app(
    *,
    settings: Settings | None = None,
    database: Database | None = None,
    bridge_factory: BridgeFactory | None = None,
    world_state: WorldState | None = None,
    event_manager: EventManager | None = None,
    alert_monitor_enabled: bool = True,
) -> FastAPI:
    configure_logging((settings or Settings()).log_level if settings else "INFO")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # A usable representation exists even in degraded mode.
        app.state.world_state = world_state or WorldState()
        app.state.event_manager = None
        app.state.mqtt_bridge = None
        app.state.mqtt_error = None
        app.state.database = None
        app.state.ingest = None
        app.state.calibrations = None
        app.state.alerts = None
        app.state.alert_engine = None
        app.state.alert_monitor = None
        app.state.urgency = None
        app.state.allocation = None
        app.state.agents = None
        app.state.agents_monitor = None
        app.state.safety = None
        app.state.control = None
        app.state.actuation = None
        app.state.command_monitor = None
        app.state.simulation = None
        app.state.forecast = None
        app.state.forecast_monitor = None
        app.state.weather = None
        app.state.weather_task = None
        app.state.reservoir_forecast = None
        app.state.reservoir_forecast_monitor = None
        app.state.forecast_provenance = None

        try:
            active_settings = settings or Settings.from_env()
        except ConfigurationError as exc:
            LOG.error("Configuration error: %s. HTTP server stays up in degraded mode.", exc)
            app.state.settings = None
            app.state.mqtt_error = str(exc)
            manager = event_manager or EventManager(app.state.world_state)
            app.state.event_manager = manager
            await manager.start()
            try:
                yield
            finally:
                await manager.stop()
            return

        configure_logging(active_settings.log_level)
        app.state.settings = active_settings
        LOG.info(
            "Backend starting: env=%s broker=%s:%s",
            active_settings.app_env,
            active_settings.mqtt_host,
            active_settings.mqtt_port,
        )

        db = database or Database(active_settings.db_path)
        db.initialize()
        app.state.database = db
        calibrations = CalibrationService(db)
        app.state.calibrations = calibrations

        # Hydrate before the bridge starts, so no ingest update is lost.
        state = world_state or WorldState.from_settings(active_settings)
        state.hydrate(db)
        app.state.world_state = state

        def mqtt_provider() -> MqttSnapshot:
            bridge = app.state.mqtt_bridge
            return MqttSnapshot(
                connected=bool(bridge is not None and getattr(bridge, "connected", False)),
                host=active_settings.mqtt_host,
                port=active_settings.mqtt_port,
                error=app.state.mqtt_error,
            )

        manager = event_manager or EventManager(
            state,
            mqtt_provider=mqtt_provider,
            queue_size=active_settings.ws_queue_size,
            state_interval_s=active_settings.ws_state_interval_s,
        )
        app.state.event_manager = manager
        await manager.start()

        # S-19: live Open-Meteo weather is an external provider, separate from
        # the simulator. Tests never call the network or load the runtime cache.
        weather_provider = None
        weather_disabled_reason = None
        if not active_settings.weather_enabled:
            weather_disabled_reason = "WEATHER_DISABLED"
        elif active_settings.app_env == "test":
            weather_disabled_reason = "WEATHER_DISABLED_IN_TEST"
        else:
            weather_provider = OpenMeteoProvider(
                latitude=active_settings.weather_latitude,
                longitude=active_settings.weather_longitude,
                timeout_s=active_settings.weather_timeout_s,
            )
        from backend.app.pack_config import load_weather_intelligence_config

        weather = WeatherService(
            latitude=active_settings.weather_latitude,
            longitude=active_settings.weather_longitude,
            location_name=active_settings.weather_location_name,
            provider=weather_provider,
            intelligence_config=load_weather_intelligence_config(active_settings.pack),
            events=manager,
            cache_path=(
                active_settings.weather_cache_path if active_settings.app_env != "test" else None
            ),
            cache_ttl_s=active_settings.weather_cache_ttl_s,
            stale_after_s=active_settings.weather_stale_after_s,
            retries=active_settings.weather_retries,
            monitor_poll_s=active_settings.weather_monitor_poll_s,
            disabled_reason=weather_disabled_reason,
        )
        app.state.weather = weather

        # S-17: forecaster predicts only. Its model artifacts live on disk and
        # retraining runs in a background monitor, never on page load.
        forecast = ForecastService(
            db,
            state,
            events=manager,
            hardware=active_settings.hardware,
            weather=weather,
        )
        app.state.forecast = forecast
        app.state.forecast_provenance = forecast.provenance
        state.set_forecast_available(True)

        # S-20: reservoir forecast reads calibrated telemetry and command history.
        # It predicts only and never issues pump commands.
        reservoir_forecast = ReservoirForecastService(
            db,
            state,
            events=manager,
            hardware=active_settings.hardware,
        )
        app.state.reservoir_forecast = reservoir_forecast

        # S-10: the engine is deterministic and reads existing S-08/S-09 data.
        urgency = UrgencyService(
            db,
            state,
            events=manager,
            hardware=active_settings.hardware,
            forecast=forecast,
            weather=weather,
        )
        app.state.urgency = urgency
        state.set_urgency_available(True)

        allocation = AllocationService(
            db,
            state,
            urgency,
            events=manager,
            hardware=active_settings.hardware,
        )
        app.state.allocation = allocation

        alert_service = AlertService(db, events=manager)
        app.state.alerts = alert_service
        alert_engine = AlertEngine(db, state, alert_service)
        app.state.alert_engine = alert_engine

        # S-14 safety gateway backed by the persistent S-15 kill-switch state.
        # In hardware mode no row is commissioned, so state stays UNKNOWN and
        # ON commands fail closed. No physical switch is fabricated.
        safety_state = PersistentSafetyStateProvider(db)
        safety = SafetyService(
            db,
            state,
            alerts=alert_service,
            events=manager,
            safety_state=safety_state,
            provenance=provenance_from_hardware(active_settings.hardware),
        )
        app.state.safety = safety

        # S-12: recording transport by default. In explicit simulation
        # deployment mode only, a simulation-broker transport may be used.
        # There is still no production command publisher.
        command_transport = None
        if active_settings.simulation_mode:
            try:
                from backend.app.actuation_transport import SimMqttCommandTransport
                from sim.mqtt.sim_broker import SimBrokerConfig

                sim_config = SimBrokerConfig(
                    host=active_settings.sim_mqtt_host,
                    port=active_settings.sim_mqtt_port,
                    username=active_settings.sim_user,
                    password=active_settings.sim_password,
                )
                command_transport = SimMqttCommandTransport(sim_config)
            except Exception as exc:  # noqa: BLE001 - fail closed to recording only
                LOG.error(
                    "Simulation command transport unavailable (%s). "
                    "Commands stay on the recording transport.",
                    exc,
                )
                command_transport = None
        actuation = ActuationService(
            db,
            state,
            transport=command_transport,
            alerts=alert_service,
            events=manager,
            safety=safety,
        )
        app.state.actuation = actuation
        command_monitor = ActuationMonitor(actuation)
        command_monitor.start()
        app.state.command_monitor = command_monitor

        # S-13: simulation control exists only in explicit simulation mode.
        # Constructing the service does not start anything.
        simulation = SimulationService(active_settings, events=manager)
        app.state.simulation = simulation

        # S-15 persistent control plane. Only explicit simulation mode gets the
        # safe kill-switch commissioning default. Hardware mode stays UNKNOWN.
        control = ControlService(
            db,
            state,
            actuation=actuation,
            alerts=alert_service,
            events=manager,
            simulation_status=lambda: simulation.status(),
            initialize_safe_defaults=active_settings.simulation_mode,
            initial_mode=active_settings.mode,
            provenance=provenance_from_hardware(active_settings.hardware),
            forecast=reservoir_forecast,
        )
        app.state.control = control
        reservoir_forecast.set_control(control)
        actuation.set_control_gate(control)
        allocation.set_control(control)

        # S-22: one LangGraph orchestration path for automatic decisions. The
        # graph reads the same services and issues ON commands only through
        # S-14 and the S-12 simulation transport. The monitor is the single
        # scheduled decision loop; manual OFF/commands keep their own path.
        agents = AgentGraphService(
            db,
            state,
            forecast=forecast,
            reservoir_forecast=reservoir_forecast,
            weather=weather,
            urgency=urgency,
            allocation=allocation,
            safety=safety,
            actuation=actuation,
            control=control,
            simulation_status=lambda: simulation.status(),
            events=manager,
            hardware=active_settings.hardware,
        )
        app.state.agents = agents

        def on_change(node_id: str) -> None:
            """Derived state runs in pipeline order: drought, urgency, allocation."""
            control.evaluate_drought()
            urgency.refresh(node_id)
            allocation.refresh()

        app.state.ingest = IngestService(
            db,
            state=state,
            events=manager,
            reserved_node_ids=state.reserved_farm_ids,
            calibrations=calibrations,
            on_change=on_change,
            ack_handler=actuation.handle_ack,
        )
        control.evaluate_drought()
        urgency.refresh()
        allocation.refresh()

        if alert_monitor_enabled:
            monitor = AlertMonitor(
                alert_engine,
                interval_s=active_settings.alert_evaluation_interval_s,
                events=manager,
            )
            monitor.start()
            app.state.alert_monitor = monitor
            if active_settings.app_env != "test":
                agents_monitor = AgentCycleMonitor(agents)
                agents_monitor.start()
                app.state.agents_monitor = agents_monitor
                weather_task = asyncio.create_task(weather.run_monitor())
                app.state.weather_task = weather_task
                forecast_monitor = ForecastRetrainMonitor(forecast)
                forecast_monitor.start()
                app.state.forecast_monitor = forecast_monitor
                reservoir_forecast_monitor = ReservoirForecastMonitor(
                    reservoir_forecast,
                    interval_s=5.0,
                    on_tick=lambda: (control.evaluate_drought(), allocation.refresh()),
                )
                reservoir_forecast_monitor.start()
                app.state.reservoir_forecast_monitor = reservoir_forecast_monitor

        factory: BridgeFactory = bridge_factory or (lambda s, i: MqttBridge(s, i))
        try:
            bridge = factory(active_settings, app.state.ingest)
            bridge.start()
            app.state.mqtt_bridge = bridge
        except Exception as exc:  # noqa: BLE001 - degraded mode keeps HTTP alive
            LOG.exception("MQTT bridge could not start. Continuing without MQTT.")
            app.state.mqtt_error = str(exc)

        try:
            yield
        finally:
            LOG.info("Backend shutting down")
            agents_monitor = getattr(app.state, "agents_monitor", None)
            if agents_monitor is not None:
                agents_monitor.stop()
            simulation_service = getattr(app.state, "simulation", None)
            if simulation_service is not None:
                simulation_service.shutdown()
            command_monitor = app.state.command_monitor
            if command_monitor is not None:
                command_monitor.stop()
            weather_task = app.state.weather_task
            if weather_task is not None:
                await app.state.weather.stop_monitor()
                weather_task.cancel()
                try:
                    await weather_task
                except asyncio.CancelledError, Exception:
                    pass
            forecast_monitor = app.state.forecast_monitor
            if forecast_monitor is not None:
                forecast_monitor.stop()
            reservoir_forecast_monitor = app.state.reservoir_forecast_monitor
            if reservoir_forecast_monitor is not None:
                reservoir_forecast_monitor.stop()
            monitor = app.state.alert_monitor
            if monitor is not None:
                monitor.stop()
            bridge = app.state.mqtt_bridge
            if bridge is not None:
                bridge.stop()
            await manager.stop()
            state.mark_database_available(False)
            db.dispose()
            LOG.info("Backend shutdown complete")

    app = FastAPI(
        title="Samanvay API",
        description="Domain-agnostic multi-agent coordination engine",
        version=APP_VERSION,
        lifespan=lifespan,
    )
    install_error_handlers(app)

    # The dashboard is a browser app on a different port, so it needs CORS to
    # read API responses. Read-only origins from configuration; no credentials.
    origins = cors_origins_from_env()
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(origins),
            allow_credentials=False,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["*"],
        )

    app.include_router(state_router)
    app.include_router(calibrations_router)
    app.include_router(alerts_router)
    app.include_router(analytics_router)
    app.include_router(urgency_router)
    app.include_router(allocation_router)
    app.include_router(commands_router)
    app.include_router(safety_router)
    app.include_router(control_router)
    app.include_router(forecast_router)
    app.include_router(weather_router)
    app.include_router(bench_router)
    app.include_router(agents_router)
    app.include_router(sim_router)
    app.include_router(ws_router)
    return app


app = create_app()
