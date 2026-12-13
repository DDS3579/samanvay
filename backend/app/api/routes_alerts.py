"""Alert REST endpoints: list, detail, counts, sources and acknowledgement."""

from __future__ import annotations

import logging
from datetime import UTC

from fastapi import APIRouter, Query, Request

from backend.app.alert_rules import ALERT_TYPES, SEVERITIES, STATUSES
from backend.app.alert_service import AlertRecord, AlertService
from backend.app.api.errors import api_error
from backend.app.api.models import (
    AlertAcknowledgeRequest,
    AlertCountsResponse,
    AlertRecordResponse,
    AlertSourcesResponse,
    AlertsResponse,
)

LOG = logging.getLogger("samanvay.api.alerts")

router = APIRouter(prefix="/api", tags=["alerts"])


def _service(request: Request) -> AlertService:
    service = getattr(request.app.state, "alerts", None)
    if service is None:
        raise api_error(503, "Alert service is not available", "ALERTS_UNAVAILABLE")
    return service


def _epoch(value) -> int | None:  # noqa: ANN001 - datetime | None
    if value is None:
        return None
    return int(value.replace(tzinfo=UTC).timestamp())


def _record(record: AlertRecord) -> AlertRecordResponse:
    return AlertRecordResponse(
        id=record.id,
        type=record.type,
        severity=record.severity,
        status=record.status,
        title=record.title,
        description=record.description,
        node_id=record.node_id,
        metric=record.metric,
        dedupe_key=record.dedupe_key,
        created_at=_epoch(record.created_at) or 0,
        last_observed_at=_epoch(record.last_observed_at) or 0,
        acknowledged_at=_epoch(record.acknowledged_at),
        acknowledged_by=record.acknowledged_by,
        resolved_at=_epoch(record.resolved_at),
        evidence=record.evidence,
        suggested_action=record.suggested_action,
        source=record.source,
        provenance=record.provenance,
    )


@router.get("/alerts", response_model=AlertsResponse, summary="List alerts")
def list_alerts(
    request: Request,
    status: str | None = Query(
        default=None, description="active, acknowledged, resolved or open"
    ),
    severity: str | None = Query(default=None, description="critical, warning or info"),
    node_id: str | None = Query(default=None, description="Node identifier"),
    type: str | None = Query(default=None, description="Alert type"),
    limit: int = Query(default=100, ge=1, le=500),
) -> AlertsResponse:
    if status is not None and status not in (*STATUSES, "open"):
        raise api_error(
            400,
            f"Unknown status {status!r}. Use active, acknowledged, resolved or open.",
            "UNKNOWN_STATUS",
        )
    if severity is not None and severity not in SEVERITIES:
        raise api_error(
            400,
            f"Unknown severity {severity!r}. Use critical, warning or info.",
            "UNKNOWN_SEVERITY",
        )
    if type is not None and type not in ALERT_TYPES:
        raise api_error(400, f"Unknown alert type {type!r}.", "UNKNOWN_ALERT_TYPE")

    try:
        records = _service(request).list_alerts(
            status=status,
            severity=severity,
            node_id=node_id,
            alert_type=type,
            limit=limit,
        )
    except Exception:  # noqa: BLE001 - report, never leak the trace
        LOG.exception("Alert list failed")
        raise api_error(500, "Alert list failed", "DATABASE_ERROR") from None
    return AlertsResponse(
        count=len(records), alerts=[_record(record) for record in records]
    )


@router.get("/alerts/counts", response_model=AlertCountsResponse, summary="Open alert counts")
def alert_counts(request: Request) -> AlertCountsResponse:
    try:
        counts = _service(request).counts()
    except Exception:  # noqa: BLE001
        LOG.exception("Alert counts failed")
        raise api_error(500, "Alert counts failed", "DATABASE_ERROR") from None
    return AlertCountsResponse(**counts)


@router.get(
    "/alerts/sources",
    response_model=AlertSourcesResponse,
    summary="Alert rule availability",
)
def alert_sources(request: Request) -> AlertSourcesResponse:
    return AlertSourcesResponse(**_service(request).sources())


@router.get(
    "/alerts/{alert_id}",
    response_model=AlertRecordResponse,
    summary="Alert detail",
)
def get_alert(request: Request, alert_id: str) -> AlertRecordResponse:
    try:
        record = _service(request).get(alert_id)
    except Exception:  # noqa: BLE001
        LOG.exception("Alert lookup failed for %s", alert_id)
        raise api_error(500, "Alert lookup failed", "DATABASE_ERROR") from None
    if record is None:
        raise api_error(404, f"Unknown alert ID: {alert_id}", "UNKNOWN_ALERT")
    return _record(record)


@router.post(
    "/alerts/{alert_id}/acknowledge",
    response_model=AlertRecordResponse,
    summary="Acknowledge an alert",
)
def acknowledge_alert(
    request: Request,
    alert_id: str,
    payload: AlertAcknowledgeRequest | None = None,
) -> AlertRecordResponse:
    actor = payload.actor if payload is not None else None
    try:
        record = _service(request).acknowledge(alert_id, actor=actor)
    except LookupError as exc:
        raise api_error(404, str(exc), "UNKNOWN_ALERT") from None
    except ValueError as exc:
        raise api_error(409, str(exc), "ALERT_RESOLVED") from None
    except Exception:  # noqa: BLE001
        LOG.exception("Alert acknowledgement failed for %s", alert_id)
        raise api_error(500, "Alert could not be acknowledged", "DATABASE_ERROR") from None
    return _record(record)
