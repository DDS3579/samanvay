"""Forecast REST endpoints (S-17) and evaluation/export endpoints (S-18)."""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Query, Request, Response

from backend.app.api.errors import api_error
from backend.app.api.models import (
    ForecastEvaluationResponse,
    ForecastProvenanceResponse,
    ForecastResponse,
    ForecastSnapshotsResponse,
    ReservoirForecastResponse,
)
from backend.app.config import SUPPORTED_FARM_IDS
from backend.app.forecast.export import (
    DEFAULT_OVERLAY_RANGE_S,
    MAX_OVERLAY_RANGE_S,
    ExportError,
    export_filename,
    render_export,
)
from backend.app.forecast.snapshot_store import (
    DEFAULT_MATCH_TOLERANCE_S,
    build_evaluation_payload,
    build_snapshots_payload,
    offline_validation_for,
)
from backend.app.forecast_provenance import build_forecast_provenance

LOG = logging.getLogger("samanvay.api.forecast")

router = APIRouter(prefix="/api/forecast", tags=["forecast"])


def _service(request: Request) -> Any:
    return getattr(request.app.state, "forecast", None)


def _database(request: Request) -> Any:
    database = getattr(request.app.state, "database", None)
    if database is None:
        raise api_error(503, "Database is not available", "DATABASE_UNAVAILABLE")
    return database


def _provenance_service(request: Request) -> Any:
    return getattr(request.app.state, "forecast_provenance", None)


def _horizon_s(horizon_minutes: int | None) -> int | None:
    if horizon_minutes is None:
        return None
    if horizon_minutes not in (30, 60):
        raise api_error(422, "horizon_minutes must be 30 or 60", "INVALID_HORIZON")
    return horizon_minutes * 60


def _validate_range(start: float | None, end: float | None, as_of: float | None) -> None:
    if start is not None and start < 0:
        raise api_error(422, "start must be non-negative", "INVALID_RANGE")
    if end is not None and end < 0:
        raise api_error(422, "end must be non-negative", "INVALID_RANGE")
    if start is not None and end is not None and start >= end:
        raise api_error(422, "start must be earlier than end", "INVALID_RANGE")
    if as_of is not None and as_of <= 0:
        raise api_error(422, "as_of must be positive", "INVALID_RANGE")


@router.get(
    "/reservoir",
    response_model=ReservoirForecastResponse,
    summary="Reservoir net depletion and time-to-reserve-floor forecast (S-20)",
)
def reservoir_forecast(request: Request) -> ReservoirForecastResponse:
    service = getattr(request.app.state, "reservoir_forecast", None)
    if service is None:
        raise api_error(
            503,
            "Reservoir forecast service is not available",
            "RESERVOIR_FORECAST_UNAVAILABLE",
        )
    try:
        payload = service.forecast()
    except Exception:  # noqa: BLE001 - never leak internal exceptions
        LOG.exception("Reservoir forecast failed")
        raise api_error(
            500, "Reservoir forecast failed", "RESERVOIR_FORECAST_ERROR"
        ) from None
    control = getattr(request.app.state, "control", None)
    if control is not None:
        try:
            drought = control.evaluate_drought()
            if isinstance(drought, dict):
                payload["drought"] = drought
                payload["drought_mode_active"] = bool(drought.get("active"))
                payload["drought_activation_reason"] = drought.get(
                    "activation_reason"
                )
                payload["drought_activation_source"] = drought.get(
                    "activation_source"
                )
        except Exception:  # noqa: BLE001
            LOG.exception("Drought relationship could not be evaluated")
    return ReservoirForecastResponse(**payload)


@router.get(
    "",
    response_model=ForecastResponse,
    summary="Moisture forecasts and time-to-critical for every configured farm",
)
def forecast(request: Request) -> ForecastResponse:
    service = _service(request)
    if service is None:
        raise api_error(
            503, "Forecast service is not available", "FORECAST_UNAVAILABLE"
        )
    try:
        payload = service.forecast_all()
    except Exception:  # noqa: BLE001 - report, never leak the trace
        LOG.exception("Forecast evaluation failed")
        raise api_error(500, "Forecast evaluation failed", "FORECAST_ERROR") from None
    return ForecastResponse(**payload)


@router.get(
    "/provenance",
    response_model=ForecastProvenanceResponse,
    summary="Training-data provenance for the forecaster",
)
def forecast_provenance(request: Request) -> ForecastProvenanceResponse:
    service = _provenance_service(request)
    if service is None:
        payload = build_forecast_provenance()
    elif callable(service):
        payload = service()
    else:
        payload = build_forecast_provenance()
    return ForecastProvenanceResponse(**payload)


