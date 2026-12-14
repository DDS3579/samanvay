"""Urgency REST endpoints (S-10).

The response never fills an unavailable score with zero. Reserved farms return
a reserved state without a score.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request

from backend.app.api.errors import api_error
from backend.app.api.models import UrgencyNodeResponse, UrgencyResponse
from backend.app.config import SUPPORTED_FARM_IDS
from backend.app.urgency_service import UrgencyService

LOG = logging.getLogger("samanvay.api.urgency")

router = APIRouter(prefix="/api/urgency", tags=["urgency"])


def _service(request: Request) -> UrgencyService:
    service = getattr(request.app.state, "urgency", None)
    if service is None:
        raise api_error(503, "Urgency service is not available", "URGENCY_UNAVAILABLE")
    return service


@router.get("", response_model=UrgencyResponse, summary="Urgency for all farm slots")
def urgency(request: Request) -> UrgencyResponse:
    service = _service(request)
    try:
        payload = service.snapshot()
        if payload.get("count", 0) == 0:
            payload = service.refresh()
    except Exception:  # noqa: BLE001 - report, never leak the trace
        LOG.exception("Urgency evaluation failed")
        raise api_error(500, "Urgency evaluation failed", "URGENCY_ERROR") from None
    return UrgencyResponse(**payload)


@router.get(
    "/{node_id}",
    response_model=UrgencyNodeResponse,
    summary="Urgency for one farm",
)
def urgency_for_node(request: Request, node_id: str) -> UrgencyNodeResponse:
    if node_id not in SUPPORTED_FARM_IDS:
        raise api_error(404, f"Unknown farm ID: {node_id}", "UNKNOWN_NODE")
    service = _service(request)
    try:
        payload = service.snapshot()
        if payload.get("count", 0) == 0:
            payload = service.refresh()
    except Exception:  # noqa: BLE001
        LOG.exception("Urgency evaluation failed")
        raise api_error(500, "Urgency evaluation failed", "URGENCY_ERROR") from None
    node = next(
        (item for item in payload.get("nodes", []) if item["node_id"] == node_id), None
    )
    if node is None:
        raise api_error(404, f"Unknown farm ID: {node_id}", "UNKNOWN_NODE")
    return UrgencyNodeResponse(**node)
