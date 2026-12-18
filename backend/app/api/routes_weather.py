"""S-19 weather endpoint. Read-only and independent of telemetry ingestion."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request

from backend.app.api.errors import api_error
from backend.app.api.models import WeatherResponse

LOG = logging.getLogger("samanvay.api.weather")
router = APIRouter(prefix="/api", tags=["weather"])


@router.get(
    "/weather",
    response_model=WeatherResponse,
    summary="Open-Meteo hourly forecast, cache state and six-hour rain feature",
)
def weather(request: Request) -> WeatherResponse:
    service = getattr(request.app.state, "weather", None)
    if service is None:
        from backend.app.weather.service import WeatherService

        service = WeatherService(
            provider=None, disabled_reason="WEATHER_SERVICE_UNAVAILABLE"
        )
    try:
        payload: dict[str, Any] = service.payload()
    except Exception:  # noqa: BLE001 - never leak internal traces
        LOG.exception("Weather payload failed")
        raise api_error(500, "Weather payload failed", "WEATHER_ERROR") from None
    return WeatherResponse(**payload)
