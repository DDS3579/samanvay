"""Calibration management and measurement-quality endpoints."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Query, Request

from backend.app.api.errors import api_error
from backend.app.api.models import (
    CalibrationCreateRequest,
    CalibrationRecordResponse,
    CalibrationsResponse,
    MeasurementQualityRecord,
    MeasurementQualityResponse,
)
from backend.app.calibration import (
    FRESHNESS_THRESHOLD_S,
    QUALITY_STALE,
    SENSORS,
    CalibrationError,
)
from backend.app.calibration_service import (
    CalibrationRecord,
    CalibrationService,
    validate_node_and_sensor,
)
from backend.app.config import RESERVOIR_NODE_ID, SUPPORTED_FARM_IDS
from backend.app.state import WorldState

LOG = logging.getLogger("samanvay.api.calibrations")

router = APIRouter(prefix="/api", tags=["calibrations"])

SUPPORTED_NODE_IDS: tuple[str, ...] = (*SUPPORTED_FARM_IDS, RESERVOIR_NODE_ID)

ERROR_STATUS = {
    "unknown_node": 404,
    "unknown_calibration": 404,
    "unsupported_sensor": 400,
    "missing_parameters": 422,
    "unknown_parameters": 422,
    "invalid_reference": 422,
    "identical_references": 422,
    "reversed_references": 422,
    "raw_out_of_range": 422,
    "revision_conflict": 409,
}

ERROR_CODES = {
    "unknown_node": "UNKNOWN_NODE",
    "unknown_calibration": "UNKNOWN_CALIBRATION",
    "unsupported_sensor": "UNSUPPORTED_SENSOR",
    "missing_parameters": "CALIBRATION_INVALID",
    "unknown_parameters": "CALIBRATION_INVALID",
    "invalid_reference": "CALIBRATION_INVALID",
    "identical_references": "CALIBRATION_INVALID",
    "reversed_references": "CALIBRATION_INVALID",
    "raw_out_of_range": "CALIBRATION_INVALID",
    "revision_conflict": "REVISION_CONFLICT",
}


def _service(request: Request) -> CalibrationService:
    service = getattr(request.app.state, "calibrations", None)
    if service is None:
        raise api_error(503, "Calibration service is not available", "CALIBRATION_UNAVAILABLE")
    return service


def _fail(exc: CalibrationError) -> Exception:
    status = ERROR_STATUS.get(exc.code, 422)
    code = ERROR_CODES.get(exc.code, "CALIBRATION_INVALID")
    return api_error(status, exc.message, code)


def _epoch(value) -> int | None:  # noqa: ANN001 - datetime | None
    if value is None:
        return None
    from datetime import UTC

    return int(value.replace(tzinfo=UTC).timestamp())


def _record(record: CalibrationRecord) -> CalibrationRecordResponse:
    return CalibrationRecordResponse(
        id=record.id,
        node_id=record.node_id,
        sensor=record.sensor,
        metric=record.metric,
        version=record.version,
        method=record.method,
        parameters=record.parameters,
        created_at=_epoch(record.created_at) or 0,
        activated_at=_epoch(record.activated_at),
        is_active=record.is_active,
    )


# =====================================
# CALIBRATIONS
# =====================================


@router.get(
    "/calibrations",
    response_model=CalibrationsResponse,
    summary="List calibration revisions",
)
def list_calibrations(
    request: Request,
    node_id: str | None = Query(default=None, description="Node identifier"),
    sensor: str | None = Query(default=None, description="Sensor identifier"),
) -> CalibrationsResponse:
    if node_id is not None and node_id not in SUPPORTED_NODE_IDS:
        raise api_error(404, f"Unknown node ID: {node_id}", "UNKNOWN_NODE")
    if sensor is not None and sensor not in SENSORS:
        raise api_error(
            400,
            f"Unknown sensor {sensor!r}. Supported sensors: {', '.join(SENSORS)}.",
            "UNSUPPORTED_SENSOR",
        )
    try:
        records = _service(request).list_revisions(node_id=node_id, sensor=sensor)
    except Exception:  # noqa: BLE001 - report, never leak the trace
        LOG.exception("Calibration list failed")
        raise api_error(500, "Calibration list failed", "DATABASE_ERROR") from None
    return CalibrationsResponse(
        count=len(records), calibrations=[_record(record) for record in records]
    )


@router.get(
    "/calibrations/sensors",
    summary="Calibratable sensors and their parameters",
)
def list_sensors() -> dict:
    return {
        "count": len(SENSORS),
        "sensors": [spec.as_dict() for spec in SENSORS.values()],
    }


@router.get(
    "/calibrations/{node_id}",
    response_model=CalibrationsResponse,
    summary="All calibration revisions of one node",
)
def node_calibrations(
    request: Request,
    node_id: str,
    active_only: bool = Query(default=False, description="Only active revisions"),
) -> CalibrationsResponse:
    if node_id not in SUPPORTED_NODE_IDS:
        raise api_error(404, f"Unknown node ID: {node_id}", "UNKNOWN_NODE")
    try:
        records = _service(request).list_revisions(node_id=node_id)
    except Exception:  # noqa: BLE001
        LOG.exception("Calibration lookup failed for %s", node_id)
        raise api_error(500, "Calibration lookup failed", "DATABASE_ERROR") from None
    if active_only:
        records = [record for record in records if record.is_active]
    return CalibrationsResponse(
        count=len(records), calibrations=[_record(record) for record in records]
    )


@router.get(
    "/calibrations/{node_id}/{sensor}",
    response_model=CalibrationRecordResponse,
    summary="Active calibration for one node and sensor",
)
def active_calibration(request: Request, node_id: str, sensor: str) -> CalibrationRecordResponse:
    try:
        validate_node_and_sensor(node_id, sensor)
    except CalibrationError as exc:
        raise _fail(exc) from None
    try:
        record = _service(request).active_for_sensor(node_id, sensor)
    except Exception:  # noqa: BLE001
        LOG.exception("Calibration lookup failed for %s/%s", node_id, sensor)
        raise api_error(500, "Calibration lookup failed", "DATABASE_ERROR") from None
    if record is None:
        raise api_error(
            404,
            f"No active calibration for {node_id}/{sensor}",
            "CALIBRATION_NOT_FOUND",
        )
    return _record(record)


@router.post(
    "/calibrations",
    response_model=CalibrationRecordResponse,
    status_code=201,
    summary="Create a calibration revision",
)
def create_calibration(
    request: Request, payload: CalibrationCreateRequest
) -> CalibrationRecordResponse:
    try:
        spec = validate_node_and_sensor(payload.node_id, payload.sensor)
    except CalibrationError as exc:
        raise _fail(exc) from None

    provided = (
        payload.dry_reference_raw,
        payload.wet_reference_raw,
        payload.empty_distance_cm,
        payload.full_distance_cm,
    )
    if all(value is None for value in provided):
        raise api_error(
            422,
            f"Sensor {payload.sensor!r} needs: {', '.join(spec.parameters)}.",
            "CALIBRATION_INVALID",
        )

    parameters: dict[str, float] = {}
    for name in spec.parameters:
        value = getattr(payload, name)
        if value is None:
            raise api_error(
                422,
                f"Missing required calibration field {name!r} for sensor "
                f"{payload.sensor!r}.",
                "CALIBRATION_INVALID",
            )
        parameters[name] = float(value)

    try:
        record = _service(request).create_revision(
            node_id=payload.node_id,
            sensor=payload.sensor,
            parameters=parameters,
            activate=payload.activate,
        )
    except CalibrationError as exc:
        raise _fail(exc) from None
    except Exception:  # noqa: BLE001
        LOG.exception("Calibration create failed")
        raise api_error(500, "Calibration could not be stored", "DATABASE_ERROR") from None
    return _record(record)


@router.post(
    "/calibrations/{calibration_id}/activate",
    response_model=CalibrationRecordResponse,
    summary="Activate a stored calibration revision",
)
def activate_calibration(request: Request, calibration_id: str) -> CalibrationRecordResponse:
    try:
        record = _service(request).activate(calibration_id)
    except CalibrationError as exc:
        raise _fail(exc) from None
    except Exception:  # noqa: BLE001
        LOG.exception("Calibration activate failed")
        raise api_error(500, "Calibration could not be activated", "DATABASE_ERROR") from None
    return _record(record)


# =====================================
# MEASUREMENT QUALITY
# =====================================


@router.get(
    "/measurements/quality",
    response_model=MeasurementQualityResponse,
    summary="Latest measurement quality per node and metric",
)
def measurement_quality(
    request: Request,
    node_id: str | None = Query(default=None, description="Node identifier"),
    quality: str | None = Query(default=None, description="Filter by quality status"),
) -> MeasurementQualityResponse:
    if node_id is not None and node_id not in SUPPORTED_NODE_IDS:
        raise api_error(404, f"Unknown node ID: {node_id}", "UNKNOWN_NODE")

    state: WorldState = getattr(request.app.state, "world_state", None)
    if state is None:
        raise api_error(503, "World state is not available", "STATE_UNAVAILABLE")

    snapshot = state.snapshot()
    nodes = [*snapshot.farms]
    if snapshot.reservoir is not None:
        nodes.append(snapshot.reservoir)

    records: list[MeasurementQualityRecord] = []
    for node_snapshot in nodes:
        if node_id is not None and node_snapshot.node_id != node_id:
            continue
        for metric in node_snapshot.metrics:
            if quality is not None and metric.quality != quality:
                continue
            records.append(
                MeasurementQualityRecord(
                    node_id=node_snapshot.node_id,
                    metric=metric.metric,
                    raw=metric.raw,
                    raw_unit=metric.raw_unit,
                    value=metric.value,
                    unit=metric.unit,
                    quality=metric.quality,
                    quality_reason=metric.quality_reason,
                    calibrated=metric.calibrated,
                    calibration_id=metric.calibration_id,
                    calibration_version=metric.calibration_version,
                    received_at=metric.received_at,
                    age_seconds=metric.age_seconds,
                    stale=metric.quality == QUALITY_STALE,
                )
            )

    return MeasurementQualityResponse(
        count=len(records),
        freshness_threshold_s=FRESHNESS_THRESHOLD_S,
        measurements=records,
    )
