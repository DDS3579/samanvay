"""Simulation control API (S-13).

Available only in explicit simulation deployment mode. In hardware mode every
control endpoint returns 403 SIMULATION_ONLY, and no runtime is constructed.
There is no endpoint that sends a command to physical hardware.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request

from backend.app.api.errors import api_error
from backend.app.api.models import (
    SimScenariosResponse,
    SimSpeedRequest,
    SimStartRequest,
    SimStatusResponse,
)
from backend.app.simulation_service import SimulationError, SimulationService

LOG = logging.getLogger("samanvay.api.sim")

router = APIRouter(prefix="/api/sim", tags=["simulation"])


def _service(request: Request) -> SimulationService:
    service = getattr(request.app.state, "simulation", None)
    if service is None:
        raise api_error(
            503,
            "Simulation control is not available on this backend.",
            "SIMULATION_UNAVAILABLE",
        )
    return service


def _raise(error: SimulationError):  # noqa: ANN202
    status = 403 if error.code == "SIMULATION_ONLY" else 400
    if error.code == "INVALID_STATE":
        status = 409
    if error.code == "NO_RUN":
        status = 404
    if error.code in ("SIM_BROKER_ERROR", "RUNTIME_ERROR"):
        status = 503
    raise api_error(status, str(error), error.code)


@router.get("/status", response_model=SimStatusResponse, summary="Simulation status")
def sim_status(request: Request) -> SimStatusResponse:
    service = _service(request)
    try:
        return SimStatusResponse(**service.status())
    except Exception:  # noqa: BLE001
        LOG.exception("Simulation status failed")
        raise api_error(500, "Simulation status failed", "SIMULATION_ERROR") from None


@router.get("/scenarios", response_model=SimScenariosResponse, summary="Simulation scenarios")
def sim_scenarios(request: Request) -> SimScenariosResponse:
    service = _service(request)
    try:
        items = service.scenarios()
    except SimulationError as error:
        _raise(error)
    return SimScenariosResponse(count=len(items), scenarios=items)


@router.post("/start", response_model=SimStatusResponse, summary="Start a simulation run")
def sim_start(request: Request, body: SimStartRequest) -> SimStatusResponse:
    service = _service(request)
    try:
        payload = service.start(body.scenario_id, seed=body.seed, speed=body.speed)
    except SimulationError as error:
        _raise(error)
    return SimStatusResponse(**payload)


@router.post("/pause", response_model=SimStatusResponse, summary="Pause the simulation")
def sim_pause(request: Request) -> SimStatusResponse:
    service = _service(request)
    try:
        payload = service.pause()
    except SimulationError as error:
        _raise(error)
    return SimStatusResponse(**payload)


@router.post("/resume", response_model=SimStatusResponse, summary="Resume the simulation")
def sim_resume(request: Request) -> SimStatusResponse:
    service = _service(request)
    try:
        payload = service.resume()
    except SimulationError as error:
        _raise(error)
    return SimStatusResponse(**payload)


@router.post("/stop", response_model=SimStatusResponse, summary="Stop the simulation")
def sim_stop(request: Request) -> SimStatusResponse:
    service = _service(request)
    try:
        payload = service.stop()
    except SimulationError as error:
        _raise(error)
    return SimStatusResponse(**payload)


@router.post("/reset", response_model=SimStatusResponse, summary="Reset the simulation")
def sim_reset(request: Request) -> SimStatusResponse:
    service = _service(request)
    try:
        payload = service.reset()
    except SimulationError as error:
        _raise(error)
    return SimStatusResponse(**payload)


@router.post("/speed", response_model=SimStatusResponse, summary="Change simulation speed")
def sim_speed(request: Request, body: SimSpeedRequest) -> SimStatusResponse:
    service = _service(request)
    try:
        payload = service.set_speed(body.speed)
    except SimulationError as error:
        _raise(error)
    return SimStatusResponse(**payload)


@router.get("/report", summary="Latest simulation run report")
def sim_report(request: Request) -> dict[str, Any]:
    service = _service(request)
    try:
        return service.report()
    except SimulationError as error:
        _raise(error)
