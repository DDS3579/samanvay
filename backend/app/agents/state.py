"""Typed LangGraph state for one isolated S-22 decision cycle."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class AgentGraphState(TypedDict, total=False):
    # Required logical state fields from the S-22 specification.
    world: dict[str, Any] | None
    forecast: dict[str, Any]
    weather_intelligence: dict[str, Any]
    weather_insights: list[dict[str, Any]]
    weather_adjustment: dict[str, Any]
    policy: dict[str, Any]
    proposals: Annotated[list[dict[str, Any]], operator.add]
    plan: dict[str, Any] | None
    safety: dict[str, Any] | None
    explanation: dict[str, Any] | None
    advice: dict[str, Any] | None

    # Cycle identity, execution metadata and supporting evidence.
    cycle_id: str
    trigger: str
    started_at: float
    started_monotonic: float | None
    observed_at: float | None
    executed_at: float | None
    finished_at: float | None
    duration_ms: float | None
    active_node: str | None
    mode: str | None
    provenance: str
    snapshot_ref: str | None
    resource: dict[str, Any]
    urgency: dict[str, Any]
    commands: list[dict[str, Any]]
    node_results: Annotated[list[dict[str, Any]], operator.add]
    errors: Annotated[list[dict[str, Any]], operator.add]
    status: str