@router.get(
    "/snapshots",
    response_model=ForecastSnapshotsResponse,
    summary="Stored forecast snapshots with target and match status",
)
def forecast_snapshots(
    request: Request,
    farm_id: str | None = Query(default=None, description="Farm identifier"),
    horizon_minutes: int | None = Query(default=None, description="30 or 60"),
    start: float | None = Query(default=None, ge=0, description="Target start epoch"),
    end: float | None = Query(default=None, ge=0, description="Target end epoch"),
    limit: int = Query(default=500, ge=1, le=2000),
) -> ForecastSnapshotsResponse:
    if farm_id is not None and farm_id not in SUPPORTED_FARM_IDS:
        raise api_error(404, f"Unknown farm ID: {farm_id}", "UNKNOWN_FARM")
    _validate_range(start, end, None)
    horizon_s = _horizon_s(horizon_minutes)
    try:
        payload = build_snapshots_payload(
            _database(request),
            farm_id=farm_id,
            horizon_s=horizon_s,
            start=start,
            end=end,
            limit=limit,
        )
    except ValueError as exc:
        raise api_error(422, str(exc), "INVALID_QUERY") from None
    except Exception:  # noqa: BLE001
        LOG.exception("Forecast snapshot query failed")
        raise api_error(500, "Forecast snapshot query failed", "DATABASE_ERROR") from None
    return ForecastSnapshotsResponse(**payload)


@router.get(
    "/evaluation",
    response_model=ForecastEvaluationResponse,
    summary="Matched predicted-versus-actual evaluation metrics and offline context",
)
def forecast_evaluation(
    request: Request,
    farm_id: str | None = Query(default=None, description="Farm identifier"),
    horizon_minutes: int | None = Query(default=None, description="30 or 60"),
    start: float | None = Query(default=None, ge=0, description="Target start epoch"),
    end: float | None = Query(default=None, ge=0, description="Target end epoch"),
    limit: int = Query(default=1000, ge=1, le=5000),
    as_of: float | None = Query(default=None, gt=0, description="Evaluation time epoch"),
    tolerance_s: float = Query(
        default=DEFAULT_MATCH_TOLERANCE_S, ge=0, le=3600, description="Match tolerance"
    ),
) -> ForecastEvaluationResponse:
    if farm_id is not None and farm_id not in SUPPORTED_FARM_IDS:
        raise api_error(404, f"Unknown farm ID: {farm_id}", "UNKNOWN_FARM")
    _validate_range(start, end, as_of)
    horizon_s = _horizon_s(horizon_minutes)
    service = _service(request)
    try:
        payload = build_evaluation_payload(
            _database(request),
            farm_id=farm_id,
            horizon_s=horizon_s,
            start=start,
            end=end,
            now=as_of,
            tolerance_s=tolerance_s,
            limit=limit,
            match=True,
        )
    except ValueError as exc:
        raise api_error(422, str(exc), "INVALID_QUERY") from None
    except Exception:  # noqa: BLE001
        LOG.exception("Forecast evaluation query failed")
        raise api_error(500, "Forecast evaluation failed", "DATABASE_ERROR") from None
    payload["offline_validation"] = offline_validation_for(
        service, farm_id=farm_id, horizon_s=horizon_s
    )
    return ForecastEvaluationResponse(**payload)


@router.get(
    "/export",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}},
    summary="Poster-ready PNG export of overlay, accuracy or summary",
)
def forecast_export(
    request: Request,
    kind: Literal["overlay", "accuracy", "summary"] = Query(description="Export kind"),
    farm_id: str = Query(description="Farm identifier"),
    horizon_minutes: int | None = Query(default=None, description="30 or 60"),
    range_minutes: float = Query(
        default=DEFAULT_OVERLAY_RANGE_S / 60.0,
        gt=0,
        le=MAX_OVERLAY_RANGE_S / 60.0,
        description="Overlay historical range in minutes",
    ),
    as_of: float | None = Query(default=None, gt=0, description="Evaluation time epoch"),
    start: float | None = Query(default=None, ge=0),
    end: float | None = Query(default=None, ge=0),
    tolerance_s: float = Query(
        default=DEFAULT_MATCH_TOLERANCE_S, ge=0, le=3600
    ),
) -> Response:
    if farm_id not in SUPPORTED_FARM_IDS:
        raise api_error(404, f"Unknown farm ID: {farm_id}", "UNKNOWN_FARM")
    _validate_range(start, end, as_of)
    service = _service(request)
    if service is None:
        raise api_error(503, "Forecast service is not available", "FORECAST_UNAVAILABLE")
    if kind in ("accuracy", "summary"):
        if horizon_minutes not in (30, 60):
            raise api_error(422, "horizon_minutes must be 30 or 60", "INVALID_HORIZON")
    elif horizon_minutes is not None and horizon_minutes not in (30, 60):
        raise api_error(422, "horizon_minutes must be 30 or 60", "INVALID_HORIZON")
    try:
        png = render_export(
            kind,
            database=_database(request),
            forecast_service=service,
            farm_id=farm_id,
            horizon_minutes=horizon_minutes,
            now=as_of,
            start=start,
            end=end,
            range_s=range_minutes * 60.0,
            tolerance_s=tolerance_s,
        )
    except ExportError as exc:
        status = (
            404
            if exc.code == "UNKNOWN_FARM"
            else 422
            if exc.code.startswith("INVALID_") or exc.code == "UNKNOWN_EXPORT_KIND"
            else 409
        )
        raise api_error(status, exc.message, exc.code) from None
    except Exception:  # noqa: BLE001 - report, never leak the trace
        LOG.exception("Forecast PNG export failed")
        raise api_error(500, "Forecast export failed", "EXPORT_ERROR") from None
    filename = export_filename(kind, farm_id, horizon_minutes)
    return Response(
        content=png,
        media_type="image/png",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Export-Filename": filename,
            "Cache-Control": "no-store",
        },
    )
