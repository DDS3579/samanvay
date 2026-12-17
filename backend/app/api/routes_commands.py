"""Read-only command lifecycle endpoints (S-12).

There is no POST route, no dispatch route and no way to send a command to a
device from this API. Every record is simulation-only.
"""

from __future__ import annotations

import logging
from datetime import UTC
from typing import Any

from fastapi import APIRouter, Query, Request

from backend.app.actuation_service import ActuationService
from backend.app.api.errors import api_error
from backend.app.api.models import (
    ActuationCountsResponse,
    ActuationStatusResponse,
    CommandRecordResponse,
    CommandsResponse,
)
from backend.app.engine.actuation import LIFECYCLE_STATUSES

LOG = logging.getLogger("samanvay.api.commands")

router = APIRouter(prefix="/api", tags=["commands"])


def _service(request: Request) -> ActuationService:
    service = getattr(request.app.state, "actuation", None)
    if service is None:
        raise api_error(
            503, "The command manager is not available", "ACTUATION_UNAVAILABLE"
        )
    return service


def _epoch(value) -> int | None:  # noqa: ANN001 - datetime | None
    if value is None:
        return None
    return int(value.replace(tzinfo=UTC).timestamp())


def _record(payload: dict[str, Any]) -> CommandRecordResponse:
    return CommandRecordResponse(
        cmd_id=payload["cmd_id"],
        node_id=payload["node_id"],
        actuator=payload["actuator"],
        command=payload["command"],
        duration_s=payload.get("duration_s"),
        allocation_plan_id=payload.get("allocation_plan_id"),
        created_at=(
            int(payload["created_at"]) if payload.get("created_at") is not None else None
        ),
        lifecycle_status=payload["lifecycle_status"],
        last_ack_state=payload.get("last_ack_state"),
        last_ack_at=(
            int(payload["last_ack_at"]) if payload.get("last_ack_at") is not None else None
        ),
        dispatch_mode=payload.get("dispatch_mode", "simulation"),
        dispatch_attempts=int(payload.get("dispatch_attempts") or 0),
        retry_count=int(payload.get("retry_count") or 0),
        last_dispatch_at=(
            int(payload["last_dispatch_at"])
            if payload.get("last_dispatch_at") is not None
            else None
        ),
        started_at=(
            int(payload["started_at"]) if payload.get("started_at") is not None else None
        ),
        completed_at=(
            int(payload["completed_at"]) if payload.get("completed_at") is not None else None
        ),
        completion_deadline=(
            int(payload["completion_deadline"])
            if payload.get("completion_deadline") is not None
            else None
        ),
        failure_reason=payload.get("failure_reason"),
        request_id=payload.get("request_id"),
        safety_evaluation_id=payload.get("safety_evaluation_id"),
        safety_outcome=payload.get("safety_outcome"),
        provenance=payload.get("provenance", "simulation"),
        execution_status="SIMULATED",
        simulation_only=True,
    )


@router.get("/commands", response_model=CommandsResponse, summary="Command history")
def list_commands(
    request: Request,
    node_id: str | None = Query(default=None, description="Node identifier"),
    lifecycle_status: str | None = Query(default=None, description="Local lifecycle"),
    limit: int = Query(default=100, ge=1, le=500),
) -> CommandsResponse:
    return _list(request, node_id, lifecycle_status, limit)


def _list(
    request: Request,
    node_id: str | None,
    lifecycle_status: str | None,
    limit: int,
) -> CommandsResponse:
    if lifecycle_status is not None and lifecycle_status not in LIFECYCLE_STATUSES:
        raise api_error(
            400,
            f"Unknown lifecycle status {lifecycle_status!r}",
            "UNKNOWN_LIFECYCLE_STATUS",
        )
    try:
        rows = _service(request).list_commands(
            node_id=node_id, lifecycle_status=lifecycle_status, limit=limit
        )
    except Exception:  # noqa: BLE001 - report, never leak the trace
        LOG.exception("Command list failed")
        raise api_error(500, "Command list failed", "DATABASE_ERROR") from None
    return CommandsResponse(
        count=len(rows),
        simulation_only=True,
        commands=[_record(_row_payload(row)) for row in rows],
    )


@router.get(
    "/commands/{cmd_id}",
    response_model=CommandRecordResponse,
    summary="Command detail",
)
def get_command(request: Request, cmd_id: str) -> CommandRecordResponse:
    service = _service(request)
    try:
        row = service.get(cmd_id)
    except Exception:  # noqa: BLE001
        LOG.exception("Command lookup failed for %s", cmd_id)
        raise api_error(500, "Command lookup failed", "DATABASE_ERROR") from None
    if row is None:
        raise api_error(404, f"Unknown command ID: {cmd_id}", "UNKNOWN_COMMAND")
    return _record(service.record_payload(row))


@router.get(
    "/actuation/status",
    response_model=ActuationStatusResponse,
    summary="Command manager status (simulation only)",
)
def actuation_status(request: Request) -> ActuationStatusResponse:
    try:
        payload = _service(request).status()
    except Exception:  # noqa: BLE001
        LOG.exception("Actuation status failed")
        raise api_error(500, "Actuation status failed", "DATABASE_ERROR") from None
    counts = dict(payload.get("counts") or {})
    return ActuationStatusResponse(
        simulation_only=True,
        dispatch_mode=payload["dispatch_mode"],
        transport=payload["transport"],
        transport_simulated=True,
        in_flight=payload["in_flight"],
        counts=ActuationCountsResponse(**{key: counts.get(key, 0) for key in _count_keys()}),
        ack_window_s=payload["ack_window_s"],
        completion_grace_s=payload["completion_grace_s"],
        max_retries=payload["max_retries"],
    )


def _count_keys() -> tuple[str, ...]:
    return (
        "CREATED",
        "SIMULATED_DISPATCHED",
        "RECEIVED",
        "STARTED",
        "DONE",
        "REJECTED",
        "DEVICE_EXPIRED",
        "START_TIMEOUT",
        "COMPLETION_TIMEOUT",
        "CANCELLED",
    )


def _row_payload(row) -> dict[str, Any]:  # noqa: ANN001 - CommandRecord
    return ActuationService.record_payload(row)
