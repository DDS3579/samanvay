"""World state REST endpoints: health, state, nodes and readings."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Query, Request
from sqlalchemy import select

from backend.app.analytics import origin_for_settings
from backend.app.api.errors import api_error
from backend.app.api.models import (
    DatabaseSnapshot,
    HealthResponse,
    MqttSnapshot,
    NodesResponse,
    NodeStatusResponse,
    ReadingRecord,
    ReadingsResponse,
    WorldSnapshot,
)
from backend.app.config import APP_VERSION, PROJECT_NAME, RESERVOIR_NODE_ID, SUPPORTED_FARM_IDS
from backend.app.ingest import FARM_METRICS, RESERVOIR_METRICS
from backend.app.models import Reading
from backend.app.node_health import FRESHNESS_THRESHOLD_S, build_node_health
from backend.app.state import WorldState

LOG = logging.getLogger("samanvay.api")

router = APIRouter(prefix="/api", tags=["state"])

SUPPORTED_NODE_IDS: tuple[str, ...] = (*SUPPORTED_FARM_IDS, RESERVOIR_NODE_ID)
ALL_METRICS: frozenset[str] = frozenset({*FARM_METRICS, *RESERVOIR_METRICS})
MAX_LIMIT = 1000


def _world_state(request: Request) -> WorldState:
    state = getattr(request.app.state, "world_state", None)
    if state is None:
        raise api_error(503, "World state is not available", "STATE_UNAVAILABLE")
    return state


def _mqtt_snapshot(request: Request) -> MqttSnapshot:
    bridge = getattr(request.app.state, "mqtt_bridge", None)
    settings = getattr(request.app.state, "settings", None)
    return MqttSnapshot(
        connected=bool(bridge is not None and getattr(bridge, "connected", False)),
        host=getattr(settings, "mqtt_host", None),
        port=getattr(settings, "mqtt_port", None),
        error=getattr(request.app.state, "mqtt_error", None),
    )


def _now() -> int:
    return int(datetime.now(UTC).timestamp())


# =====================================
# HEALTH
# =====================================


@router.get("/health", response_model=HealthResponse, summary="System health")
def health(request: Request) -> HealthResponse:
    state = _world_state(request)
    mqtt = _mqtt_snapshot(request)
    database = getattr(request.app.state, "database", None)
    database_ok = bool(database is not None and database.ping())
    state.mark_database_available(database_ok)
    return HealthResponse(
        status="ok" if mqtt.connected and database_ok else "degraded",
        project=PROJECT_NAME,
        version=APP_VERSION,
        stage="foundation",
        mqtt=mqtt,
        database=DatabaseSnapshot(connected=database_ok),
        active_pack=state.pack,
        mode=state.mode,
        timestamp=_now(),
    )


# =====================================
# WORLD STATE
# =====================================


@router.get("/state", response_model=WorldSnapshot, summary="Current world snapshot")
def world_state(request: Request) -> WorldSnapshot:
    return _world_state(request).snapshot(mqtt=_mqtt_snapshot(request))


# =====================================
# NODES
# =====================================


@router.get(
    "/nodes/status",
    response_model=NodeStatusResponse,
    summary="Node health: connectivity, freshness and sensor quality",
)
def node_status(request: Request) -> NodeStatusResponse:
    state = _world_state(request)
    snapshot = state.snapshot(mqtt=_mqtt_snapshot(request))
    alerts = getattr(request.app.state, "alerts", None)
    open_alerts = alerts.open_node_keys() if alerts is not None else {}
    settings = getattr(request.app.state, "settings", None)
    provenance = origin_for_settings(settings) if settings is not None else "unknown"
    now = float(datetime.now(UTC).timestamp())
    try:
        views = build_node_health(
            snapshot,
            now_epoch=now,
            open_alerts=open_alerts,
            provenance=provenance,
        )
    except Exception:  # noqa: BLE001 - a status view must not crash the API
        LOG.exception("Node health view failed")
        raise api_error(500, "Node health view failed", "STATE_UNAVAILABLE") from None
    return NodeStatusResponse(
        count=len(views),
        checked_at=int(now),
        freshness_threshold_s=FRESHNESS_THRESHOLD_S,
        nodes=[view.as_dict() for view in views],
    )


@router.get("/nodes", response_model=NodesResponse, summary="Node registry and status")
def nodes(request: Request) -> NodesResponse:
    snapshots = _world_state(request).nodes_snapshot()
    return NodesResponse(count=len(snapshots), nodes=snapshots)


# =====================================
# READINGS
# =====================================


@router.get("/readings", response_model=ReadingsResponse, summary="Stored sensor readings")
def readings(
    request: Request,
    node_id: str | None = Query(default=None, description="Node identifier"),
    metric: str | None = Query(default=None, description="Metric name"),
    since: float | None = Query(default=None, ge=0, description="Unix seconds, inclusive"),
    limit: int = Query(default=100, ge=1, le=MAX_LIMIT, description="Maximum rows"),
) -> ReadingsResponse:
    if node_id is not None and node_id not in SUPPORTED_NODE_IDS:
        raise api_error(404, f"Unknown node ID: {node_id}", "UNKNOWN_NODE")

    if metric is not None:
        allowed = _allowed_metrics(node_id)
        if metric not in allowed:
            raise api_error(
                400,
                f"Metric {metric!r} is not available for {node_id or 'any node'}",
                "UNKNOWN_METRIC",
            )

    database = getattr(request.app.state, "database", None)
    if database is None:
        raise api_error(503, "Database is not available", "DATABASE_UNAVAILABLE")

    statement = select(Reading)
    if node_id is not None:
        statement = statement.where(Reading.node_id == node_id)
    if metric is not None:
        statement = statement.where(Reading.metric == metric)
    if since is not None:
        statement = statement.where(Reading.ts >= _naive_utc(since))
    statement = statement.order_by(Reading.ts.desc(), Reading.id.desc()).limit(limit)

    try:
        with database.session() as session:
            rows = list(session.scalars(statement))
    except Exception:  # noqa: BLE001 - report, never leak the trace
        LOG.exception("Reading query failed")
        raise api_error(500, "Reading query failed", "DATABASE_ERROR") from None

    rows.reverse()  # oldest first, for charts
    return ReadingsResponse(
        [
            ReadingRecord(
                id=row.id,
                ts=_epoch(row.ts),
                node_id=row.node_id,
                metric=row.metric,
                raw=row.raw,
                value=row.value,
                unit=row.unit,
                quality=row.quality,
                raw_unit=row.raw_unit,
                calibrated=bool(row.calibrated),
                calibrated_value=row.calibrated_value,
                calibrated_unit=row.calibrated_unit,
                calibration_id=row.calibration_id,
                calibration_version=row.calibration_version,
                quality_reason=row.quality_reason,
            )
            for row in rows
        ]
    )


def _allowed_metrics(node_id: str | None) -> frozenset[str]:
    if node_id is None:
        return ALL_METRICS
    if node_id == RESERVOIR_NODE_ID:
        return frozenset(RESERVOIR_METRICS)
    return frozenset(FARM_METRICS)


def _naive_utc(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, UTC).replace(tzinfo=None)


def _epoch(value: datetime) -> int:
    return int(value.replace(tzinfo=UTC).timestamp())
