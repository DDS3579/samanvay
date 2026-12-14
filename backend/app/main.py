"""FastAPI application with database, world state, MQTT and WebSocket lifecycle."""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.actuation_service import ActuationMonitor, ActuationService
from backend.app.alert_service import AlertEngine, AlertMonitor, AlertService
from backend.app.allocation_service import AllocationService
from backend.app.api.errors import install_error_handlers
from backend.app.api.models import MqttSnapshot
from backend.app.api.routes_alerts import router as alerts_router
from backend.app.api.routes_allocation import router as allocation_router
from backend.app.api.routes_analytics import router as analytics_router
from backend.app.api.routes_calibrations import router as calibrations_router
from backend.app.api.routes_commands import router as commands_router
from backend.app.api.routes_state import router as state_router
from backend.app.api.routes_urgency import router as urgency_router
from backend.app.api.ws import router as ws_router
from backend.app.calibration_service import CalibrationService
from backend.app.config import (
    APP_VERSION,
    ConfigurationError,
    Settings,
    cors_origins_from_env,
)
from backend.app.db import Database
from backend.app.event_bus import EventManager
from backend.app.ingest import IngestService
from backend.app.logging_setup import configure_logging
from backend.app.mqtt_bridge import MqttBridge
from backend.app.state import WorldState
from backend.app.urgency_service import UrgencyService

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
        app.state.actuation = None
        app.state.command_monitor = None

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

        # S-10: the engine is deterministic and reads existing S-08/S-09 data.
        urgency = UrgencyService(
            db,
            state,
            events=manager,
            hardware=active_settings.hardware,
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

        # S-12: the recording transport only. No MQTT publisher is constructed.
        actuation = ActuationService(
            db, state, alerts=alert_service, events=manager
        )
        app.state.actuation = actuation
        command_monitor = ActuationMonitor(actuation)
        command_monitor.start()
        app.state.command_monitor = command_monitor

        def on_change(node_id: str) -> None:
            """Derived state runs in pipeline order: urgency, then allocation."""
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
            command_monitor = app.state.command_monitor
            if command_monitor is not None:
                command_monitor.stop()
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
    app.include_router(ws_router)
    return app


app = create_app()
