"""Historical analytics endpoints: series and chart annotations."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Query, Request

from backend.app import analytics
from backend.app.api.errors import api_error
from backend.app.api.models import (
    AnalyticsEventsResponse,
    SeriesResponse,
)
from backend.app.config import RESERVOIR_NODE_ID
from backend.app.ingest import FARM_METRICS, RESERVOIR_METRICS

LOG = logging.getLogger("samanvay.api.analytics")

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


def _database(request: Request):  # noqa: ANN001 - Database
    database = getattr(request.app.state, "database", None)
    if database is None:
        raise api_error(503, "Database is not available", "DATABASE_UNAVAILABLE")
    return database


def _provenance(request: Request) -> str:
    settings = getattr(request.app.state, "settings", None)
    return analytics.origin_for_settings(settings) if settings is not None else "unknown"


def _check_node_metric(node_id: str, metric: str) -> None:
    if node_id not in analytics.SUPPORTED_NODE_IDS:
        raise api_error(404, f"Unknown node ID: {node_id}", "UNKNOWN_NODE")
    allowed = RESERVOIR_METRICS if node_id == RESERVOIR_NODE_ID else FARM_METRICS
    if metric not in allowed:
        raise api_error(
            400,
            f"Metric {metric!r} is not available for {node_id}",
            "UNKNOWN_METRIC",
        )


def _analytics_error(exc: analytics.AnalyticsError) -> Exception:
    status = 404 if exc.code == "unknown_node" else 422
    code = exc.code.upper()
    return api_error(status, exc.message, code)


@router.get(
    "/series",
    response_model=SeriesResponse,
    summary="Historical measurements as separate provenance groups",
)
def series(
    request: Request,
    node_id: str = Query(description="Node identifier"),
    metric: str = Query(description="Metric name"),
    start: float = Query(ge=0, description="Unix seconds, inclusive"),
    end: float = Query(ge=0, description="Unix seconds, inclusive"),
    bucket_seconds: int = Query(
        default=0, ge=0, le=86400, description="Aggregation bucket; 0 returns samples"
    ),
    limit: int = Query(
        default=analytics.DEFAULT_LIMIT,
        ge=1,
        le=analytics.MAX_LIMIT,
        description="Maximum points per series before automatic bucketing",
    ),
) -> SeriesResponse:
    _check_node_metric(node_id, metric)
    try:
        payload = analytics.build_series(
            _database(request),
            node_id=node_id,
            metric=metric,
            start=start,
            end=end,
            bucket_seconds=bucket_seconds,
            limit=limit,
            provenance=_provenance(request),
        )
    except analytics.AnalyticsError as exc:
        raise _analytics_error(exc) from None
    except Exception:  # noqa: BLE001 - report, never leak the trace
        LOG.exception("Series query failed")
        raise api_error(500, "Series query failed", "DATABASE_ERROR") from None
    return SeriesResponse(**payload)


@router.get(
    "/events",
    response_model=AnalyticsEventsResponse,
    summary="Persisted events for chart annotations",
)
def events(
    request: Request,
    start: float = Query(ge=0, description="Unix seconds, inclusive"),
    end: float = Query(ge=0, description="Unix seconds, inclusive"),
    node_id: str | None = Query(default=None, description="Node identifier"),
    limit: int = Query(default=analytics.EVENT_LIMIT, ge=1, le=500),
) -> AnalyticsEventsResponse:
    if node_id is not None and node_id not in analytics.SUPPORTED_NODE_IDS:
        raise api_error(404, f"Unknown node ID: {node_id}", "UNKNOWN_NODE")
    try:
        payload = analytics.build_events(
            _database(request), start=start, end=end, node_id=node_id, limit=limit
        )
    except analytics.AnalyticsError as exc:
        raise _analytics_error(exc) from None
    except Exception:  # noqa: BLE001
        LOG.exception("Event query failed")
        raise api_error(500, "Event query failed", "DATABASE_ERROR") from None
    return AnalyticsEventsResponse(
        count=len(payload), start=int(start), end=int(end), events=payload
    )
