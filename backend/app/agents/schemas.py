"""Validated structured schemas for the S-22 LangGraph orchestration.

Proposals are advisory data only. No schema field can carry raw MQTT, a
publish callback, a transport or an executable command. Validation errors are
explicit and unknown farm/resource identifiers are rejected before allocation.
"""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

AgentName = Literal["irrigation", "climate", "crop", "soil"]
TargetType = Literal["farm", "reservoir", "environment", "system"]
ProposalType = Literal[
    "irrigation",
    "climate_observation",
    "rainfall_opportunity",
    "low_rainfall_outlook",
    "heat_water_demand",
    "temperature_trend",
    "weather_uncertain",
    "crop_advisory",
    "soil_advisory",
]
CLIMATE_WEATHER_PROPOSAL_TYPES = frozenset(
    {
        "rainfall_opportunity",
        "low_rainfall_outlook",
        "heat_water_demand",
        "temperature_trend",
        "weather_uncertain",
    }
)
ProposalStatus = Literal["valid", "unavailable", "rejected", "error"]
EvidenceQuality = Literal["valid", "partial", "unavailable", "invalid"]

AGENT_NAMES: tuple[str, ...] = ("irrigation", "climate", "crop", "soil")
GRAPH_NODE_ORDER: tuple[str, ...] = (
    "observe",
    "forecast",
    "irrigation_agent",
    "climate_agent",
    "crop_agent",
    "soil_agent",
    "arbiter",
    "safety",
    "act",
    "explain",
    "log",
)

CROP_AGENT_NOT_CONFIGURED = "CROP_AGENT_NOT_CONFIGURED"
SOIL_AGENT_NOT_CONFIGURED = "SOIL_AGENT_NOT_CONFIGURED"
CLIMATE_OBSERVATIONS_UNAVAILABLE = "CLIMATE_OBSERVATIONS_UNAVAILABLE"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ProposalValues(StrictModel):
    """Numeric or enumerated values proposed by one agent."""

    request_l: float | None = Field(default=None, ge=0.0, le=1_000_000.0)
    urgency: float | None = Field(default=None, ge=0.0, le=1.0)
    band: Literal["low", "moderate", "high", "critical"] | None = None
    moisture_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    air_temperature_c: float | None = Field(default=None, ge=-100.0, le=100.0)
    humidity_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    rain_probability_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    expected_precipitation_mm: float | None = Field(default=None, ge=0.0, le=10_000.0)
    temperature_c: float | None = Field(default=None, ge=-100.0, le=100.0)
    temperature_trend_c: float | None = Field(default=None, ge=-100.0, le=100.0)

    @field_validator("*")
    @classmethod
    def _finite(cls, value: Any) -> Any:
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("non-finite numerical values are rejected")
        return value


