"""S-22 agent-graph endpoints: status, stored decisions and a bounded run trigger."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Query, Request

from backend.app.agents.service import AgentGraphService
from backend.app.api.errors import api_error
from backend.app.api.models import (
    AgentDecisionListResponse,
    AgentDecisionResponse,
    AgentGraphStatusResponse,
    AgentRunRequest,
)

LOG = logging.getLogger("samanvay.api.agents")

router = APIRouter(prefix="/api/agents", tags=["agents"])

KNOWN_DECISION_STATUSES = ("completed", "partial", "failed", "running")


def _service(request: Request) -> AgentGraphService:
    service = getattr(request.app.state, "agents", None)
    if service is None:
        raise api_error(503, "Agent graph is not available", "AGENT_GRAPH_UNAVAILABLE")
    return service


@router.get(
    "/status",
    response_model=AgentGraphStatusResponse,
    summary="Agent graph execution status and latest decision summary",
)
def agent_status(request: Request) -> AgentGraphStatusResponse:
    service = _service(request)
    try:
        return AgentGraphStatusResponse(**service.status())
    except Exception:  # noqa: BLE001 - keep errors consistent
        LOG.exception("Agent graph status failed")
        raise api_error(500, "Agent graph status failed", "AGENT_GRAPH_ERROR") from None


@router.get(
    "/decisions",
    response_model=AgentDecisionListResponse,
    summary="Stored agent decision cycles",
)
def agent_decisions(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    status: str | None = Query(default=None, description="completed, partial, failed, running"),
    mode: str | None = Query(default=None, description="AUTO, MANUAL or OBSERVE"),
) -> AgentDecisionListResponse:
    service = _service(request)
    if status is not None and status not in KNOWN_DECISION_STATUSES:
        raise api_error(
            400,
            f"Unknown decision status {status!r}. Use {', '.join(KNOWN_DECISION_STATUSES)}.",
            "INVALID_DECISION_STATUS",
        )
    try:
        payload = service.get_decisions(limit=limit, status=status, mode=mode)
    except Exception:  # noqa: BLE001
        LOG.exception("Agent decision list failed")
        raise api_error(500, "Agent decision list failed", "DATABASE_ERROR") from None
    return AgentDecisionListResponse(**payload)


@router.get(
    "/decisions/{cycle_id}",
    response_model=AgentDecisionResponse,
    summary="Full immutable decision-cycle record",
)
def agent_decision(request: Request, cycle_id: str) -> AgentDecisionResponse:
    service = _service(request)
    try:
        payload = service.get_decision(cycle_id)
    except Exception:  # noqa: BLE001
        LOG.exception("Agent decision lookup failed for %s", cycle_id)
        raise api_error(500, "Agent decision lookup failed", "DATABASE_ERROR") from None
    if payload is None:
        raise api_error(404, f"Unknown decision cycle ID: {cycle_id}", "UNKNOWN_DECISION")
    return AgentDecisionResponse(**payload)


@router.post(
    "/run",
    response_model=AgentDecisionResponse,
    summary="Run one isolated agent-graph decision cycle",
)
def agent_run(request: Request, body: AgentRunRequest | None = None) -> AgentDecisionResponse:
    service = _service(request)
    trigger = body.trigger if body is not None and body.trigger else "manual"
    cycle_id = body.cycle_id if body is not None else None
    try:
        payload = service.run_cycle(trigger=trigger, cycle_id=cycle_id)
    except Exception:  # noqa: BLE001
        LOG.exception("Agent graph run failed")
        raise api_error(500, "Agent graph run failed", "AGENT_GRAPH_ERROR") from None
    if payload.get("status") == "busy":
        raise api_error(
            409,
            "A decision cycle is already running. This request did not start a duplicate.",
            "AGENT_CYCLE_IN_PROGRESS",
        )
    return AgentDecisionResponse(**payload)
