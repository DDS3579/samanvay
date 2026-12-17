"""Forecast provenance metadata endpoint (S-16, S-17 integration point)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request

from backend.app.api.models import ForecastProvenanceResponse
from backend.app.forecast_provenance import build_forecast_provenance

LOG = logging.getLogger("samanvay.api.forecast")

router = APIRouter(prefix="/api/forecast", tags=["forecast"])


def _service(request: Request) -> Any:
    return getattr(request.app.state, "forecast_provenance", None)


@router.get(
    "/provenance",
    response_model=ForecastProvenanceResponse,
    summary="Training-data provenance for the future forecaster",
)
def forecast_provenance(request: Request) -> ForecastProvenanceResponse:
    service = _service(request)
    if service is None:
        payload = build_forecast_provenance()
    else:
        payload = service()
    return ForecastProvenanceResponse(**payload)
