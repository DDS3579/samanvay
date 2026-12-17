"""S-15 control-plane API: modes, drought, manual timed commands and kill switch.

Every ON command still passes through the authoritative S-14 safety gateway
and the S-12 simulation-only transport. No physical control endpoint exists.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Query, Request

from backend.app.api.errors import api_error
from backend.app.api.models import (
    CommandRecordResponse,
    ControlConfirmRequest,
    ControlHistoryResponse,
    ControlManualRequest,
    ControlManualResponse,
    ControlModeRequest,
    ControlStatusResponse,
)
from backend.app.control_service import ControlError, ControlService

LOG = logging.getLogger("samanvay.api.control")

router = APIRouter(prefix="/api/control", tags=["control"])


def _service(request: Request) -> ControlService:
    service = getattr(request.app.state, "control", None)
    if service is None:
        raise api_error(503, "Control plane is not available", "CONTROL_UNAVAILABLE")
    return service


def _handle(exc: ControlError):  # noqa: ANN202
    raise api_error(exc.status, exc.message, exc.code) from None


@router.get(
    "/state",
    response_model=ControlStatusResponse,
    summary="Operating, drought and kill-switch state",
)
def control_state(request: Request) -> ControlStatusResponse:
    service = _service(request)
    try:
        return ControlStatusResponse(**service.status())
    except ControlError as exc:
        _handle(exc)
    except Exception:  # noqa: BLE001
        LOG.exception("Control state failed")
        raise api_error(500, "Control state failed", "DATABASE_ERROR") from None


@router.post("/mode", response_model=ControlStatusResponse, summary="Change operating mode")
def change_mode(request: Request, body: ControlModeRequest) -> ControlStatusResponse:
    service = _service(request)
    try:
        return ControlStatusResponse(
            **service.set_mode(body.mode, reason=body.reason, actor=body.actor)
        )
    except ControlError as exc:
        _handle(exc)
    except Exception:  # noqa: BLE001
        LOG.exception("Operating mode change failed")
        raise api_error(500, "Operating mode change failed", "DATABASE_ERROR") from None


@router.post(
    "/manual",
    response_model=ControlManualResponse,
    summary="Bounded manual simulated command",
)
def manual_command(request: Request, body: ControlManualRequest) -> ControlManualResponse:
    service = _service(request)
    actuation = getattr(request.app.state, "actuation", None)
    if actuation is None:
        raise api_error(503, "Command manager is not available", "ACTUATION_UNAVAILABLE")
    allowed, code, detail = service.authorize_command(
        source="manual", command="on", node_id=body.node_id
    )
    if not allowed:
        raise api_error(
            409,
            detail or "Manual ON request is blocked.",
            code or "MANUAL_REQUEST_BLOCKED",
        )
    try:
        result = actuation.create_manual_command(
            node_id=body.node_id,
            duration_s=body.duration_s,
            request_id=body.request_id,
            actor=body.actor,
            reason=body.reason,
        )
    except ValueError as exc:
        raise api_error(422, str(exc), "INVALID_MANUAL_REQUEST") from None
    except Exception:  # noqa: BLE001
        LOG.exception("Manual command failed")
        raise api_error(500, "Manual command failed", "COMMAND_ERROR") from None
    command = CommandRecordResponse(
        cmd_id=result["command"]["cmd_id"],
        node_id=result["command"]["node_id"],
        actuator=result["command"]["actuator"],
        command=result["command"]["command"],
        duration_s=result["command"].get("duration_s"),
        request_id=result["command"].get("request_id"),
        allocation_plan_id=result["command"].get("allocation_plan_id"),
        created_at=(
            int(result["command"]["created_at"])
            if result["command"].get("created_at") is not None
            else None
        ),
        lifecycle_status=result["command"]["lifecycle_status"],
        last_ack_state=result["command"].get("last_ack_state"),
        last_ack_at=(
            int(result["command"]["last_ack_at"])
            if result["command"].get("last_ack_at") is not None
            else None
        ),
        dispatch_mode=result["command"].get("dispatch_mode", "simulation"),
        dispatch_attempts=int(result["command"].get("dispatch_attempts") or 0),
        retry_count=int(result["command"].get("retry_count") or 0),
        last_dispatch_at=(
            int(result["command"]["last_dispatch_at"])
            if result["command"].get("last_dispatch_at") is not None
            else None
        ),
        started_at=(
            int(result["command"]["started_at"])
            if result["command"].get("started_at") is not None
            else None
        ),
        completed_at=(
            int(result["command"]["completed_at"])
            if result["command"].get("completed_at") is not None
            else None
        ),
        completion_deadline=(
            int(result["command"]["completion_deadline"])
            if result["command"].get("completion_deadline") is not None
            else None
        ),
        failure_reason=result["command"].get("failure_reason"),
        safety_evaluation_id=result["command"].get("safety_evaluation_id"),
        safety_outcome=result["command"].get("safety_outcome"),
        provenance=result["command"].get("provenance", "simulation"),
        execution_status="SIMULATED",
        simulation_only=True,
    )
    return ControlManualResponse(
        accepted=bool(result["accepted"]),
        idempotent=bool(result.get("idempotent")),
        safety_outcome=result.get("safety_outcome"),
        lifecycle_status=result.get("lifecycle_status"),
        blocked_reason=result.get("blocked_reason"),
        dispatched=bool(result.get("dispatched")),
        command=command,
    )


@router.post(
    "/kill-switch/activate",
    response_model=ControlStatusResponse,
    summary="Latch software kill switch",
)
def activate_kill_switch(request: Request, body: ControlConfirmRequest) -> ControlStatusResponse:
    service = _service(request)
    try:
        return ControlStatusResponse(
            **service.activate_kill_switch(
                reason=body.reason, actor=body.actor, confirm=body.confirm
            )
        )
    except ControlError as exc:
        _handle(exc)
    except Exception:  # noqa: BLE001
        LOG.exception("Kill-switch activation failed")
        raise api_error(500, "Kill-switch activation failed", "DATABASE_ERROR") from None


@router.post(
    "/kill-switch/release",
    response_model=ControlStatusResponse,
    summary="Release software kill switch",
)
def release_kill_switch(request: Request, body: ControlConfirmRequest) -> ControlStatusResponse:
    service = _service(request)
    try:
        return ControlStatusResponse(
            **service.release_kill_switch(
                reason=body.reason, actor=body.actor, confirm=body.confirm
            )
        )
    except ControlError as exc:
        _handle(exc)
    except Exception:  # noqa: BLE001
        LOG.exception("Kill-switch release failed")
        raise api_error(500, "Kill-switch release failed", "DATABASE_ERROR") from None


@router.post(
    "/drought/deactivate",
    response_model=ControlStatusResponse,
    summary="Deactivate drought mode",
)
def deactivate_drought(request: Request, body: ControlConfirmRequest) -> ControlStatusResponse:
    service = _service(request)
    try:
        service.deactivate_drought(reason=body.reason, actor=body.actor, confirm=body.confirm)
        return ControlStatusResponse(**service.status())
    except ControlError as exc:
        _handle(exc)
    except Exception:  # noqa: BLE001
        LOG.exception("Drought deactivation failed")
        raise api_error(500, "Drought deactivation failed", "DATABASE_ERROR") from None


@router.get("/history", response_model=ControlHistoryResponse, summary="Control transition history")
def control_history(
    request: Request, limit: int = Query(default=100, ge=1, le=500)
) -> ControlHistoryResponse:
    service = _service(request)
    try:
        return ControlHistoryResponse(**service.history(limit=limit))
    except Exception:  # noqa: BLE001
        LOG.exception("Control history failed")
        raise api_error(500, "Control history failed", "DATABASE_ERROR") from None
