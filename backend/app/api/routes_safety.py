"""Read-only safety engine endpoints (S-14).

No POST route exists. No endpoint evaluates a caller-supplied command, changes
a safety threshold, changes the kill switch or dispatches any command.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Query, Request

from backend.app.api.errors import api_error
from backend.app.api.models import (
    SafetyEvaluationResponse,
    SafetyEvaluationsResponse,
    SafetyStatusResponse,
)
from backend.app.safety_service import SafetyService

LOG = logging.getLogger("samanvay.api.safety")

router = APIRouter(prefix="/api/safety", tags=["safety"])

OUTCOMES = ("ALLOW", "CLAMP", "BLOCK")


def _service(request: Request) -> SafetyService:
    service = getattr(request.app.state, "safety", None)
    if service is None:
        raise api_error(503, "The safety engine is not available", "SAFETY_UNAVAILABLE")
    return service


@router.get("/status", response_model=SafetyStatusResponse, summary="Safety engine status")
def safety_status(request: Request) -> SafetyStatusResponse:
    service = _service(request)
    try:
        payload = service.status()
    except Exception:  # noqa: BLE001 - never leak trace
        LOG.exception("Safety status failed")
        raise api_error(500, "Safety status failed", "DATABASE_ERROR") from None
    return SafetyStatusResponse(**payload)


@router.get(
    "/evaluations",
    response_model=SafetyEvaluationsResponse,
    summary="Recent safety evaluations",
)
def list_safety_evaluations(
    request: Request,
    node_id: str | None = Query(default=None, description="Node identifier"),
    outcome: str | None = Query(default=None, description="ALLOW, CLAMP or BLOCK"),
    command_id: str | None = Query(default=None, description="Command identifier"),
    limit: int = Query(default=50, ge=1, le=500),
) -> SafetyEvaluationsResponse:
    if outcome is not None and outcome not in OUTCOMES:
        raise api_error(
            400,
            f"Unknown safety outcome {outcome!r}. Use ALLOW, CLAMP or BLOCK.",
            "UNKNOWN_SAFETY_OUTCOME",
        )
    service = _service(request)
    try:
        rows: list[dict[str, Any]] = service.list_evaluations(
            node_id=node_id, outcome=outcome, cmd_id=command_id, limit=limit
        )
    except Exception:  # noqa: BLE001
        LOG.exception("Safety evaluation list failed")
        raise api_error(500, "Safety evaluation list failed", "DATABASE_ERROR") from None
    return SafetyEvaluationsResponse(
        count=len(rows),
        simulation_only=True,
        evaluations=[SafetyEvaluationResponse(**row) for row in rows],
    )


@router.get(
    "/evaluations/{evaluation_id}",
    response_model=SafetyEvaluationResponse,
    summary="Safety evaluation detail",
)
def get_safety_evaluation(request: Request, evaluation_id: str) -> SafetyEvaluationResponse:
    service = _service(request)
    try:
        row = service.get_evaluation(evaluation_id)
    except Exception:  # noqa: BLE001
        LOG.exception("Safety evaluation lookup failed for %s", evaluation_id)
        raise api_error(500, "Safety evaluation lookup failed", "DATABASE_ERROR") from None
    if row is None:
        raise api_error(
            404,
            f"Unknown safety evaluation ID: {evaluation_id}",
            "UNKNOWN_SAFETY_EVALUATION",
        )
    return SafetyEvaluationResponse(**row)
