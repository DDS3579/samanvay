"""Allocation preview endpoint (S-11).

The endpoint only previews. It publishes no MQTT message, creates no command
row and does not change pump state.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request

from backend.app.allocation_service import AllocationService
from backend.app.api.errors import api_error
from backend.app.api.models import AllocationPreviewResponse

LOG = logging.getLogger("samanvay.api.allocation")

router = APIRouter(prefix="/api/allocation", tags=["allocation"])


def _service(request: Request) -> AllocationService:
    service = getattr(request.app.state, "allocation", None)
    if service is None:
        raise api_error(
            503, "Allocation preview is not available", "ALLOCATION_UNAVAILABLE"
        )
    return service


@router.get(
    "/preview",
    response_model=AllocationPreviewResponse,
    summary="Proposed allocation preview, never executed",
)
def allocation_preview(request: Request) -> AllocationPreviewResponse:
    service = _service(request)
    try:
        payload = service.snapshot()
        if not payload.get("plan_id"):
            payload = service.refresh()
    except Exception:  # noqa: BLE001 - report, never leak the trace
        LOG.exception("Allocation preview failed")
        raise api_error(500, "Allocation preview failed", "ALLOCATION_ERROR") from None
    return AllocationPreviewResponse(**payload)
