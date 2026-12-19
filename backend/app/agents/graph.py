"""LangGraph orchestration for the S-22 multi-agent decision pipeline.

Graph:
    observe -> forecast -> irrigation_agent -> climate_agent -> crop_agent
    -> soil_agent -> arbiter -> safety -> act -> explain -> log

The graph owns orchestration only. It reuses S-10 urgency, S-11 allocation,
S-14 safety and S-12 actuation. Agents never receive a transport, MQTT client
or actuator handle. No node calls an LLM.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from backend.app.agents import compat as _agent_compat  # noqa: F401 - shim before LangGraph
from backend.app.agents.schemas import (
    AGENT_NAMES,
    CLIMATE_OBSERVATIONS_UNAVAILABLE,
    CROP_AGENT_NOT_CONFIGURED,
    SOIL_AGENT_NOT_CONFIGURED,
    AdvicePayload,
    AgentProposal,
    ExplanationPayload,
    GraphStateModel,
    NodeResult,
    ProposalValues,
    allowed_target_ids,
    validate_agent_proposal,
)
from backend.app.agents.state import AgentGraphState
from backend.app.engine import safety as safety_engine
from backend.app.engine.actuation import (
    CONTRACT_ACTUATOR,
    DONE,
    SIMULATED_DISPATCHED,
    command_id_for,
)
from backend.app.engine.allocator import (
    STATUS_PREVIEW,
    ConsumerSpec,
    ResourceState,
    consumer_need,
)
from backend.app.models import utcnow
from backend.app.pack_config import load_allocation_policy, load_weather_intelligence_config
from backend.app.urgency_service import UrgencyService
from backend.app.weather.intelligence import (
    active_insights,
    analyze_weather_payload,
)

AGENT_GRAPH_VERSION = "s22-1.0.0"
PROJECTED_PROPOSAL_AGENTS: tuple[str, ...] = AGENT_NAMES

ENVIRONMENT_METRICS = ("air_temp_c", "humidity_pct", "soil_temp_c")
INVALID_MOISTURE_QUALITIES = frozenset({"missing", "out_of_range", "sensor_error"})


class EventSink:
    """Protocol-like base; concrete sinks only need publish()."""

    def publish(self, event: str, data: Mapping[str, Any]) -> bool:  # pragma: no cover
        raise NotImplementedError


@dataclass
class GraphDependencies:
    database: Any | None
    state: Any
    forecast: Any | None = None
    reservoir_forecast: Any | None = None
    weather: Any | None = None
    weather_intelligence: Any | None = None
    urgency: Any | None = None
    allocation: Any | None = None
    safety: Any | None = None
    actuation: Any | None = None
    control: Any | None = None
    simulation_status: Callable[[], dict[str, Any] | None] | None = None
    events: Any | None = None
    clock: Callable[[], datetime] = utcnow
    hardware: str = "unknown"
    persist_decision: Callable[[dict[str, Any]], str | None] | None = None
    on_progress: Callable[[str, dict[str, Any]], None] | None = None


def _epoch(value: datetime) -> float:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return float(value.timestamp())


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except TypeError, ValueError:
        return None
    return number if math.isfinite(number) else None


def _json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


class AgentGraphNodes:
    """Node implementations bound to one dependency set, stateless per cycle."""

    def __init__(self, deps: GraphDependencies) -> None:
        self.deps = deps

    # ------------------------------------------------------------------
    # Node mechanics
    # ------------------------------------------------------------------
    def _now(self) -> float:
        try:
            return _epoch(self.deps.clock())
        except Exception:  # noqa: BLE001
            return time.time()

    def _provenance(self) -> str:
        raw = (self.deps.hardware or "").strip().lower()
        if raw in ("sim", "simulated", "simulator"):
            return "SIMULATED"
        if raw in ("real", "hardware", "physical"):
            return "PHYSICAL"
        if raw == "mixed":
            return "MIXED"
        return "UNKNOWN"

    def _finish(
        self,
        name: str,
        state: Mapping[str, Any],
        started: float,
        status: str,
        updates: dict[str, Any],
        *,
        summary: dict[str, Any] | None = None,
        error: str | None = None,
        extra_errors: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        duration_ms = round(max(0.0, (time.monotonic() - started) * 1000.0), 3)
        result = NodeResult(
            node=name,
            status=status,  # type: ignore[arg-type]
            started_at=time.time(),
            duration_ms=duration_ms,
            summary=_json_safe(summary or {}),
            error=error,
        ).model_dump(mode="json")
        update = dict(updates)
        update["active_node"] = name
        update["node_results"] = [result]
        if extra_errors:
            update["errors"] = extra_errors
        self._publish_progress(state, name, status, result)
        return update

    def _publish_progress(
        self, state: Mapping[str, Any], name: str, status: str, result: dict[str, Any]
    ) -> None:
        if self.deps.on_progress is not None:
            try:
                self.deps.on_progress(name, dict(result))
            except Exception:  # noqa: BLE001 - progress observation is best effort
                pass
        events = self.deps.events
        if events is None:
            return
        try:
            events.publish(
                "decision",
                {
                    "cycle_id": state.get("cycle_id"),
                    "status": "running",
                    "active_node": name,
                    "node": name,
                    "node_status": status,
                    "node_result": result,
                    "timestamp": self._now(),
                },
            )
        except Exception:  # noqa: BLE001 - observability never breaks a cycle
            pass

    def _result(
        self,
        name: str,
        state: Mapping[str, Any],
        started: float,
        status: str,
        updates: dict[str, Any],
        *,
        summary: dict[str, Any] | None = None,
        errors: list[dict[str, Any]] | None = None,
        error: str | None = None,
    ) -> dict[str, Any]:
        return self._finish(
            name,
            state,
            started,
            status,
            updates,
            summary=summary,
            error=error,
            extra_errors=errors or None,
        )

    # ------------------------------------------------------------------
    # OBSERVE
    # ------------------------------------------------------------------
    def observe(self, state: AgentGraphState) -> dict[str, Any]:
        started = time.monotonic()
        errors: list[dict[str, Any]] = []
        try:
            snapshot = self.deps.state.snapshot()
            world = snapshot.model_dump(mode="json")
            canonical = json.dumps(world, sort_keys=True, separators=(",", ":"), default=str)
            snapshot_ref = "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]
            observed_at = float(world.get("timestamp") or self._now())
        except Exception as exc:  # noqa: BLE001
            errors.append(
                {
                    "node": "observe",
                    "code": "WORLD_SNAPSHOT_FAILED",
                    "message": str(exc),
                }
            )
            return self._result(
                "observe",
                state,
                started,
                "error",
                {
                    "world": None,
                    "observed_at": self._now(),
                    "snapshot_ref": None,
                    "resource": {"available": False, "reason": "WORLD_SNAPSHOT_FAILED"},
                    "policy": {},
                    "provenance": self._provenance(),
                    "mode": None,
                },
                summary={"error": "WORLD_SNAPSHOT_FAILED"},
                errors=errors,
                error=str(exc),
            )

        mode = str(getattr(self.deps.state, "mode", "observe") or "observe").upper()
        drought: dict[str, Any] = {
            "available": False,
            "active": False,
            "reason": "CONTROL_UNAVAILABLE",
        }
        kill_switch: dict[str, Any] = {
            "state": "unknown",
            "authoritative": False,
            "source": "control_unavailable",
        }
        control_checked = False
        if self.deps.control is not None:
            try:
                control_status = self.deps.control.status()
                mode_block = control_status.get("mode") or {}
                mode = str(mode_block.get("mode") or mode).upper()
                drought = dict(control_status.get("drought") or {})
                drought["available"] = True
                kill_switch = dict(control_status.get("kill_switch") or kill_switch)
                control_checked = True
            except Exception as exc:  # noqa: BLE001
                errors.append(
                    {
                        "node": "observe",
                        "code": "CONTROL_STATE_ERROR",
                        "message": str(exc),
                    }
                )

        resource: dict[str, Any] = {
            "available": False,
            "volume_l": None,
            "capacity_l": None,
            "source": None,
            "reason": "RESOURCE_VOLUME_UNAVAILABLE",
        }
        if self.deps.simulation_status is not None:
            try:
                sim = self.deps.simulation_status()
                reservoir = sim.get("reservoir") if isinstance(sim, Mapping) else None
                if (
                    isinstance(sim, Mapping)
                    and str(sim.get("provenance") or "").upper() == "SIMULATED"
                    and isinstance(reservoir, Mapping)
                ):
                    volume = _finite_number(reservoir.get("volume_l"))
                    capacity = _finite_number(reservoir.get("capacity_l"))
                    if (
                        volume is not None
                        and capacity is not None
                        and volume >= 0.0
                        and capacity > 0.0
                    ):
                        resource = {
                            "available": True,
                            "volume_l": volume,
                            "capacity_l": capacity,
                            "source": "simulation_runtime_status",
                            "reason": None,
                            "run_id": sim.get("run_id"),
                            "scenario_id": sim.get("scenario_id"),
                            "simulation_state": sim.get("state"),
                        }
                    else:
                        resource["reason"] = "RESOURCE_VOLUME_INVALID"
                else:
                    resource["reason"] = "SIMULATION_RESERVOIR_UNAVAILABLE"
            except Exception:  # noqa: BLE001
                resource["reason"] = "SIMULATION_STATUS_ERROR"

        policy = {
            "pack": getattr(self.deps.state, "pack", None),
            "mode": mode,
            "drought": drought,
            "kill_switch": kill_switch,
            "control_checked": control_checked,
            "llm_enabled": False,
        }
        provenance = self._provenance()
        summaries = {
            "world_timestamp": int(observed_at),
            "mode": mode,
            "drought_active": bool(drought.get("active")),
            "provenance": provenance,
            "resource_available": bool(resource.get("available")),
            "farm_count": len(world.get("farms") or []),
            "reservoir_present": bool(world.get("reservoir")),
            "calibrated_metrics": sum(
                1
                for node in [*(world.get("farms") or []), world.get("reservoir") or {}]
                for metric in (node.get("metrics") or [])
                if metric.get("calibrated") is True
            ),
        }
        return self._result(
            "observe",
            state,
            started,
            "error" if errors else "ok",
            {
                "world": world,
                "observed_at": observed_at,
                "executed_at": self._now(),
                "snapshot_ref": snapshot_ref,
                "resource": resource,
                "policy": policy,
                "provenance": provenance,
                "mode": mode,
            },
            summary=summaries,
            errors=errors,
            error=errors[0]["message"] if errors else None,
        )

    # ------------------------------------------------------------------
    # FORECAST
    # ------------------------------------------------------------------
    def forecast(self, state: AgentGraphState) -> dict[str, Any]:
        started = time.monotonic()
        errors: list[dict[str, Any]] = []
        now = float(state.get("observed_at") or self._now())
        farm_forecasts: dict[str, dict[str, Any]] = {}
        farm_reason: str | None = None
        if self.deps.forecast is None:
            farm_reason = "FORECAST_SERVICE_UNAVAILABLE"
        else:
            try:
                payload = self.deps.forecast.forecast_all(now=now)
                farms = payload.get("farms", []) if isinstance(payload, Mapping) else []
                for item in farms:
                    if not isinstance(item, Mapping) or not item.get("farm_id"):
                        continue
                    farm_id = str(item["farm_id"])
                    farm_forecasts[farm_id] = self._compact_farm_forecast(item)
            except Exception as exc:  # noqa: BLE001
                farm_reason = f"FORECAST_READ_FAILED:{exc.__class__.__name__}"
                errors.append(
                    {
                        "node": "forecast",
                        "code": "FORECAST_READ_FAILED",
                        "message": str(exc),
                    }
                )

        reservoir_payload: dict[str, Any]
        if self.deps.reservoir_forecast is None:
            reservoir_payload = {
                "available": False,
                "status": "unavailable",
                "reason": "RESERVOIR_FORECAST_SERVICE_UNAVAILABLE",
            }
        else:
            try:
                raw = self.deps.reservoir_forecast.forecast(now=now)
                reservoir_payload = self._compact_reservoir_forecast(raw, now)
            except Exception as exc:  # noqa: BLE001
                reservoir_payload = {
                    "available": False,
                    "status": "unavailable",
                    "reason": f"RESERVOIR_FORECAST_READ_FAILED:{exc.__class__.__name__}",
                }
                errors.append(
                    {
                        "node": "forecast",
                        "code": "RESERVOIR_FORECAST_READ_FAILED",
                        "message": str(exc),
                    }
                )

        # S-22A: prefer the simulator forecast while a simulated scenario is
        # active (live Open-Meteo must never silently replace scenario weather).
        # Otherwise consume the existing S-19 WeatherService payload.
        weather_payload: dict[str, Any] | None = None
        weather_feature: dict[str, Any]
        weather_source_kind = "WeatherService"
        if self.deps.simulation_status is not None:
            try:
                sim = self.deps.simulation_status()
            except Exception:  # noqa: BLE001 - simulator status is optional evidence
                sim = None
            if isinstance(sim, Mapping):
                sim_weather = sim.get("weather")
                sim_state = str(sim.get("state") or "").lower()
                if (
                    isinstance(sim_weather, Mapping)
                    and isinstance(sim_weather.get("hourly"), list)
                    and sim_weather.get("simulated") is True
                    and sim_state not in ("idle", "error", "")
                ):
                    weather_payload = dict(sim_weather)
                    raw_feature = weather_payload.get("feature") or weather_payload.get(
                        "derived_rain_feature"
                    )
                    weather_feature = (
                        dict(raw_feature)
                        if isinstance(raw_feature, Mapping)
                        else {
                            "available": False,
                            "value": None,
                            "unit": "%",
                            "status": "unavailable",
                            "reason": "SIMULATED_WEATHER_FEATURE_INVALID",
                            "source": weather_payload.get("source"),
                        }
                    )
                    weather_feature.setdefault("source", weather_payload.get("source"))
                    weather_feature.setdefault("provider", weather_payload.get("provider"))
                    weather_feature.setdefault("simulated", True)
                    weather_source_kind = "SimulatorWeather"
        if weather_payload is None:
            if self.deps.weather is None:
                weather_feature = {
                    "available": False,
                    "value": None,
                    "unit": "%",
                    "status": "unavailable",
                    "reason": "WEATHER_SERVICE_UNAVAILABLE",
                    "source": None,
                }
            else:
                try:
                    if hasattr(self.deps.weather, "payload"):
                        raw_payload = self.deps.weather.payload(now)
                        if isinstance(raw_payload, Mapping):
                            weather_payload = dict(raw_payload)
                    raw_feature = (
                        weather_payload.get("feature")
                        if isinstance(weather_payload, Mapping)
                        else self.deps.weather.feature(now)
                    )
                    weather_feature = (
                        dict(raw_feature)
                        if isinstance(raw_feature, Mapping)
                        else {
                            "available": False,
                            "value": None,
                            "reason": "WEATHER_FEATURE_INVALID",
                            "source": None,
                        }
                    )
                except Exception as exc:  # noqa: BLE001
                    weather_feature = {
                        "available": False,
                        "value": None,
                        "unit": "%",
                        "status": "unavailable",
                        "reason": f"WEATHER_READ_FAILED:{exc.__class__.__name__}",
                        "source": None,
                    }
                    errors.append(
                        {
                            "node": "forecast",
                            "code": "WEATHER_READ_FAILED",
                            "message": str(exc),
                        }
                    )
        if weather_payload is None:
            weather_payload = {
                "status": "UNAVAILABLE",
                "reason": weather_feature.get("reason") or "WEATHER_SERVICE_UNAVAILABLE",
                "provider": weather_feature.get("provider") or "unknown",
                "source": weather_feature.get("source"),
                "hourly": [],
                "enabled": False,
            }

        intelligence_engine = self.deps.weather_intelligence
        if intelligence_engine is not None and hasattr(intelligence_engine, "analyze"):
            try:
                intelligence = intelligence_engine.analyze(weather_payload, now=now)
            except Exception:  # noqa: BLE001 - analysis failure stays explicit
                intelligence = analyze_weather_payload(
                    {
                        "status": "ERROR",
                        "error_reason": "WEATHER_INTELLIGENCE_FAILED",
                        "provider": weather_payload.get("provider"),
                        "source": weather_payload.get("source"),
                        "hourly": [],
                    },
                    now=now,
                    config=load_weather_intelligence_config(
                        getattr(self.deps.state, "pack", "irrigation")
                    ),
                )
        else:
            intelligence = analyze_weather_payload(
                weather_payload,
                now=now,
                config=load_weather_intelligence_config(
                    getattr(self.deps.state, "pack", "irrigation")
                ),
            )
        weather_insights = active_insights(intelligence, now)

        forecast_state = {
            "generated_at": now,
            "farm_forecasts": farm_forecasts,
            "farm_forecast_service_available": self.deps.forecast is not None,
            "farm_forecast_unavailable_reason": farm_reason,
            "farm_forecast_count": len(farm_forecasts),
            "reservoir_forecast": reservoir_payload,
            "weather": weather_feature,
            "weather_feature_available": bool(weather_feature.get("available")),
            "weather_unavailable_reason": (
                None if weather_feature.get("available") else weather_feature.get("reason")
            ),
            "weather_snapshot": intelligence.get("weather_snapshot"),
            "weather_features": {
                "six_hour_rain": weather_feature,
                "rainfall": intelligence.get("rainfall"),
                "temperature": intelligence.get("temperature"),
                "trends": intelligence.get("trends", []),
            },
            "weather_intelligence": intelligence,
            "weather_insights": weather_insights,
            "weather_intelligence_available": bool(intelligence.get("available")),
            "weather_intelligence_status": intelligence.get("status"),
            "weather_intelligence_reason": intelligence.get("reason")
            or (intelligence.get("provider_issue") or {}).get("reason"),
            "provenance": {
                "farm_forecast": "S-17 ForecastService",
                "reservoir_forecast": "S-20 ReservoirForecastService",
                "weather": weather_source_kind,
                "weather_provenance": intelligence.get("provenance"),
                "sources": ["S-17", "S-20", "S-19"],
            },
        }
        summary = {
            "farm_forecast_count": len(farm_forecasts),
            "farm_forecast_unavailable_reason": farm_reason,
            "reservoir_forecast_available": bool(reservoir_payload.get("available")),
            "reservoir_forecast_reason": reservoir_payload.get("reason"),
            "weather_available": bool(weather_feature.get("available")),
            "weather_reason": weather_feature.get("reason"),
            "weather_intelligence_available": bool(intelligence.get("available")),
            "weather_intelligence_status": intelligence.get("status"),
            "weather_insight_count": len(weather_insights),
        }
        return self._result(
            "forecast",
            state,
            started,
            "error" if errors else "ok",
            {
                "forecast": forecast_state,
                "weather_intelligence": intelligence,
                "weather_insights": weather_insights,
            },
            summary=summary,
            errors=errors,
            error=errors[0]["message"] if errors else None,
        )

    @staticmethod
    def _compact_farm_forecast(item: Mapping[str, Any]) -> dict[str, Any]:
        keys = (
            "farm_id",
            "configured",
            "deployment_status",
            "status",
            "status_reason",
            "reasons",
            "forecast_timestamp",
            "last_input_timestamp",
            "current_moisture",
            "critical_threshold",
            "wilt_threshold",
            "target_moisture",
            "predicted_moisture_30m",
            "predicted_moisture_60m",
            "forecast_30m",
            "forecast_60m",
            "ttc_hours",
            "ttc_status",
            "ttc_model",
            "ttc_reason",
            "ttc_details",
            "model_version",
        )
        compact = {key: item.get(key) for key in keys if key in item}
        return _json_safe(compact)

    @staticmethod
    def _compact_reservoir_forecast(raw: Any, now: float) -> dict[str, Any]:
        if not isinstance(raw, Mapping):
            return {
                "available": False,
                "status": "unavailable",
                "reason": "RESERVOIR_FORECAST_INVALID",
                "generated_at": now,
            }
        keys = (
            "available",
            "status",
            "reason",
            "reason_code",
            "stale",
            "valid",
            "trustworthy",
            "computed_at",
            "generated_at",
            "forecast_horizon_h",
            "horizon_s",
            "current_level_pct",
            "current_timestamp",
            "depletion_rate_pp_per_hour",
            "time_to_floor_hours",
            "estimated_hours_to_reserve_floor",
            "crossing_timestamp",
            "confidence",
            "residual_mad_pp",
            "trend_unstable",
            "horizon_exceeded",
            "predicts_reserve_breach",
            "predicts_reserve_floor_breach",
            "predicts_reserve_breach_before_refill",
            "drought_decision",
            "decision_reason",
            "data_quality",
            "sample_count",
            "span_s",
            "provenance",
            "pack_version",
            "model",
            "model_name",
            "volume_mapping",
            "weather_provenance",
        )
        compact = {key: raw.get(key) for key in keys if key in raw}
        compact.setdefault("generated_at", now)
        return _json_safe(compact)

    # ------------------------------------------------------------------
    # Proposal helpers and agents
    # ------------------------------------------------------------------
    def _proposal(
        self,
        payload: dict[str, Any],
        *,
        allowed_targets: dict[str, set[str]],
        agent: str,
        target_type: str,
        target_id: str,
        proposal_type: str,
        timestamp: float,
        provenance: str,
    ) -> tuple[AgentProposal, list[dict[str, Any]]]:
        try:
            proposal = validate_agent_proposal(payload, allowed_targets=allowed_targets)
            return proposal, []
        except (ValidationError, ValueError, TypeError) as exc:
            messages = [str(exc)]
            if isinstance(exc, ValidationError):
                messages = [
                    f"{'.'.join(str(part) for part in error.get('loc', ()))}: {error.get('msg')}"
                    for error in exc.errors()
                ]
            safe_target = target_id[:64] if target_id else "unknown"
            rejected = AgentProposal(
                agent=agent,  # type: ignore[arg-type]
                target_type=target_type,  # type: ignore[arg-type]
                target_id=safe_target,
                proposal_type=proposal_type,  # type: ignore[arg-type]
                proposed_values=ProposalValues(),
                reason_codes=["PROPOSAL_REJECTED"],
                evidence={"validation_errors": messages},
                forecast_refs={},
                evidence_quality="invalid",
                provenance=provenance or "UNKNOWN",
                timestamp=float(timestamp),
                status="rejected",
                validation_errors=messages,
            )
            errors = [
                {
                    "node": f"{agent}_agent",
                    "code": "PROPOSAL_VALIDATION_FAILED",
                    "message": f"{target_type}:{safe_target}: {'; '.join(messages)}"[:480],
                }
            ]
            return rejected, errors

    def _weather_adjustment(
        self,
        state: Mapping[str, Any],
        nodes: list[Any],
    ) -> dict[str, Any]:
        """Record S-10 weather-adjustment status without changing its formula."""
        forecast_state = state.get("forecast") if isinstance(state.get("forecast"), Mapping) else {}
        weather = (
            forecast_state.get("weather")
            if isinstance(forecast_state.get("weather"), Mapping)
            else {}
        )
        intel = (
            forecast_state.get("weather_intelligence")
            if isinstance(forecast_state.get("weather_intelligence"), Mapping)
            else (
                state.get("weather_intelligence")
                if isinstance(state.get("weather_intelligence"), Mapping)
                else {}
            )
        )
        intel_freshness = (
            intel.get("freshness") if isinstance(intel.get("freshness"), Mapping) else {}
        )
        stale = bool(
            str(weather.get("freshness") or weather.get("status") or "").upper() == "STALE"
            or weather.get("stale") is True
            or str(intel.get("status") or "").lower() == "stale"
            or intel_freshness.get("stale") is True
        )
        weather_available = bool(weather.get("available")) or bool(intel.get("available"))
        per_farm: dict[str, Any] = {}
        statuses: list[str] = []
        for node in nodes:
            if not isinstance(node, Mapping):
                continue
            node_id = str(node.get("node_id") or "")
            if not node_id:
                continue
            rain = node.get("rain") if isinstance(node.get("rain"), Mapping) else {}
            applied = bool(rain.get("applied"))
            rain_available = bool(rain.get("available"))
            if stale:
                status_value = "excluded_stale"
            elif applied:
                status_value = "applied"
            elif not weather_available or not rain_available:
                status_value = "unavailable"
            else:
                status_value = "not_applicable"
            statuses.append(status_value)
            per_farm[node_id] = {
                "status": status_value,
                "applied": applied,
                "rain_probability_pct": rain.get("probability_pct"),
                "available": rain_available,
                "probability_condition_met": rain.get("probability_condition_met"),
                "moisture_condition_met": rain.get("moisture_condition_met"),
                "reason": rain.get("reason") or rain.get("unavailable_reason"),
                "source": rain.get("source"),
            }
        if any(item == "applied" for item in statuses):
            aggregate = "applied"
        elif stale and statuses:
            aggregate = "excluded_stale"
        elif statuses and all(item == "unavailable" for item in statuses):
            aggregate = "unavailable"
        elif any(item == "not_applicable" for item in statuses):
            aggregate = "not_applicable"
        else:
            aggregate = "unavailable"
        reason = (
            "WEATHER_FORECAST_STALE"
            if aggregate == "excluded_stale"
            else intel.get("reason")
            or (intel.get("provider_issue") or {}).get("reason")
            or weather.get("reason")
            if aggregate == "unavailable"
            else "S10_RAIN_CONDITION_NOT_MET"
            if aggregate == "not_applicable"
            else None
        )
        return {
            "status": aggregate,
            "applied": aggregate == "applied",
            "reason": reason,
            "weather_available": weather_available,
            "weather_status": weather.get("status") or weather.get("freshness"),
            "weather_intelligence_status": intel.get("status"),
            "weather_insight_count": len(forecast_state.get("weather_insights") or []),
            "per_farm": per_farm,
            "note": (
                "Records whether the existing S-10 rain discount applied. "
                "The S-10 formula, thresholds and weights are unchanged."
            ),
        }

    def irrigation_agent(self, state: AgentGraphState) -> dict[str, Any]:
        started = time.monotonic()
        errors: list[dict[str, Any]] = []
        proposals: list[AgentProposal] = []
        provenance = str(state.get("provenance") or "UNKNOWN")
        now = float(state.get("observed_at") or self._now())
        world_raw = state.get("world")
        if not isinstance(world_raw, Mapping):
            return self._result(
                "irrigation_agent",
                state,
                started,
                "error",
                {"urgency": {}, "proposals": []},
                summary={"valid": 0, "unavailable": 0, "rejected": 0},
                errors=[
                    {
                        "node": "irrigation_agent",
                        "code": "WORLD_SNAPSHOT_UNAVAILABLE",
                        "message": "Observe node did not produce a world snapshot.",
                    }
                ],
                error="WORLD_SNAPSHOT_UNAVAILABLE",
            )

        from backend.app.api.models import WorldSnapshot

        try:
            snapshot = WorldSnapshot.model_validate(world_raw)
        except Exception as exc:  # noqa: BLE001
            return self._result(
                "irrigation_agent",
                state,
                started,
                "error",
                {"urgency": {}, "proposals": []},
                summary={"valid": 0, "unavailable": 0, "rejected": 0},
                errors=[
                    {
                        "node": "irrigation_agent",
                        "code": "WORLD_SNAPSHOT_INVALID",
                        "message": str(exc),
                    }
                ],
                error=str(exc),
            )

        farm_ids = {farm.node_id for farm in snapshot.farms}
        targets = allowed_target_ids(
            farm_ids, getattr(self.deps.state, "reservoir_node_id", "reservoir")
        )
        forecast_state = state.get("forecast") or {}
        farm_forecasts = forecast_state.get("farm_forecasts") or {}
        weather = forecast_state.get("weather")
        urgency_payload: dict[str, Any] = {}
        if self.deps.urgency is None:
            errors.append(
                {
                    "node": "irrigation_agent",
                    "code": "URGENCY_SERVICE_UNAVAILABLE",
                    "message": "S-10 urgency service is not available.",
                }
            )
        else:
            try:
                rain_input = None
                if self.deps.weather is not None:
                    rain_input = UrgencyService.rain_observation_from_feature(weather, now)
                urgency_payload = self.deps.urgency.evaluate_all(
                    now=now,
                    snapshot=snapshot,
                    forecast_map=(farm_forecasts if self.deps.forecast is not None else None),
                    rain_input=rain_input,
                )
                if not isinstance(urgency_payload, Mapping) or "nodes" not in urgency_payload:
                    raise ValueError("Urgency payload has no nodes.")
                urgency_payload = dict(urgency_payload)
            except Exception as exc:  # noqa: BLE001
                urgency_payload = {}
                errors.append(
                    {
                        "node": "irrigation_agent",
                        "code": "URGENCY_EVALUATION_FAILED",
                        "message": str(exc),
                    }
                )

        nodes = urgency_payload.get("nodes") or []
        if not nodes:
            for farm in snapshot.farms:
                payload = {
                    "agent": "irrigation",
                    "target_type": "farm",
                    "target_id": farm.node_id,
                    "proposal_type": "irrigation",
                    "proposed_values": {},
                    "reason_codes": ["URGENCY_SERVICE_UNAVAILABLE"],
                    "evidence": {"deployment_status": farm.deployment_status},
                    "forecast_refs": {},
                    "evidence_quality": "unavailable",
                    "provenance": provenance,
                    "timestamp": now,
                    "status": "unavailable",
                    "validation_errors": [],
                }
                proposal, rejection_errors = self._proposal(
                    payload,
                    allowed_targets=targets,
                    agent="irrigation",
                    target_type="farm",
                    target_id=farm.node_id,
                    proposal_type="irrigation",
                    timestamp=now,
                    provenance=provenance,
                )
                proposals.append(proposal)
                errors.extend(rejection_errors)
        else:
            try:
                policy = load_allocation_policy(getattr(self.deps.state, "pack", "irrigation"))
            except Exception:  # noqa: BLE001 - policy errors surface as consumer spec errors
                policy = None
            for node in nodes:
                if not isinstance(node, Mapping):
                    continue
                node_id = str(node.get("node_id") or "")
                allowed = node_id in farm_ids
                target_id = node_id if allowed else (node_id or "unknown")
                status_name = str(node.get("status") or "unavailable")
                score = _finite_number(node.get("score"))
                band = node.get("band")
                moisture = node.get("moisture") if isinstance(node.get("moisture"), Mapping) else {}
                moisture_raw = moisture.get("value")
                moisture_value = _finite_number(moisture_raw)
                moisture_quality = str(moisture.get("quality") or "missing")
                calibrated = bool(moisture.get("calibrated")) and moisture_value is not None
                if moisture_value is not None and not (0.0 <= moisture_value <= 100.0):
                    moisture_value = None
                trend = node.get("trend") if isinstance(node.get("trend"), Mapping) else {}
                ttc_hours = _finite_number(trend.get("ttc_hours"))
                reasons = [str(item) for item in (node.get("reasons") or [])]
                codes: list[str] = list(reasons)
                if isinstance(band, str) and band:
                    codes.append(band)
                if ttc_hours is not None:
                    codes.append(f"ttc_{ttc_hours:.1f}h")

                spec: ConsumerSpec | None = (
                    policy.consumer(node_id)
                    if policy is not None and hasattr(policy, "consumer")
                    else None
                )
                request_l: float | None = None
                urgency_valid = (
                    status_name == "scored"
                    and score is not None
                    and calibrated
                    and moisture_quality == "valid"
                )
                if urgency_valid and spec is not None and spec.target is not None:
                    try:
                        if moisture_value is not None:
                            request_l = round(
                                float(
                                    consumer_need(
                                        spec.target,
                                        moisture_value,
                                        spec.pct_per_litre,
                                    )
                                ),
                                6,
                            )
                    except Exception:  # noqa: BLE001 - conversion unavailable -> no request
                        request_l = None
                    if moisture_value is not None and spec.target is not None:
                        codes.append(
                            "below_target"
                            if moisture_value < float(spec.target)
                            else "above_target"
                        )

                forecast_ref = farm_forecasts.get(node_id)
                if not isinstance(forecast_ref, Mapping):
                    forecast_ref = {
                        "available": False,
                        "reason": forecast_state.get("farm_forecast_unavailable_reason")
                        or "FORECAST_UNAVAILABLE",
                    }
                components = (
                    node.get("components") if isinstance(node.get("components"), Mapping) else {}
                )
                evidence = {
                    "urgency_status": status_name,
                    "urgency_reasons": reasons,
                    "urgency_method": urgency_payload.get("method"),
                    "moisture": {
                        "value": moisture_value,
                        "quality": moisture_quality,
                        "calibrated": bool(moisture.get("calibrated")),
                        "unit": moisture.get("unit"),
                        "received_at": moisture.get("received_at"),
                    },
                    "components": components,
                    "trend": {
                        "available": bool(trend.get("available")),
                        "method": trend.get("method"),
                        "ttc_hours": ttc_hours,
                        "reason": trend.get("reason") or trend.get("ttc_reason"),
                    },
                    "rain": node.get("rain") if isinstance(node.get("rain"), Mapping) else {},
                    "watering": node.get("watering"),
                }
                if status_name == "scored" and score is not None and calibrated:
                    evidence_quality = "valid" if moisture_quality == "valid" else "partial"
                elif moisture_quality in INVALID_MOISTURE_QUALITIES and not calibrated:
                    evidence_quality = "unavailable"
                else:
                    evidence_quality = "unavailable"
                proposal_status = (
                    "valid" if urgency_valid and request_l is not None else "unavailable"
                )
                if proposal_status == "unavailable":
                    if status_name != "scored":
                        codes.append(f"URGENCY_{status_name.upper()}")
                    if moisture_quality != "valid":
                        codes.append(f"MOISTURE_{moisture_quality.upper()}")
                    if request_l is None:
                        codes.append("REQUEST_LITRES_UNAVAILABLE")
                values: dict[str, Any] = {
                    "request_l": request_l if proposal_status == "valid" else None,
                    "urgency": round(score, 6) if score is not None else None,
                    "band": band if band in ("low", "moderate", "high", "critical") else None,
                    "moisture_pct": (
                        round(moisture_value, 6) if moisture_value is not None else None
                    ),
                }
                payload = {
                    "agent": "irrigation",
                    "target_type": "farm",
                    "target_id": target_id,
                    "proposal_type": "irrigation",
                    "proposed_values": values,
                    "reason_codes": list(dict.fromkeys(codes)),
                    "evidence": evidence,
                    "forecast_refs": dict(forecast_ref),
                    "evidence_quality": evidence_quality,
                    "provenance": provenance,
                    "timestamp": now,
                    "status": proposal_status,
                    "validation_errors": [],
                }
                proposal, rejection_errors = self._proposal(
                    payload,
                    allowed_targets=targets,
                    agent="irrigation",
                    target_type="farm",
                    target_id=target_id,
                    proposal_type="irrigation",
                    timestamp=now,
                    provenance=provenance,
                )
                proposals.append(proposal)
                errors.extend(rejection_errors)

        proposal_dicts = [item.model_dump(mode="json") for item in proposals]
        weather_adjustment = self._weather_adjustment(state, nodes)
        valid = sum(1 for item in proposals if item.status == "valid")
        unavailable = sum(1 for item in proposals if item.status == "unavailable")
        rejected = sum(1 for item in proposals if item.status == "rejected")
        return self._result(
            "irrigation_agent",
            state,
            started,
            "error" if errors else "ok",
            {
                "urgency": urgency_payload,
                "proposals": proposal_dicts,
                "weather_adjustment": weather_adjustment,
            },
            summary={
                "proposals": len(proposals),
                "valid": valid,
                "unavailable": unavailable,
                "rejected": rejected,
                "urgency_scored": urgency_payload.get("scored_count", 0),
            },
            errors=errors,
            error=errors[0]["message"] if errors else None,
        )

    def _environment_observations(self, state: AgentGraphState) -> dict[str, list[dict[str, Any]]]:
        observations: dict[str, list[dict[str, Any]]] = {
            metric: [] for metric in ENVIRONMENT_METRICS
        }
        world = state.get("world")
        if not isinstance(world, Mapping):
            return observations
        nodes = [*(world.get("farms") or [])]
        if isinstance(world.get("reservoir"), Mapping):
            nodes.append(world["reservoir"])
        for node in nodes:
            if not isinstance(node, Mapping) or not node.get("node_id"):
                continue
            for metric in node.get("metrics") or []:
                if not isinstance(metric, Mapping):
                    continue
                name = metric.get("metric")
                if name not in observations:
                    continue
                if metric.get("quality") != "valid":
                    continue
                calibrated = metric.get("calibrated") is True
                # Environmental measurements are direct sensor values. Use the
                # calibrated value when one exists, otherwise the valid raw value.
                raw_value = metric.get("calibrated_value") if calibrated else metric.get("value")
                value = _finite_number(raw_value)
                if value is None:
                    continue
                observations[name].append(
                    {
                        "node_id": str(node.get("node_id")),
                        "metric": name,
                        "value": value,
                        "unit": (metric.get("calibrated_unit") if calibrated else None)
                        or metric.get("unit"),
                        "quality": metric.get("quality"),
                        "calibrated": calibrated,
                        "received_at": metric.get("received_at"),
                    }
                )
        for metric in observations:
            observations[metric].sort(key=lambda item: item["node_id"])
        return observations

    def climate_agent(self, state: AgentGraphState) -> dict[str, Any]:
        started = time.monotonic()
        errors: list[dict[str, Any]] = []
        provenance = str(state.get("provenance") or "UNKNOWN")
        now = float(state.get("observed_at") or self._now())
        world = state.get("world") if isinstance(state.get("world"), Mapping) else {}
        targets = allowed_target_ids(
            {
                str(farm.get("node_id"))
                for farm in (world.get("farms") or [])
                if isinstance(farm, Mapping) and farm.get("node_id")
            },
            getattr(self.deps.state, "reservoir_node_id", "reservoir"),
        )
        observations = self._environment_observations(state)
        forecast_state = state.get("forecast") or {}
        weather = forecast_state.get("weather")
        weather = dict(weather) if isinstance(weather, Mapping) else {}
        intelligence = forecast_state.get("weather_intelligence")
        if not isinstance(intelligence, Mapping):
            intelligence = (
                state.get("weather_intelligence")
                if isinstance(state.get("weather_intelligence"), Mapping)
                else {}
            )
        intelligence = dict(intelligence)
        insight_pool = active_insights(intelligence, now)
        rain_value = None
        if weather.get("available") is True:
            rain_value = _finite_number(weather.get("value"))
            if rain_value is not None and not (0.0 <= rain_value <= 100.0):
                rain_value = None
        air = observations["air_temp_c"][0]["value"] if observations["air_temp_c"] else None
        humidity = (
            observations["humidity_pct"][0]["value"] if observations["humidity_pct"] else None
        )
        if air is not None and not (-100.0 <= air <= 100.0):
            air = None
        if humidity is not None and not (0.0 <= humidity <= 100.0):
            humidity = None
        has_any = any(value is not None for value in (air, humidity, rain_value)) or any(
            observations[name] for name in ("soil_temp_c",)
        )
        codes: list[str] = []
        if air is not None:
            codes.append("AIR_TEMPERATURE_OBSERVED")
        if humidity is not None:
            codes.append("HUMIDITY_OBSERVED")
        if rain_value is not None:
            codes.append("RAIN_PROBABILITY_AVAILABLE")
        if observations["soil_temp_c"]:
            codes.append("SOIL_TEMPERATURE_OBSERVED")
        if intelligence.get("available"):
            codes.append("WEATHER_INTELLIGENCE_AVAILABLE")
        if not has_any:
            codes = [CLIMATE_OBSERVATIONS_UNAVAILABLE]
            if weather.get("reason"):
                codes.append(str(weather["reason"]))
        payload = {
            "agent": "climate",
            "target_type": "environment",
            "target_id": "environment",
            "proposal_type": "climate_observation",
            "proposed_values": {
                "air_temperature_c": air,
                "humidity_pct": humidity,
                "rain_probability_pct": rain_value,
            },
            "reason_codes": list(dict.fromkeys(codes)),
            "evidence": {
                "observations": observations,
                "weather": {
                    "available": bool(weather.get("available")),
                    "status": weather.get("status"),
                    "freshness": weather.get("freshness"),
                    "source": weather.get("source"),
                    "provider": weather.get("provider"),
                    "reason": weather.get("reason"),
                    "forecast_created_at": weather.get("forecast_created_at"),
                    "simulated": bool(weather.get("simulated")),
                    "provenance": weather.get("provenance"),
                },
                "within_site_location": True,
                "note": (
                    "Environmental observations and site-shared weather features only. "
                    "No S-26 climate rule or crop-specific threshold is applied."
                ),
            },
            "forecast_refs": {
                "weather": {
                    "available": bool(weather.get("available")),
                    "reason": weather.get("reason"),
                    "source": weather.get("source"),
                    "forecast_created_at": weather.get("forecast_created_at"),
                    "weather_intelligence_status": intelligence.get("status"),
                    "insight_ids": [item.get("id") for item in insight_pool],
                }
            },
            "evidence_quality": "valid" if has_any else "unavailable",
            "provenance": provenance,
            "timestamp": now,
            "status": "valid" if has_any else "unavailable",
            "validation_errors": [],
        }
        proposal, rejection_errors = self._proposal(
            payload,
            allowed_targets=targets,
            agent="climate",
            target_type="environment",
            target_id="environment",
            proposal_type="climate_observation",
            timestamp=now,
            provenance=provenance,
        )
        proposals: list[AgentProposal] = [proposal]
        errors.extend(rejection_errors)

        # --- S-22A weather-intelligence proposals -------------------------
        def add_weather_proposal(
            *,
            insight: Mapping[str, Any],
            proposal_type: str,
            target_type: str,
            target_id: str,
            values: dict[str, Any],
            recommendation: str,
            extra_evidence: Mapping[str, Any] | None = None,
            extra_codes: list[str] | None = None,
        ) -> None:
            insight_compact = {
                "id": insight.get("id"),
                "type": insight.get("type"),
                "severity": insight.get("severity"),
                "summary": insight.get("summary"),
                "valid_until": insight.get("valid_until"),
                "source": insight.get("source"),
                "provider": insight.get("provider"),
                "provenance": insight.get("provenance"),
                "simulated": insight.get("simulated"),
                "freshness": insight.get("freshness"),
                "evidence": insight.get("evidence"),
                "units": insight.get("units"),
                "supporting_timestamps": insight.get("supporting_timestamps"),
            }
            evidence = {
                "insights": [insight_compact],
                "insight_ids": [insight.get("id")],
                "weather_evidence": insight.get("evidence"),
                "units": insight.get("units"),
                "source": insight.get("source"),
                "provider": insight.get("provider"),
                "provenance": insight.get("provenance"),
                "simulated": bool(insight.get("simulated")),
                "freshness": insight.get("freshness"),
                "valid_until": insight.get("valid_until"),
                "advisory_only": True,
                "issues_command": False,
                "changes_allocation": False,
                "bypasses_safety": False,
                **(dict(extra_evidence) if extra_evidence else {}),
            }
            proposal_payload = {
                "agent": "climate",
                "target_type": target_type,
                "target_id": target_id,
                "proposal_type": proposal_type,
                "proposed_values": values,
                "reason_codes": list(
                    dict.fromkeys(
                        [
                            *(insight.get("reason_codes") or []),
                            "advisory_only_no_command",
                            "does_not_override_s11_or_s14",
                            *(extra_codes or []),
                        ]
                    )
                ),
                "evidence": evidence,
                "forecast_refs": {
                    "weather": {
                        "available": True,
                        "source": insight.get("source"),
                        "provider": insight.get("provider"),
                        "simulated": bool(insight.get("simulated")),
                        "freshness": insight.get("freshness"),
                        "supporting_timestamps": insight.get("supporting_timestamps"),
                        "insight_ids": [insight.get("id")],
                    }
                },
                "evidence_quality": insight.get("evidence_quality") or "valid",
                "provenance": provenance,
                "timestamp": now,
                "status": "valid",
                "recommendation": recommendation,
                "validation_errors": [],
            }
            built, rejected = self._proposal(
                proposal_payload,
                allowed_targets=targets,
                agent="climate",
                target_type=target_type,
                target_id=target_id,
                proposal_type=proposal_type,
                timestamp=now,
                provenance=provenance,
            )
            proposals.append(built)
            errors.extend(rejected)

        proposal_type_map = {
            "rainfall_opportunity": "rainfall_opportunity",
            "rainfall_window_approaching": "rainfall_opportunity",
            "rain_probability_increasing": "rainfall_opportunity",
            "rain_probability_decreasing": "rainfall_opportunity",
            "low_rainfall_outlook": "low_rainfall_outlook",
            "heat_conditions": "heat_water_demand",
            "temperature_rise": "temperature_trend",
            "temperature_drop": "temperature_trend",
        }

        # Soil observations and configured targets are used only to identify
        # farms whose observations indicate potential water stress. These are
        # not evapotranspiration estimates and not crop-specific thresholds.
        farm_moisture: dict[str, float] = {}
        for farm in world.get("farms") or []:
            if not isinstance(farm, Mapping) or farm.get("node_id") not in targets["farm"]:
                continue
            farm_id = str(farm.get("node_id"))
            for metric in farm.get("metrics") or []:
                if not isinstance(metric, Mapping):
                    continue
                if metric.get("metric") not in ("soil_moisture", "soil_raw"):
                    continue
                if metric.get("quality") != "valid":
                    continue
                raw_value = (
                    metric.get("calibrated_value")
                    if metric.get("calibrated") is True
                    else metric.get("value")
                )
                value = _finite_number(raw_value)
                if value is not None and 0.0 <= value <= 100.0:
                    farm_moisture[farm_id] = round(value, 2)
                    break
        consumer_targets: dict[str, float] = {}
        try:
            allocation_policy = load_allocation_policy(
                getattr(self.deps.state, "pack", "irrigation")
            )
            for farm_id in targets["farm"]:
                consumer = allocation_policy.consumer(farm_id)
                if consumer is not None and consumer.target is not None:
                    consumer_targets[farm_id] = float(consumer.target)
        except Exception:  # noqa: BLE001 - missing target means no farm association
            consumer_targets = {}

        for insight in insight_pool:
            insight_type = str(insight.get("type") or "")
            proposal_type = proposal_type_map.get(insight_type)
            if proposal_type is None:
                continue
            evidence = (
                insight.get("evidence") if isinstance(insight.get("evidence"), Mapping) else {}
            )
            values: dict[str, Any] = {}
            if insight_type in ("rainfall_opportunity", "rainfall_window_approaching"):
                values = {
                    "rain_probability_pct": evidence.get("max_probability_pct"),
                    "expected_precipitation_mm": evidence.get("expected_precipitation_mm"),
                }
                recommendation = (
                    "Consider the upcoming rainfall window when reviewing irrigation needs. "
                    "This is advisory only; it does not delay, start or approve irrigation."
                )
            elif insight_type == "low_rainfall_outlook":
                values = {
                    "rain_probability_pct": evidence.get("max_probability_24h_pct"),
                    "expected_precipitation_mm": evidence.get("expected_precipitation_mm_24h"),
                }
                recommendation = (
                    "Review irrigation needs for the next day using the normal decision pipeline. "
                    "This short-term low-rainfall outlook is not a drought "
                    "declaration and does not change allocations."
                )
            elif insight_type == "heat_conditions":
                values = {
                    "air_temperature_c": evidence.get("max_temperature_c"),
                    "temperature_c": evidence.get("max_temperature_c"),
                }
                recommendation = (
                    "Review water demand during the forecast heat window. "
                    "This is supporting context, not a measured evapotranspiration "
                    "estimate or crop-specific limit; "
                    "it does not start irrigation or change allocations."
                )
            elif insight_type in ("temperature_rise", "temperature_drop"):
                values = {
                    "temperature_c": evidence.get("second_block_mean_c"),
                    "temperature_trend_c": evidence.get("temperature_change_c"),
                }
                recommendation = (
                    "Review irrigation needs as forecast temperatures change. "
                    "This is advisory context only; it does not alter allocations, "
                    "start irrigation or override safety."
                )
            else:
                values = {
                    "rain_probability_pct": evidence.get("second_window_max_probability_pct"),
                }
                recommendation = (
                    "Consider the changing rainfall outlook when reviewing irrigation needs. "
                    "This is advisory only; it does not issue commands or change allocations."
                )
            add_weather_proposal(
                insight=insight,
                proposal_type=proposal_type,
                target_type="system",
                target_id="system",
                values=values,
                recommendation=recommendation,
                extra_evidence={"scope": "system", "location_association": "configured_site"},
                extra_codes=["system_level_weather_insight"],
            )

            # Farm-specific associations are created only from configured
            # active farms in the world snapshot under the shared site location.
            if insight_type == "rainfall_opportunity":
                for farm_id in sorted(targets["farm"]):
                    add_weather_proposal(
                        insight=insight,
                        proposal_type="rainfall_opportunity",
                        target_type="farm",
                        target_id=farm_id,
                        values=values,
                        recommendation=(
                            f"For {farm_id}, consider the forecast rainfall window "
                            "when reviewing irrigation needs. "
                            "This is advisory only; it does not start, delay or approve irrigation."
                        ),
                        extra_evidence={
                            "scope": "farm",
                            "farm_id": farm_id,
                            "location_association": "shared_configured_site_location",
                        },
                        extra_codes=[
                            "farm_specific_weather_insight",
                            "shared_location_association",
                        ],
                    )
            elif insight_type == "heat_conditions":
                for farm_id in sorted(targets["farm"]):
                    moisture = farm_moisture.get(farm_id)
                    target = consumer_targets.get(farm_id)
                    if moisture is None or target is None or moisture >= target:
                        continue
                    add_weather_proposal(
                        insight=insight,
                        proposal_type="heat_water_demand",
                        target_type="farm",
                        target_id=farm_id,
                        values=values,
                        recommendation=(
                            f"Farm {farm_id} has observed soil moisture "
                            f"{moisture:.1f}% below its configured target "
                            f"({target:.1f}%) during forecast heat. Review irrigation "
                            "needs through the normal decision pipeline. This is "
                            "supporting context, not measured evapotranspiration, "
                            "and does not start irrigation."
                        ),
                        extra_evidence={
                            "scope": "farm",
                            "farm_id": farm_id,
                            "farm_context": {
                                "soil_moisture_pct": moisture,
                                "configured_target_pct": target,
                                "indicates_potential_water_stress": True,
                                "note": (
                                    "Observed soil moisture compared with configured "
                                    "target; not a crop-specific limit or measured ET."
                                ),
                            },
                            "location_association": "shared_configured_site_location",
                        },
                        extra_codes=[
                            "farm_specific_heat_context",
                            "soil_observation_supports_association",
                        ],
                    )

        weather_uncertain_added = False
        intelligence_status = str(intelligence.get("status") or "unavailable")
        if intelligence_status != "available" or not intelligence.get("available"):
            issue = (
                intelligence.get("provider_issue")
                if isinstance(intelligence.get("provider_issue"), Mapping)
                else {}
            )
            reason = str(
                intelligence.get("reason")
                or issue.get("reason")
                or weather.get("reason")
                or "WEATHER_INTELLIGENCE_UNAVAILABLE"
            )
            recommendation = (
                "Weather intelligence is unavailable or stale; no weather-based "
                "recommendation is made. "
                "Existing deterministic decisions are unchanged and no command is issued."
            )
            uncertainty_payload = {
                "agent": "climate",
                "target_type": "system",
                "target_id": "system",
                "proposal_type": "weather_uncertain",
                "proposed_values": {},
                "reason_codes": list(dict.fromkeys(["WEATHER_INTELLIGENCE_UNAVAILABLE", reason])),
                "evidence": {
                    "provider_issue": dict(issue),
                    "weather_status": weather.get("status") or weather.get("freshness"),
                    "weather_reason": weather.get("reason"),
                    "intelligence_status": intelligence_status,
                    "reason": reason,
                    "source": intelligence.get("source"),
                    "provider": intelligence.get("provider"),
                    "simulated": bool(intelligence.get("simulated") or weather.get("simulated")),
                    "provenance": intelligence.get("provenance"),
                    "freshness": intelligence.get("freshness"),
                    "note": (
                        "Missing, stale or invalid weather produces an explicit "
                        "unavailable result. No strong recommendation is made."
                    ),
                },
                "forecast_refs": {
                    "weather": {
                        "available": bool(weather.get("available")),
                        "reason": weather.get("reason"),
                        "source": weather.get("source"),
                        "provider": weather.get("provider"),
                        "simulated": bool(weather.get("simulated")),
                        "freshness": weather.get("freshness"),
                    }
                },
                "evidence_quality": "unavailable",
                "provenance": provenance,
                "timestamp": now,
                "status": "unavailable",
                "recommendation": recommendation,
                "validation_errors": [],
            }
            uncertain, rejected = self._proposal(
                uncertainty_payload,
                allowed_targets=targets,
                agent="climate",
                target_type="system",
                target_id="system",
                proposal_type="weather_uncertain",
                timestamp=now,
                provenance=provenance,
            )
            proposals.append(uncertain)
            errors.extend(rejected)
            weather_uncertain_added = True

        proposal_dicts = [item.model_dump(mode="json") for item in proposals]
        valid_weather = sum(
            1
            for item in proposals
            if item.agent == "climate"
            and item.status == "valid"
            and item.proposal_type != "climate_observation"
        )
        return self._result(
            "climate_agent",
            state,
            started,
            "error" if errors else ("ok" if (has_any or valid_weather) else "unavailable"),
            {"proposals": proposal_dicts},
            summary={
                "status": proposal.status,
                "reason_codes": proposal.reason_codes,
                "observations": sum(len(items) for items in observations.values()),
                "weather_available": bool(weather.get("available")),
                "weather_intelligence_status": intelligence_status,
                "weather_insights": len(insight_pool),
                "weather_proposals": len(proposals) - 1,
                "weather_uncertain": weather_uncertain_added,
            },
            errors=errors,
            error=errors[0]["message"] if errors else None,
        )

    def crop_agent(self, state: AgentGraphState) -> dict[str, Any]:
        started = time.monotonic()
        provenance = str(state.get("provenance") or "UNKNOWN")
        now = float(state.get("observed_at") or self._now())
        targets = allowed_target_ids(
            {
                str(farm.get("node_id"))
                for farm in (state.get("world") or {}).get("farms", [])
                if isinstance(farm, Mapping) and farm.get("node_id")
            },
            getattr(self.deps.state, "reservoir_node_id", "reservoir"),
        )
        payload = {
            "agent": "crop",
            "target_type": "system",
            "target_id": "crop",
            "proposal_type": "crop_advisory",
            "proposed_values": {},
            "reason_codes": [CROP_AGENT_NOT_CONFIGURED],
            "evidence": {
                "knowledge_base_available": False,
                "note": (
                    "No verified crop knowledge base is configured. The crop agent "
                    "interface is present, but S-26 owns the full crop knowledge base "
                    "and planner. No agronomic threshold or recommendation is invented."
                ),
            },
            "forecast_refs": {},
            "evidence_quality": "unavailable",
            "provenance": provenance,
            "timestamp": now,
            "status": "unavailable",
            "validation_errors": [],
        }
        proposal, rejection_errors = self._proposal(
            payload,
            allowed_targets=targets,
            agent="crop",
            target_type="system",
            target_id="crop",
            proposal_type="crop_advisory",
            timestamp=now,
            provenance=provenance,
        )
        return self._result(
            "crop_agent",
            state,
            started,
            "error" if rejection_errors else "unavailable",
            {"proposals": [proposal.model_dump(mode="json")]},
            summary={"status": proposal.status, "reason_codes": proposal.reason_codes},
            errors=rejection_errors,
            error=rejection_errors[0]["message"] if rejection_errors else None,
        )

    def soil_agent(self, state: AgentGraphState) -> dict[str, Any]:
        started = time.monotonic()
        provenance = str(state.get("provenance") or "UNKNOWN")
        now = float(state.get("observed_at") or self._now())
        targets = allowed_target_ids(
            {
                str(farm.get("node_id"))
                for farm in (state.get("world") or {}).get("farms", [])
                if isinstance(farm, Mapping) and farm.get("node_id")
            },
            getattr(self.deps.state, "reservoir_node_id", "reservoir"),
        )
        soil_observations: list[dict[str, Any]] = []
        world = state.get("world")
        if isinstance(world, Mapping):
            for farm in world.get("farms") or []:
                if not isinstance(farm, Mapping):
                    continue
                for metric in farm.get("metrics") or []:
                    if not isinstance(metric, Mapping) or metric.get("metric") != "soil_raw":
                        continue
                    if metric.get("calibrated") is not True or metric.get("quality") != "valid":
                        continue
                    value = _finite_number(metric.get("calibrated_value"))
                    if value is None or not (0.0 <= value <= 100.0):
                        continue
                    soil_observations.append(
                        {
                            "node_id": str(farm.get("node_id")),
                            "metric": "soil_raw",
                            "value": value,
                            "unit": metric.get("calibrated_unit") or metric.get("unit"),
                            "quality": metric.get("quality"),
                            "calibrated": True,
                            "received_at": metric.get("received_at"),
                        }
                    )
        soil_observations.sort(key=lambda item: item["node_id"])
        payload = {
            "agent": "soil",
            "target_type": "system",
            "target_id": "soil",
            "proposal_type": "soil_advisory",
            "proposed_values": {},
            "reason_codes": [SOIL_AGENT_NOT_CONFIGURED],
            "evidence": {
                "verified_rules_available": False,
                "calibrated_soil_observations": soil_observations,
                "nutrient_measurements_available": False,
                "note": (
                    "Verified soil advisory rules are not configured. The soil agent "
                    "interface is present, but S-27 owns detailed soil advice. No "
                    "nutrient measurement or fertilizer recommendation is invented."
                ),
            },
            "forecast_refs": {},
            "evidence_quality": "unavailable",
            "provenance": provenance,
            "timestamp": now,
            "status": "unavailable",
            "validation_errors": [],
        }
        proposal, rejection_errors = self._proposal(
            payload,
            allowed_targets=targets,
            agent="soil",
            target_type="system",
            target_id="soil",
            proposal_type="soil_advisory",
            timestamp=now,
            provenance=provenance,
        )
        return self._result(
            "soil_agent",
            state,
            started,
            "error" if rejection_errors else "unavailable",
            {"proposals": [proposal.model_dump(mode="json")]},
            summary={
                "status": proposal.status,
                "reason_codes": proposal.reason_codes,
                "calibrated_soil_observations": len(soil_observations),
            },
            errors=rejection_errors,
            error=rejection_errors[0]["message"] if rejection_errors else None,
        )

    # ------------------------------------------------------------------
    # ARBITER (real S-11)
    # ------------------------------------------------------------------
    def arbiter(self, state: AgentGraphState) -> dict[str, Any]:
        started = time.monotonic()
        errors: list[dict[str, Any]] = []
        urgency_payload = state.get("urgency")
        if (
            not isinstance(urgency_payload, Mapping)
            or not isinstance(urgency_payload.get("nodes"), list)
            or not urgency_payload.get("nodes")
        ):
            return self._result(
                "arbiter",
                state,
                started,
                "error",
                {"plan": None},
                summary={"status": "URGENCY_INPUT_UNAVAILABLE"},
                errors=[
                    {
                        "node": "arbiter",
                        "code": "URGENCY_INPUT_UNAVAILABLE",
                        "message": "The real S-11 allocator has no S-10 urgency input.",
                    }
                ],
                error="URGENCY_INPUT_UNAVAILABLE",
            )
        if self.deps.allocation is None or not hasattr(self.deps.allocation, "build_plan"):
            return self._result(
                "arbiter",
                state,
                started,
                "error",
                {"plan": None},
                summary={"status": "ALLOCATION_SERVICE_UNAVAILABLE"},
                errors=[
                    {
                        "node": "arbiter",
                        "code": "ALLOCATION_SERVICE_UNAVAILABLE",
                        "message": "The S-11 AllocationService is not available.",
                    }
                ],
                error="ALLOCATION_SERVICE_UNAVAILABLE",
            )
        now = float(state.get("observed_at") or self._now())
        resource_state = ResourceState(
            volume_l=None,
            source=None,
            reason="RESOURCE_VOLUME_UNAVAILABLE",
        )
        resource = state.get("resource") or {}
        policy_override = None
        if resource.get("available") is True:
            volume = _finite_number(resource.get("volume_l"))
            capacity = _finite_number(resource.get("capacity_l"))
            if volume is not None and capacity is not None and capacity > 0.0:
                resource_state = ResourceState(
                    volume_l=volume,
                    source=str(resource.get("source") or "simulation_runtime_status"),
                )
                try:
                    pack_policy = load_allocation_policy(
                        getattr(self.deps.state, "pack", "irrigation")
                    )
                    if (
                        pack_policy.capacity_l
                        and capacity != float(pack_policy.capacity_l)
                        and pack_policy.capacity_l > 0.0
                    ):
                        ratio = float(pack_policy.reserve_floor_l or 0.0) / float(
                            pack_policy.capacity_l
                        )
                        policy_override = replace(
                            pack_policy,
                            capacity_l=float(capacity),
                            reserve_floor_l=round(ratio * float(capacity), 6),
                        )
                except Exception as exc:  # noqa: BLE001
                    errors.append(
                        {
                            "node": "arbiter",
                            "code": "SIMULATION_POLICY_MAPPING_FAILED",
                            "message": str(exc),
                        }
                    )
        try:
            plan = self.deps.allocation.build_plan(
                urgency_payload=urgency_payload,
                now=now,
                resource=resource_state,
                policy_override=policy_override,
            )
            if not isinstance(plan, Mapping):
                raise ValueError("Allocator returned a non-mapping plan.")
            plan = _json_safe(dict(plan))
        except Exception as exc:  # noqa: BLE001
            errors.append(
                {
                    "node": "arbiter",
                    "code": "ALLOCATION_FAILED",
                    "message": str(exc),
                }
            )
            return self._result(
                "arbiter",
                state,
                started,
                "error",
                {"plan": None},
                summary={"status": "ALLOCATION_FAILED"},
                errors=errors,
                error=str(exc),
            )
        consumers = plan.get("consumers") or []
        summary_data = plan.get("summary") if isinstance(plan.get("summary"), Mapping) else {}
        reasons = {
            str(entry.get("node_id")): {
                "allocated": bool(entry.get("allocated")),
                "reason": entry.get("reason"),
                "detail": entry.get("detail"),
                "limiting_constraint": entry.get("limiting_constraint"),
                "allocated_litres": entry.get("allocated_litres"),
                "requested_litres": entry.get("requested_litres"),
            }
            for entry in consumers
            if isinstance(entry, Mapping) and entry.get("node_id")
        }
        summary = {
            "status": plan.get("status"),
            "plan_id": plan.get("plan_id"),
            "allocated_count": summary_data.get("allocated_count", 0),
            "eligible_count": summary_data.get("eligible_count", 0),
            "total_allocated_l": summary_data.get("total_allocated_l"),
            "constraints": plan.get("constraints") or [],
            "allocator_version": plan.get("allocator_version"),
            "farms": reasons,
        }
        return self._result(
            "arbiter",
            state,
            started,
            "error" if errors else "ok",
            {"plan": plan},
            summary=summary,
            errors=errors,
            error=errors[0]["message"] if errors else None,
        )

    # ------------------------------------------------------------------
    # SAFETY (authoritative S-14 gateway)
    # ------------------------------------------------------------------
    def safety(self, state: AgentGraphState) -> dict[str, Any]:
        started = time.monotonic()
        errors: list[dict[str, Any]] = []
        plan = state.get("plan")
        if not isinstance(plan, Mapping) or plan.get("status") != STATUS_PREVIEW:
            safety_state = {
                "status": "NO_PROPOSED_ON_COMMANDS",
                "plan_id": plan.get("plan_id") if isinstance(plan, Mapping) else None,
                "reason": (
                    "ALLOCATION_PLAN_UNAVAILABLE"
                    if not isinstance(plan, Mapping)
                    else f"PLAN_STATUS_{plan.get('status')}"
                ),
                "evaluations": [],
                "counts": {
                    "proposed": 0,
                    "allowed": 0,
                    "clamped": 0,
                    "blocked": 0,
                    "dispatch_eligible": 0,
                },
                "gateway": "S-14 SafetyService.authorize",
            }
            return self._result(
                "safety",
                state,
                started,
                "ok",
                {"safety": safety_state},
                summary=safety_state["counts"],
            )

        plan_id = str(plan.get("plan_id"))
        evaluations: list[dict[str, Any]] = []
        for entry in plan.get("consumers") or []:
            if not isinstance(entry, Mapping):
                continue
            if entry.get("allocated") is not True or entry.get("eligible") is not True:
                continue
            allocated_litres = _finite_number(entry.get("allocated_litres")) or 0.0
            if allocated_litres <= 0.0:
                continue
            node_id = str(entry.get("node_id") or "")
            runtime = _finite_number(entry.get("proposed_runtime_s"))
            if runtime is None or runtime <= 0.0:
                errors.append(
                    {
                        "node": "safety",
                        "code": "MISSING_RUNTIME_S",
                        "message": f"{node_id}: no positive runtime was proposed.",
                    }
                )
                continue
            duration_s = int(math.floor(runtime + 0.5))
            cmd_id = command_id_for(plan_id, node_id, CONTRACT_ACTUATOR, "on")
            request = safety_engine.SafetyCommandRequest(
                command_id=cmd_id,
                node_id=node_id,
                actuator=CONTRACT_ACTUATOR,
                command="on",
                requested_duration_s=float(duration_s),
                origin="automatic",
                origin_trusted=False,
            )
            evaluation: dict[str, Any] = {
                "cmd_id": cmd_id,
                "node_id": node_id,
                "requested_duration_s": float(duration_s),
                "safety_outcome": safety_engine.OUTCOME_BLOCK,
                "approved_duration_s": None,
                "failed_rule_ids": [],
                "reason_codes": [],
                "warnings": [],
                "rule_results": [],
                "evaluation_id": None,
            }
            if self.deps.safety is None:
                evaluation["reason_codes"] = ["SAFETY_GATEWAY_UNAVAILABLE"]
                evaluation["failed_rule_ids"] = list(safety_engine.RULE_IDS)
                errors.append(
                    {
                        "node": "safety",
                        "code": "SAFETY_GATEWAY_UNAVAILABLE",
                        "message": f"{node_id}: no S-14 gateway; ON fails closed.",
                    }
                )
            else:
                try:
                    result = self.deps.safety.authorize(request)
                    evaluation.update(
                        {
                            "safety_outcome": result.outcome,
                            "approved_duration_s": result.approved_duration_s,
                            "failed_rule_ids": list(result.failed_rule_ids),
                            "reason_codes": list(result.reason_codes),
                            "warnings": list(result.warnings),
                            "rule_results": [
                                rule.model_dump(mode="json") for rule in result.rule_results
                            ],
                            "evaluation_id": result.evaluation_id,
                            "pack_id": result.pack_id,
                            "pack_version": result.pack_version,
                            "configuration_version": result.configuration_version,
                            "provenance": result.provenance,
                        }
                    )
                except Exception as exc:  # noqa: BLE001
                    evaluation["reason_codes"] = ["SAFETY_EVALUATION_ERROR"]
                    evaluation["failed_rule_ids"] = list(safety_engine.RULE_IDS)
                    errors.append(
                        {
                            "node": "safety",
                            "code": "SAFETY_EVALUATION_ERROR",
                            "message": f"{node_id}: {exc}",
                        }
                    )

            control_allowed = False
            control_code: str | None = "CONTROL_GATE_UNAVAILABLE"
            control_detail: str | None = "No S-15 control service is available."
            if self.deps.control is not None:
                try:
                    allowed, code, detail = self.deps.control.authorize_command(
                        source="automatic", command="on", node_id=node_id
                    )
                    control_allowed = bool(allowed)
                    control_code = code
                    control_detail = detail
                except Exception as exc:  # noqa: BLE001
                    control_allowed = False
                    control_code = "CONTROL_GATE_ERROR"
                    control_detail = str(exc)
                    errors.append(
                        {
                            "node": "safety",
                            "code": "CONTROL_GATE_ERROR",
                            "message": f"{node_id}: {exc}",
                        }
                    )
            evaluation["control_allowed"] = control_allowed
            evaluation["control_code"] = control_code
            evaluation["control_detail"] = control_detail
            evaluation["dispatch_eligible"] = (
                evaluation["safety_outcome"]
                in (safety_engine.OUTCOME_ALLOW, safety_engine.OUTCOME_CLAMP)
                and control_allowed
            )
            evaluations.append(evaluation)

        counts = {
            "proposed": len(evaluations),
            "allowed": sum(
                1 for item in evaluations if item["safety_outcome"] == safety_engine.OUTCOME_ALLOW
            ),
            "clamped": sum(
                1 for item in evaluations if item["safety_outcome"] == safety_engine.OUTCOME_CLAMP
            ),
            "blocked": sum(
                1 for item in evaluations if item["safety_outcome"] == safety_engine.OUTCOME_BLOCK
            ),
            "dispatch_eligible": sum(1 for item in evaluations if item["dispatch_eligible"]),
        }
        safety_state = {
            "status": "EVALUATED" if evaluations else "NO_PROPOSED_ON_COMMANDS",
            "plan_id": plan_id,
            "reason": None if evaluations else "NO_ALLOCATED_ON_REQUESTS",
            "evaluations": evaluations,
            "counts": counts,
            "gateway": "S-14 SafetyService.authorize",
            "off_semantics": (
                "OFF stop requests keep existing S-14 semantics and are not "
                "created by the graph."
            ),
        }
        return self._result(
            "safety",
            state,
            started,
            "error" if errors else "ok",
            {"safety": safety_state},
            summary=counts,
            errors=errors,
            error=errors[0]["message"] if errors else None,
        )

    # ------------------------------------------------------------------
    # ACT (existing S-12 manager, simulation transport only)
    # ------------------------------------------------------------------
    def act(self, state: AgentGraphState) -> dict[str, Any]:
        started = time.monotonic()
        errors: list[dict[str, Any]] = []
        plan = state.get("plan")
        policy_state = state.get("policy") or {}
        mode = str(policy_state.get("mode") or state.get("mode") or "OBSERVE").upper()
        safety_state = state.get("safety") or {}
        evaluations = safety_state.get("evaluations") or []
        if not isinstance(plan, Mapping) or plan.get("status") != STATUS_PREVIEW:
            commands: list[dict[str, Any]] = []
            summary = {
                "mode": mode,
                "status": "NO_ACTION",
                "reason": "NO_ALLOCATED_PLAN",
                "created": 0,
                "dispatched": 0,
                "confirmed_complete": 0,
                "blocked": 0,
                "not_dispatched": 0,
            }
            return self._result(
                "act",
                state,
                started,
                "ok",
                {"commands": commands},
                summary=summary,
            )

        plan_id = str(plan.get("plan_id"))
        evaluation_by_cmd = {
            str(item.get("cmd_id")): item
            for item in evaluations
            if isinstance(item, Mapping) and item.get("cmd_id")
        }
        allocated_entries = [
            entry
            for entry in plan.get("consumers") or []
            if isinstance(entry, Mapping)
            and entry.get("allocated") is True
            and entry.get("eligible") is True
            and (_finite_number(entry.get("allocated_litres")) or 0.0) > 0.0
        ]
        outcomes: dict[str, dict[str, Any]] = {}
        dispatchable: list[dict[str, Any]] = []

        for entry in allocated_entries:
            node_id = str(entry.get("node_id") or "")
            cmd_id = command_id_for(plan_id, node_id, CONTRACT_ACTUATOR, "on")
            runtime = _finite_number(entry.get("proposed_runtime_s")) or 0.0
            evaluation = evaluation_by_cmd.get(cmd_id, {})
            outcome = str(evaluation.get("safety_outcome") or "")
            dispatch_eligible = bool(evaluation.get("dispatch_eligible"))
            reason: str | None = None
            lifecycle = "NOT_DISPATCHED"
            blocked_class: str | None = None
            if outcome == safety_engine.OUTCOME_BLOCK:
                lifecycle = "BLOCKED_BY_SAFETY"
                blocked_class = "SAFETY_BLOCK"
                reason = "SAFETY_BLOCK: " + (
                    ", ".join(evaluation.get("reason_codes") or []) or "unspecified"
                )
            elif not dispatch_eligible:
                lifecycle = "CONTROL_BLOCKED"
                blocked_class = "CONTROL_BLOCK"
                reason = f"CONTROL_BLOCK: {evaluation.get('control_code') or 'CONTROL_BLOCK'}"
            elif mode != "AUTO":
                lifecycle = "NOT_DISPATCHED"
                reason = (
                    "OBSERVE_MODE_BLOCKS_ON"
                    if mode == "OBSERVE"
                    else "MANUAL_MODE_REQUIRES_OPERATOR"
                    if mode == "MANUAL"
                    else f"MODE_{mode}_BLOCKS_AUTOMATIC_DISPATCH"
                )
            else:
                dispatchable.append(dict(entry))

            outcomes[cmd_id] = {
                "cmd_id": cmd_id,
                "node_id": node_id,
                "actuator": CONTRACT_ACTUATOR,
                "command": "on",
                "duration_s": int(math.floor(runtime + 0.5)) if runtime > 0 else None,
                "lifecycle_status": lifecycle,
                "dispatched": False,
                "confirmed_complete": False,
                "acknowledged": False,
                "last_ack_state": None,
                "retry_count": 0,
                "dispatch_attempts": 0,
                "simulation_only": True,
                "execution_status": "SIMULATED",
                "safety_outcome": outcome or None,
                "safety_evaluation_id": evaluation.get("evaluation_id"),
                "failure_reason": reason,
                "blocked_class": blocked_class,
                "control_code": evaluation.get("control_code"),
                "source": "s12_allocator",
            }

        convert_result: dict[str, Any] = {}
        if dispatchable:
            if self.deps.actuation is None:
                errors.append(
                    {
                        "node": "act",
                        "code": "ACTUATION_SERVICE_UNAVAILABLE",
                        "message": "The S-12 ActuationService is not available.",
                    }
                )
                for entry in dispatchable:
                    node_id = str(entry.get("node_id") or "")
                    cmd_id = command_id_for(plan_id, node_id, CONTRACT_ACTUATOR, "on")
                    outcomes[cmd_id]["lifecycle_status"] = "ERROR"
                    outcomes[cmd_id]["failure_reason"] = "ACTUATION_SERVICE_UNAVAILABLE"
            else:
                dispatch_plan = dict(plan)
                dispatch_plan["consumers"] = dispatchable
                try:
                    convert_result = self.deps.actuation.convert_plan(dispatch_plan, dispatch=True)
                    if not isinstance(convert_result, Mapping):
                        convert_result = {}
                except Exception as exc:  # noqa: BLE001
                    errors.append(
                        {
                            "node": "act",
                            "code": "ACTUATION_FAILED",
                            "message": str(exc),
                        }
                    )
                    for entry in dispatchable:
                        node_id = str(entry.get("node_id") or "")
                        cmd_id = command_id_for(plan_id, node_id, CONTRACT_ACTUATOR, "on")
                        outcomes[cmd_id]["lifecycle_status"] = "ERROR"
                        outcomes[cmd_id]["failure_reason"] = f"ACTUATION_FAILED: {exc}"[:240]

                # Read persisted command lifecycle records. This is the source of
                # truth, including idempotent replays and block/clamp outcomes.
                for entry in allocated_entries:
                    node_id = str(entry.get("node_id") or "")
                    cmd_id = command_id_for(plan_id, node_id, CONTRACT_ACTUATOR, "on")
                    row = None
                    try:
                        row = (
                            self.deps.actuation.get(cmd_id)
                            if hasattr(self.deps.actuation, "get")
                            else None
                        )
                    except Exception:  # noqa: BLE001 - record lookup never fakes success
                        row = None
                    if row is None:
                        continue
                    try:
                        payload = (
                            self.deps.actuation.record_payload(row)
                            if hasattr(self.deps.actuation, "record_payload")
                            else {}
                        )
                    except Exception:  # noqa: BLE001
                        payload = {}
                    lifecycle = str(
                        payload.get("lifecycle_status")
                        or getattr(row, "lifecycle_status", "CREATED")
                    )
                    last_ack = payload.get("last_ack_state") or getattr(row, "last_ack_state", None)
                    attempts = int(
                        payload.get("dispatch_attempts")
                        or getattr(row, "dispatch_attempts", 0)
                        or 0
                    )
                    retries = int(payload.get("retry_count") or getattr(row, "retry_count", 0) or 0)
                    failure = payload.get("failure_reason") or getattr(row, "failure_reason", None)
                    base = outcomes.get(cmd_id, {"cmd_id": cmd_id, "node_id": node_id})
                    base.update(
                        {
                            "cmd_id": cmd_id,
                            "node_id": node_id,
                            "actuator": payload.get("actuator")
                            or getattr(row, "actuator", CONTRACT_ACTUATOR),
                            "command": payload.get("command") or getattr(row, "command", "on"),
                            "duration_s": payload.get("duration_s")
                            if payload.get("duration_s") is not None
                            else getattr(row, "duration_s", None),
                            "lifecycle_status": lifecycle,
                            "dispatched": bool(
                                attempts > 0
                                or lifecycle
                                in (
                                    SIMULATED_DISPATCHED,
                                    "RECEIVED",
                                    "STARTED",
                                    DONE,
                                )
                            ),
                            "confirmed_complete": lifecycle == DONE,
                            "acknowledged": last_ack in ("received", "started", "done"),
                            "last_ack_state": last_ack,
                            "retry_count": retries,
                            "dispatch_attempts": attempts,
                            "simulation_only": True,
                            "execution_status": "SIMULATED",
                            "safety_outcome": payload.get("safety_outcome")
                            or getattr(row, "safety_outcome", None),
                            "safety_evaluation_id": payload.get("safety_evaluation_id")
                            or getattr(row, "safety_evaluation_id", None),
                            "failure_reason": failure,
                            "source": "s12_allocator",
                        }
                    )
                    outcomes[cmd_id] = base

        commands = [outcomes[key] for key in sorted(outcomes)]
        created_ids = list(convert_result.get("created") or [])
        dispatched_ids = {
            str(item.get("cmd_id"))
            for item in (convert_result.get("dispatched") or [])
            if isinstance(item, Mapping) and item.get("cmd_id")
        }
        blocked_ids = {
            str(item.get("cmd_id"))
            for item in (convert_result.get("blocked") or [])
            if isinstance(item, Mapping) and item.get("cmd_id")
        }
        dispatched_count = sum(1 for item in commands if item.get("dispatched"))
        confirmed_count = sum(1 for item in commands if item.get("confirmed_complete"))
        blocked_count = sum(
            1
            for item in commands
            if item.get("lifecycle_status") in ("BLOCKED_BY_SAFETY", "CONTROL_BLOCKED", "CANCELLED")
        )
        not_dispatched_count = sum(
            1 for item in commands if item.get("lifecycle_status") == "NOT_DISPATCHED"
        )
        status_label = (
            "NO_APPROVED_COMMANDS"
            if not dispatchable
            else "DISPATCHED_SIMULATED"
            if dispatched_count
            else "NOT_DISPATCHED"
        )
        summary = {
            "mode": mode,
            "status": status_label,
            "created": len(created_ids),
            "dispatched": dispatched_count,
            "confirmed_complete": confirmed_count,
            "blocked": blocked_count,
            "not_dispatched": not_dispatched_count,
            "transport": "S-12 simulation transport only",
            "s12_dispatched_ids": sorted(dispatched_ids),
            "s12_blocked_ids": sorted(blocked_ids),
            "note": (
                "Dispatch acknowledgement is not physical completion; "
                "DONE requires a done ack."
            ),
        }
        return self._result(
            "act",
            state,
            started,
            "error" if errors else "ok",
            {"commands": commands},
            summary=summary,
            errors=errors,
            error=errors[0]["message"] if errors else None,
        )

    # ------------------------------------------------------------------
    # EXPLAIN (deterministic template, no LLM)
    # ------------------------------------------------------------------
    def explain(self, state: AgentGraphState) -> dict[str, Any]:
        started = time.monotonic()
        plan = state.get("plan")
        policy_state = state.get("policy") or {}
        mode = str(policy_state.get("mode") or state.get("mode") or "UNKNOWN")
        safety_state = state.get("safety") or {}
        commands = state.get("commands") or []
        forecast_state = state.get("forecast") or {}
        cycle_id = state.get("cycle_id")
        cycle_status = state.get("status") or "running"

        farm_texts: list[dict[str, Any]] = []
        proposals_by_farm: dict[str, list[dict[str, Any]]] = {}
        for proposal in state.get("proposals") or []:
            if proposal.get("agent") == "irrigation" and proposal.get("target_type") == "farm":
                proposals_by_farm.setdefault(str(proposal.get("target_id")), []).append(proposal)
        if isinstance(plan, Mapping):
            for entry in plan.get("consumers") or []:
                if not isinstance(entry, Mapping):
                    continue
                node_id = str(entry.get("node_id") or "")
                allocated = bool(entry.get("allocated"))
                allocated_l = entry.get("allocated_litres")
                request_l = entry.get("requested_litres")
                reason = entry.get("reason")
                detail = entry.get("detail")
                if allocated:
                    text = (
                        f"{node_id}: allocated {allocated_l} L"
                        + (f" of {request_l} L requested" if request_l is not None else "")
                        + f"; reason {reason}."
                    )
                else:
                    text = f"{node_id}: not allocated; reason {reason}"
                    if detail:
                        text += f" ({detail})"
                    text += "."
                farm_texts.append(
                    {
                        "node_id": node_id,
                        "allocated": allocated,
                        "allocated_litres": allocated_l,
                        "requested_litres": request_l,
                        "reason": reason,
                        "detail": detail,
                        "limiting_constraint": entry.get("limiting_constraint"),
                        "urgency_score": entry.get("urgency_score"),
                        "urgency_status": entry.get("urgency_status"),
                        "text": text,
                    }
                )
            if plan.get("status") == STATUS_PREVIEW:
                summary_data = plan.get("summary") or {}
                system = (
                    f"Decision cycle {cycle_id} produced an S-11 allocation preview in {mode} "
                    f"mode: {summary_data.get('allocated_count', 0)} of "
                    f"{len(plan.get('consumers') or [])} farms allocated "
                    f"{summary_data.get('total_allocated_l', 0)} L."
                )
            else:
                constraints = ", ".join(plan.get("constraints") or []) or "none"
                system = (
                    f"Decision cycle {cycle_id} did not produce a dispatchable allocation in "
                    f"{mode} mode. Allocator status is {plan.get('status')}; "
                    f"constraints: {constraints}."
                )
        else:
            system = (
                f"Decision cycle {cycle_id} has no allocation plan because an upstream "
                f"stage was unavailable or failed."
            )

        safety_texts: list[dict[str, Any]] = []
        for item in safety_state.get("evaluations") or []:
            if not isinstance(item, Mapping):
                continue
            outcome = item.get("safety_outcome")
            if (
                outcome == safety_engine.OUTCOME_BLOCK
                or item.get("warnings")
                or outcome == safety_engine.OUTCOME_CLAMP
                or not item.get("control_allowed")
            ):
                reasons = ", ".join(item.get("reason_codes") or []) or "unspecified"
                safety_texts.append(
                    {
                        "cmd_id": item.get("cmd_id"),
                        "node_id": item.get("node_id"),
                        "safety_outcome": outcome,
                        "failed_rule_ids": item.get("failed_rule_ids") or [],
                        "reason_codes": item.get("reason_codes") or [],
                        "control_allowed": item.get("control_allowed"),
                        "control_code": item.get("control_code"),
                        "text": (
                            f"{item.get('node_id')}: safety {outcome} "
                            f"({reasons}); control_allowed={item.get('control_allowed')}."
                        ),
                    }
                )

        dispatched = sum(1 for item in commands if item.get("dispatched"))
        confirmed = sum(1 for item in commands if item.get("confirmed_complete"))
        blocked = sum(
            1
            for item in commands
            if item.get("lifecycle_status") in ("BLOCKED_BY_SAFETY", "CONTROL_BLOCKED", "CANCELLED")
        )
        system += (
            f" Command outcomes: {dispatched} simulated dispatch(es), "
            f"{confirmed} confirmed done, {blocked} blocked, {len(commands)} total records; "
            "no physical actuation is reported."
        )

        weather = (
            forecast_state.get("weather")
            if isinstance(forecast_state.get("weather"), Mapping)
            else {}
        )
        reservoir_forecast = (
            forecast_state.get("reservoir_forecast")
            if isinstance(forecast_state.get("reservoir_forecast"), Mapping)
            else {}
        )
        farm_forecasts = forecast_state.get("farm_forecasts") or {}
        weather_intelligence = (
            forecast_state.get("weather_intelligence")
            if isinstance(forecast_state.get("weather_intelligence"), Mapping)
            else (
                state.get("weather_intelligence")
                if isinstance(state.get("weather_intelligence"), Mapping)
                else {}
            )
        )
        weather_insights = [
            item
            for item in (
                forecast_state.get("weather_insights") or state.get("weather_insights") or []
            )
            if isinstance(item, Mapping)
        ]
        weather_adjustment = (
            state.get("weather_adjustment")
            if isinstance(state.get("weather_adjustment"), Mapping)
            else {}
        )
        context = {
            "mode": mode,
            "provenance": state.get("provenance"),
            "drought_active": bool((policy_state.get("drought") or {}).get("active")),
            "weather": {
                "available": bool(weather.get("available")),
                "rain_probability_pct": weather.get("value") if weather.get("available") else None,
                "status": weather.get("status") or weather.get("freshness"),
                "reason": weather.get("reason"),
                "source": weather.get("source"),
                "provider": weather.get("provider"),
                "simulated": bool(weather.get("simulated")),
                "provenance": weather.get("provenance"),
                "forecast_created_at": weather.get("forecast_created_at"),
            },
            "weather_intelligence": {
                "available": bool(weather_intelligence.get("available")),
                "status": weather_intelligence.get("status"),
                "reason": weather_intelligence.get("reason"),
                "provenance": weather_intelligence.get("provenance"),
                "simulated": bool(weather_intelligence.get("simulated")),
                "source": weather_intelligence.get("source"),
                "provider": weather_intelligence.get("provider"),
                "provider_issue": weather_intelligence.get("provider_issue"),
                "rainfall_outlook": (weather_intelligence.get("rainfall") or {}).get("outlook")
                if isinstance(weather_intelligence.get("rainfall"), Mapping)
                else None,
                "active_insights": [
                    {
                        "id": item.get("id"),
                        "type": item.get("type"),
                        "severity": item.get("severity"),
                        "summary": item.get("summary"),
                        "valid_until": item.get("valid_until"),
                    }
                    for item in weather_insights
                    if isinstance(item, Mapping)
                ],
                "note": (
                    "Weather intelligence informs the climate proposal only. It does not modify "
                    "S-10 weights, S-11 allocation, S-14 safety, drought mode or reservoir volume."
                ),
            },
            "weather_adjustment": weather_adjustment,
            "reservoir_forecast": {
                "available": bool(reservoir_forecast.get("available")),
                "status": reservoir_forecast.get("status"),
                "reason": reservoir_forecast.get("reason"),
                "decision_reason": reservoir_forecast.get("decision_reason"),
            },
            "farm_forecasts": {
                str(farm_id): {
                    "status": item.get("status") if isinstance(item, Mapping) else None,
                    "ttc_hours": item.get("ttc_hours") if isinstance(item, Mapping) else None,
                    "ttc_status": item.get("ttc_status") if isinstance(item, Mapping) else None,
                    "ttc_model": item.get("ttc_model") if isinstance(item, Mapping) else None,
                    "status_reason": item.get("status_reason")
                    if isinstance(item, Mapping)
                    else None,
                }
                for farm_id, item in farm_forecasts.items()
            },
        }
        explanation = ExplanationPayload(
            system=system,
            farms=farm_texts,
            safety=safety_texts,
            context=context,
        ).model_dump(mode="json")

        advice_items: list[dict[str, Any]] = []
        for proposal in state.get("proposals") or []:
            if not isinstance(proposal, Mapping):
                continue
            if proposal.get("status") == "valid" and proposal.get("agent") == "irrigation":
                values = proposal.get("proposed_values") or {}
                advice_items.append(
                    {
                        "type": "irrigation_proposal",
                        "agent": "irrigation",
                        "target_id": proposal.get("target_id"),
                        "request_l": values.get("request_l"),
                        "urgency": values.get("urgency"),
                        "reason_codes": proposal.get("reason_codes") or [],
                        "status": "proposal_only",
                        "executed": False,
                        "text": (
                            f"Advisory proposal only for {proposal.get('target_id')}: "
                            f"request {values.get('request_l')} L; not an executed command."
                        ),
                    }
                )
            elif (
                proposal.get("status") == "valid"
                and proposal.get("agent") == "climate"
                and proposal.get("proposal_type") not in (None, "climate_observation")
            ):
                advice_items.append(
                    {
                        "type": "climate_weather_proposal",
                        "agent": "climate",
                        "target_type": proposal.get("target_type"),
                        "target_id": proposal.get("target_id"),
                        "proposal_type": proposal.get("proposal_type"),
                        "severity": (proposal.get("evidence") or {})
                        .get("insights", [{}])[0]
                        .get("severity")
                        if isinstance(proposal.get("evidence"), Mapping)
                        and (proposal.get("evidence") or {}).get("insights")
                        else None,
                        "recommendation": proposal.get("recommendation"),
                        "reason_codes": proposal.get("reason_codes") or [],
                        "evidence_quality": proposal.get("evidence_quality"),
                        "status": "proposal_only",
                        "executed": False,
                        "text": (
                            f"Climate weather context for "
                            f"{proposal.get('target_type')}:{proposal.get('target_id')}: "
                            f"{proposal.get('recommendation')} Proposal only; no "
                            "allocation or command change."
                        ),
                    }
                )
            elif proposal.get("status") in ("unavailable", "rejected", "error"):
                advice_items.append(
                    {
                        "type": "agent_unavailable",
                        "agent": proposal.get("agent"),
                        "target_id": proposal.get("target_id"),
                        "status": proposal.get("status"),
                        "reason_codes": proposal.get("reason_codes") or [],
                        "executed": False,
                        "text": (
                            f"{proposal.get('agent')} agent has no valid proposal for "
                            f"{proposal.get('target_id')}."
                        ),
                    }
                )
        advice = AdvicePayload(items=advice_items).model_dump(mode="json")
        summary = {
            "source": "deterministic_template",
            "llm_enabled": False,
            "farm_explanations": len(farm_texts),
            "safety_notes": len(safety_texts),
            "advice_items": len(advice_items),
            "cycle_status": cycle_status,
        }
        return self._result(
            "explain",
            state,
            started,
            "ok",
            {"explanation": explanation, "advice": advice},
            summary=summary,
        )

    # ------------------------------------------------------------------
    # LOG (audit persistence)
    # ------------------------------------------------------------------
    def log(self, state: AgentGraphState) -> dict[str, Any]:
        started = time.monotonic()
        now = self._now()
        started_monotonic = state.get("started_monotonic")
        started_epoch = state.get("started_at") or now
        duration_ms = (
            max(0.0, (time.monotonic() - float(started_monotonic)) * 1000.0)
            if started_monotonic is not None
            else max(0.0, (now - float(started_epoch)) * 1000.0)
        )
        existing_errors = list(state.get("errors") or [])
        plan = state.get("plan")
        explanation = state.get("explanation")
        if existing_errors:
            status = "partial" if plan is not None and explanation is not None else "failed"
        else:
            status = "completed"
        extra_errors: list[dict[str, Any]] = []
        log_result = NodeResult(
            node="log",
            status="ok",
            started_at=time.time(),
            duration_ms=round(max(0.0, (time.monotonic() - started) * 1000.0), 3),
            summary={
                "persisted": False,
                "status": status,
                "duration_ms": round(duration_ms, 3),
            },
            error=None,
        ).model_dump(mode="json")
        final_payload: dict[str, Any] = {
            **{key: value for key, value in state.items()},
            "active_node": "log",
            "status": status,
            "finished_at": now,
            "executed_at": state.get("executed_at") or now,
            "duration_ms": round(duration_ms, 3),
            "node_results": [*list(state.get("node_results") or []), log_result],
            "errors": [*existing_errors],
        }
        try:
            validated = GraphStateModel.model_validate(final_payload)
            final_payload = validated.model_dump(mode="json")
        except Exception as exc:  # noqa: BLE001
            message = f"FINAL_STATE_INVALID: {exc}"[:480]
            extra_errors.append({"node": "log", "code": "FINAL_STATE_INVALID", "message": message})
            status = "failed"
            final_payload["status"] = status
            final_payload["errors"] = [*existing_errors, *extra_errors]
            final_payload["node_results"][-1]["summary"]["status"] = status
            final_payload["node_results"][-1]["status"] = "error"
            final_payload["node_results"][-1]["error"] = message

        persisted_id: str | None = None
        if self.deps.persist_decision is not None:
            try:
                persisted_id = self.deps.persist_decision(final_payload)
                final_payload["node_results"][-1]["summary"]["persisted"] = bool(persisted_id)
                final_payload["node_results"][-1]["summary"]["cycle_id"] = persisted_id
            except Exception as exc:  # noqa: BLE001
                message = f"DECISION_PERSIST_FAILED: {exc}"[:480]
                extra_errors.append(
                    {
                        "node": "log",
                        "code": "DECISION_PERSIST_FAILED",
                        "message": message,
                    }
                )
                status = "failed"
                final_payload["status"] = status
                final_payload["errors"] = [*existing_errors, *extra_errors]
                final_payload["node_results"][-1]["status"] = "error"
                final_payload["node_results"][-1]["error"] = message
                final_payload["node_results"][-1]["summary"]["persisted"] = False
                if existing_errors or extra_errors:
                    # Try to retain the failure record with the same immutable ID.
                    try:
                        self.deps.persist_decision(final_payload)
                    except Exception:  # noqa: BLE001
                        pass
        log_result = final_payload["node_results"][-1]
        self._publish_progress(state, "log", str(log_result.get("status")), log_result)
        update: dict[str, Any] = {
            "active_node": "log",
            "status": status,
            "finished_at": now,
            "duration_ms": round(duration_ms, 3),
            "node_results": [log_result],
        }
        if extra_errors:
            update["errors"] = extra_errors
        return update


def build_agent_graph(deps: GraphDependencies):
    """Build and compile the S-22 LangGraph state graph."""
    nodes = AgentGraphNodes(deps)
    builder = StateGraph(AgentGraphState)
    builder.add_node("observe", nodes.observe)
    builder.add_node("forecast", nodes.forecast)
    builder.add_node("irrigation_agent", nodes.irrigation_agent)
    builder.add_node("climate_agent", nodes.climate_agent)
    builder.add_node("crop_agent", nodes.crop_agent)
    builder.add_node("soil_agent", nodes.soil_agent)
    builder.add_node("arbiter", nodes.arbiter)
    builder.add_node("safety", nodes.safety)
    builder.add_node("act", nodes.act)
    builder.add_node("explain", nodes.explain)
    builder.add_node("log", nodes.log)
    builder.add_edge(START, "observe")
    builder.add_edge("observe", "forecast")
    builder.add_edge("forecast", "irrigation_agent")
    builder.add_edge("irrigation_agent", "climate_agent")
    builder.add_edge("climate_agent", "crop_agent")
    builder.add_edge("crop_agent", "soil_agent")
    builder.add_edge("soil_agent", "arbiter")
    builder.add_edge("arbiter", "safety")
    builder.add_edge("safety", "act")
    builder.add_edge("act", "explain")
    builder.add_edge("explain", "log")
    builder.add_edge("log", END)
    return builder.compile()