class AgentProposal(StrictModel):
    """One structured agent proposal. Never an executable command."""

    agent: AgentName
    target_type: TargetType
    target_id: str = Field(min_length=1, max_length=64)
    proposal_type: ProposalType
    proposed_values: ProposalValues = Field(default_factory=ProposalValues)
    reason_codes: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)
    forecast_refs: dict[str, Any] = Field(default_factory=dict)
    evidence_quality: EvidenceQuality
    provenance: str = Field(min_length=1, max_length=32)
    timestamp: float = Field(ge=0.0)
    status: ProposalStatus
    recommendation: str | None = Field(default=None, max_length=600)
    validation_errors: list[str] = Field(default_factory=list)

    @field_validator("timestamp")
    @classmethod
    def _finite_timestamp(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("timestamp must be finite")
        return value

    @model_validator(mode="after")
    def _supported_by_evidence(self) -> AgentProposal:
        if self.status != "valid":
            return self
        if not any(value is not None for value in self.proposed_values.model_dump().values()):
            raise ValueError("VALID_PROPOSAL_HAS_NO_VALUES")
        if self.agent == "irrigation":
            if self.proposal_type != "irrigation":
                raise ValueError("IRRIGATION_AGENT_PROPOSAL_TYPE_MISMATCH")
            if self.proposed_values.urgency is None:
                raise ValueError("IRRIGATION_PROPOSAL_WITHOUT_S10_URGENCY")
            if self.proposed_values.request_l is not None and self.proposed_values.request_l > 0.0:
                if self.evidence_quality != "valid" or self.proposed_values.moisture_pct is None:
                    raise ValueError("PROPOSAL_UNSUPPORTED_BY_EVIDENCE")
        if self.agent in ("crop", "soil"):
            # No verified crop knowledge base or soil advisory rules exist yet.
            raise ValueError("AGENT_NOT_CONFIGURED_CANNOT_PRODUCE_VALID_PROPOSALS")
        if self.agent == "climate":
            if self.proposal_type == "climate_observation":
                if not any(
                    self.proposed_values.model_dump().get(key) is not None
                    for key in (
                        "air_temperature_c",
                        "humidity_pct",
                        "rain_probability_pct",
                        "expected_precipitation_mm",
                        "temperature_c",
                        "temperature_trend_c",
                    )
                ) and not self.evidence.get("observations"):
                    raise ValueError("CLIMATE_PROPOSAL_UNSUPPORTED_BY_EVIDENCE")
            elif self.proposal_type in CLIMATE_WEATHER_PROPOSAL_TYPES:
                if self.proposal_type == "weather_uncertain":
                    raise ValueError("WEATHER_UNCERTAIN_CANNOT_BE_A_VALID_PROPOSAL")
                insight_ids = self.evidence.get("insight_ids")
                insights = self.evidence.get("insights")
                if not isinstance(insight_ids, list) or not insight_ids:
                    raise ValueError("CLIMATE_WEATHER_PROPOSAL_WITHOUT_INSIGHT_EVIDENCE")
                if not isinstance(insights, list) or not insights:
                    raise ValueError("CLIMATE_WEATHER_PROPOSAL_WITHOUT_INSIGHT_EVIDENCE")
                if (
                    not isinstance(self.evidence.get("weather_evidence"), dict)
                    or not self.evidence["weather_evidence"]
                ):
                    raise ValueError("CLIMATE_WEATHER_PROPOSAL_WITHOUT_FORECAST_EVIDENCE")
                if not self.evidence.get("source") or not self.evidence.get("provenance"):
                    raise ValueError("CLIMATE_WEATHER_PROPOSAL_WITHOUT_PROVENANCE")
                if not self.recommendation or not self.recommendation.strip():
                    raise ValueError("CLIMATE_WEATHER_PROPOSAL_WITHOUT_RECOMMENDATION")
            else:
                raise ValueError("CLIMATE_AGENT_PROPOSAL_TYPE_MISMATCH")
        return self


def allowed_target_ids(
    farm_ids: set[str] | frozenset[str],
    reservoir_id: str = "reservoir",
) -> dict[TargetType, set[str]]:
    return {
        "farm": set(farm_ids),
        "reservoir": {reservoir_id},
        "environment": {"environment"},
        "system": {"crop", "soil", "system"},
    }


def validate_agent_proposal(
    payload: Any,
    *,
    allowed_targets: dict[str, set[str]],
) -> AgentProposal:
    """Validate schema, finite values and target identifiers.

    Raises pydantic.ValidationError or ValueError for unknown identifiers.
    """
    proposal = AgentProposal.model_validate(payload)
    known = allowed_targets.get(proposal.target_type, set())
    if proposal.target_id not in known:
        raise ValueError(f"UNKNOWN_TARGET:{proposal.target_type}:{proposal.target_id}")
    return proposal


class NodeResult(StrictModel):
    node: str
    status: Literal["ok", "unavailable", "error", "skipped"]
    started_at: float
    duration_ms: float = Field(ge=0.0)
    summary: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class GraphError(StrictModel):
    node: str
    code: str
    message: str


class GraphStateModel(BaseModel):
    """Validated state for one isolated decision cycle."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    cycle_id: str = Field(min_length=1, max_length=64)
    trigger: str = Field(min_length=1, max_length=32)
    started_at: float = Field(ge=0.0)
    started_monotonic: float | None = Field(default=None, ge=0.0)
    observed_at: float | None = Field(default=None, ge=0.0)
    executed_at: float | None = Field(default=None, ge=0.0)
    finished_at: float | None = Field(default=None, ge=0.0)
    duration_ms: float | None = Field(default=None, ge=0.0)
    active_node: str | None = None
    mode: str | None = None
    provenance: str = "UNKNOWN"
    snapshot_ref: str | None = None
    world: dict[str, Any] | None = None
    resource: dict[str, Any] = Field(default_factory=dict)
    forecast: dict[str, Any] = Field(default_factory=dict)
    weather_intelligence: dict[str, Any] = Field(default_factory=dict)
    weather_insights: list[dict[str, Any]] = Field(default_factory=list)
    weather_adjustment: dict[str, Any] = Field(default_factory=dict)
    policy: dict[str, Any] = Field(default_factory=dict)
    urgency: dict[str, Any] = Field(default_factory=dict)
    proposals: list[AgentProposal] = Field(default_factory=list)
    plan: dict[str, Any] | None = None
    safety: dict[str, Any] | None = None
    commands: list[dict[str, Any]] = Field(default_factory=list)
    explanation: dict[str, Any] | None = None
    advice: dict[str, Any] | None = None
    node_results: list[NodeResult] = Field(default_factory=list)
    errors: list[GraphError] = Field(default_factory=list)
    status: Literal["running", "completed", "partial", "failed"] = "running"


class ExplanationPayload(StrictModel):
    source: Literal["deterministic_template"] = "deterministic_template"
    llm_enabled: Literal[False] = False
    system: str
    farms: list[dict[str, Any]] = Field(default_factory=list)
    safety: list[dict[str, Any]] = Field(default_factory=list)
    context: dict[str, Any] = Field(default_factory=dict)


class AdvicePayload(StrictModel):
    source: Literal["deterministic_template"] = "deterministic_template"
    items: list[dict[str, Any]] = Field(default_factory=list)
    note: str = "Advisory only. Not an executed command."
