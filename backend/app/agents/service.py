"""S-22 graph service, decision audit persistence and background monitoring."""

from __future__ import annotations

import copy
import logging
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select

from backend.app.agents.graph import (
    AGENT_GRAPH_VERSION,
    GraphDependencies,
    build_agent_graph,
)
from backend.app.agents.schemas import GRAPH_NODE_ORDER, AgentProposal, GraphStateModel
from backend.app.models import DecisionCycleRecord, utcnow
from backend.app.state import WorldState

LOG = logging.getLogger("samanvay.agents")

AGENT_CYCLE_INTERVAL_S = 30.0


def _epoch(value: datetime) -> float:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return float(value.timestamp())


def _naive(epoch_seconds: float) -> datetime:
    return datetime.fromtimestamp(epoch_seconds, UTC).replace(tzinfo=None)


def _public_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if key not in ("started_monotonic",)}


def _decision_summary(payload: Mapping[str, Any]) -> dict[str, Any]:
    plan = payload.get("plan") if isinstance(payload.get("plan"), Mapping) else None
    safety = payload.get("safety") if isinstance(payload.get("safety"), Mapping) else {}
    explanation = (
        payload.get("explanation") if isinstance(payload.get("explanation"), Mapping) else {}
    )
    proposals = payload.get("proposals") or []
    commands = payload.get("commands") or []
    return {
        "cycle_id": payload.get("cycle_id"),
        "status": payload.get("status"),
        "mode": payload.get("mode"),
        "trigger": payload.get("trigger"),
        "provenance": payload.get("provenance"),
        "duration_ms": payload.get("duration_ms"),
        "observed_at": payload.get("observed_at"),
        "started_at": payload.get("started_at"),
        "finished_at": payload.get("finished_at"),
        "snapshot_ref": payload.get("snapshot_ref"),
        "plan_status": plan.get("status") if plan else None,
        "plan_id": plan.get("plan_id") if plan else None,
        "allocated_count": ((plan.get("summary") or {}).get("allocated_count", 0) if plan else 0),
        "proposal_count": len(proposals),
        "unavailable_proposals": sum(
            1 for item in proposals if isinstance(item, Mapping) and item.get("status") != "valid"
        ),
        "safety_status": safety.get("status") if safety else None,
        "safety_counts": safety.get("counts") if safety else {},
        "command_count": len(commands),
        "system_explanation": explanation.get("system"),
        "error_count": len(payload.get("errors") or []),
    }


class AgentGraphService:
    """Runs one isolated LangGraph decision cycle at a time and stores history."""

    def __init__(
        self,
        database: Any,
        state: WorldState,
        *,
        forecast: Any | None = None,
        reservoir_forecast: Any | None = None,
        weather: Any | None = None,
        urgency: Any | None = None,
        allocation: Any | None = None,
        safety: Any | None = None,
        actuation: Any | None = None,
        control: Any | None = None,
        simulation_status: Callable[[], dict[str, Any] | None] | None = None,
        events: Any | None = None,
        clock: Callable[[], datetime] = utcnow,
        hardware: str = "unknown",
        graph_factory: Callable[[GraphDependencies], Any] | None = None,
    ) -> None:
        self.database = database
        self.state = state
        self.forecast = forecast
        self.reservoir_forecast = reservoir_forecast
        self.weather = weather
        self.urgency = urgency
        self.allocation = allocation
        self.safety = safety
        self.actuation = actuation
        self.control = control
        self.simulation_status = simulation_status
        self.events = events
        self.clock = clock
        self.hardware = hardware
        self._cycle_lock = threading.Lock()
        self._progress_lock = threading.RLock()
        self._active_cycle_id: str | None = None
        self._active_node: str | None = None
        self._execution_status = "idle"
        self._latest: dict[str, Any] | None = None
        self._deps = GraphDependencies(
            database=database,
            state=state,
            forecast=forecast,
            reservoir_forecast=reservoir_forecast,
            weather=weather,
            urgency=urgency,
            allocation=allocation,
            safety=safety,
            actuation=actuation,
            control=control,
            simulation_status=simulation_status,
            events=events,
            clock=clock,
            hardware=hardware,
            persist_decision=self._save_decision,
            on_progress=self._on_progress,
        )
        self.graph = (
            graph_factory(self._deps)
            if graph_factory is not None
            else build_agent_graph(self._deps)
        )
        self._load_latest()

    # ------------------------------------------------------------------
    # Lifecycle and reads
    # ------------------------------------------------------------------
    def _load_latest(self) -> None:
        if self.database is None:
            return
        try:
            with self.database.session() as session:
                row = session.scalars(
                    select(DecisionCycleRecord)
                    .order_by(DecisionCycleRecord.ts.desc(), DecisionCycleRecord.cycle_id.desc())
                    .limit(1)
                ).first()
            if row is not None and isinstance(row.payload, Mapping):
                self._latest = _public_payload(row.payload)
        except Exception:  # noqa: BLE001 - startup history read must not break wiring
            LOG.exception("Agent decision history could not be loaded")
            self._latest = None

    def _on_progress(self, node: str, result: Mapping[str, Any]) -> None:
        with self._progress_lock:
            self._active_node = node
            self._execution_status = "running"

    def status(self) -> dict[str, Any]:
        counts = {"completed": 0, "partial": 0, "failed": 0, "running": 0}
        total = 0
        latest_record = None
        if self.database is not None:
            try:
                with self.database.session() as session:
                    rows = session.execute(
                        select(DecisionCycleRecord.status, func.count()).group_by(
                            DecisionCycleRecord.status
                        )
                    ).all()
                    total = int(
                        session.scalar(select(func.count()).select_from(DecisionCycleRecord)) or 0
                    )
                    latest_row = session.scalars(
                        select(DecisionCycleRecord)
                        .order_by(
                            DecisionCycleRecord.ts.desc(),
                            DecisionCycleRecord.cycle_id.desc(),
                        )
                        .limit(1)
                    ).first()
                for status_value, count in rows:
                    counts[str(status_value)] = int(count)
                if latest_row is not None:
                    latest_record = self._record_summary(latest_row)
            except Exception:  # noqa: BLE001
                LOG.exception("Agent status query failed")
        with self._progress_lock:
            execution = {
                "status": self._execution_status,
                "active_cycle_id": self._active_cycle_id,
                "active_node": self._active_node,
            }
        latest_payload = self._latest
        latest_summary = (
            _decision_summary(latest_payload) if isinstance(latest_payload, Mapping) else None
        )
        return {
            "available": True,
            "engine": "langgraph",
            "graph_version": AGENT_GRAPH_VERSION,
            "llm_enabled": False,
            "nodes": list(GRAPH_NODE_ORDER),
            "state_schema": "GraphStateModel",
            "execution": execution,
            "latest": latest_summary,
            "latest_record": latest_record,
            "counts": counts,
            "total": total,
            "history_available": self.database is not None,
            "event": "decision",
            "isolation": {
                "simulation_only_actuation": True,
                "production_mqtt_access": False,
                "agents_have_actuator_handle": False,
            },
        }

    def get_decisions(
        self,
        *,
        limit: int = 50,
        status: str | None = None,
        mode: str | None = None,
    ) -> dict[str, Any]:
        if self.database is None:
            return {"count": 0, "total": 0, "decisions": []}
        try:
            with self.database.session() as session:
                statement = select(DecisionCycleRecord)
                count_statement = select(func.count()).select_from(DecisionCycleRecord)
                if status:
                    statement = statement.where(DecisionCycleRecord.status == status)
                    count_statement = count_statement.where(DecisionCycleRecord.status == status)
                if mode:
                    normalized = mode.strip().upper()
                    statement = statement.where(DecisionCycleRecord.mode == normalized)
                    count_statement = count_statement.where(DecisionCycleRecord.mode == normalized)
                total = int(session.scalar(count_statement) or 0)
                rows = list(
                    session.scalars(
                        statement.order_by(
                            DecisionCycleRecord.ts.desc(),
                            DecisionCycleRecord.cycle_id.desc(),
                        ).limit(max(1, min(int(limit), 200)))
                    )
                )
            return {
                "count": len(rows),
                "total": total,
                "decisions": [self._record_summary(row) for row in rows],
            }
        except Exception:  # noqa: BLE001
            LOG.exception("Agent decision list query failed")
            raise

    def get_decision(self, cycle_id: str) -> dict[str, Any] | None:
        if self.database is None:
            return None
        try:
            with self.database.session() as session:
                row = session.get(DecisionCycleRecord, cycle_id)
            if row is None:
                return None
            payload = dict(row.payload or {})
            payload = _public_payload(payload)
            payload.setdefault("cycle_id", row.cycle_id)
            return payload
        except Exception:  # noqa: BLE001
            LOG.exception("Agent decision lookup failed for %s", cycle_id)
            raise

    @staticmethod
    def _record_summary(row: DecisionCycleRecord) -> dict[str, Any]:
        payload = row.payload if isinstance(row.payload, Mapping) else {}
        summary = _decision_summary(payload)
        summary.update(
            {
                "cycle_id": row.cycle_id,
                "status": row.status,
                "mode": row.mode,
                "trigger": row.trigger,
                "provenance": row.provenance,
                "duration_ms": row.duration_ms,
                "observed_at": row.world_timestamp,
                "snapshot_ref": row.snapshot_ref,
                "created_at": _epoch(row.created_at) if row.created_at else None,
            }
        )
        return summary

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------
    def run_cycle(
        self,
        *,
        trigger: str = "manual",
        cycle_id: str | None = None,
    ) -> dict[str, Any]:
        normalized_trigger = (trigger or "manual").strip()[:32] or "manual"
        requested_id = (cycle_id or "").strip() or f"dec-{uuid.uuid4().hex[:16]}"
        if len(requested_id) > 64:
            requested_id = requested_id[:64]
        if self.database is not None:
            existing = self.get_decision(requested_id)
            if existing is not None:
                return {**existing, "already_recorded": True}
        if not self._cycle_lock.acquire(blocking=False):
            return {
                "status": "busy",
                "reason": "CYCLE_IN_PROGRESS",
                "cycle_id": self._active_cycle_id,
                "execution": {
                    "status": "running",
                    "active_cycle_id": self._active_cycle_id,
                    "active_node": self._active_node,
                },
            }
        started_monotonic = time.monotonic()
        started_at = self._now()
        with self._progress_lock:
            self._active_cycle_id = requested_id
            self._active_node = "observe"
            self._execution_status = "running"
        initial_state: dict[str, Any] = {
            "cycle_id": requested_id,
            "trigger": normalized_trigger,
            "started_at": started_at,
            "started_monotonic": started_monotonic,
            "observed_at": None,
            "executed_at": None,
            "finished_at": None,
            "duration_ms": None,
            "active_node": "observe",
            "mode": None,
            "provenance": "UNKNOWN",
            "snapshot_ref": None,
            "world": None,
            "resource": {},
            "forecast": {},
            "policy": {},
            "urgency": {},
            "proposals": [],
            "plan": None,
            "safety": None,
            "commands": [],
            "explanation": None,
            "advice": None,
            "node_results": [],
            "errors": [],
            "status": "running",
        }
        try:
            result = self.graph.invoke(initial_state, config={"recursion_limit": 50})
            final_payload = _public_payload(dict(result))
            if not isinstance(final_payload.get("proposals"), list):
                final_payload["proposals"] = []
            # Validate once more at the service boundary. Persisted rows are
            # already validated and written by the log node.
            try:
                validated = GraphStateModel.model_validate(
                    {
                        **final_payload,
                        "proposals": [
                            AgentProposal.model_validate(item).model_dump(mode="json")
                            if isinstance(item, Mapping)
                            else item
                            for item in final_payload.get("proposals", [])
                        ],
                    }
                )
                final_payload = validated.model_dump(mode="json")
                final_payload = _public_payload(final_payload)
            except Exception as exc:  # noqa: BLE001
                LOG.exception("Final graph state validation failed")
                final_payload.setdefault("errors", [])
                final_payload["errors"] = [
                    *final_payload.get("errors", []),
                    {
                        "node": "service",
                        "code": "FINAL_STATE_INVALID",
                        "message": str(exc)[:480],
                    },
                ]
                final_payload["status"] = "failed"
            persisted = self.get_decision(requested_id) if self.database is not None else None
            if persisted is None and self.database is not None:
                # The log node persistence failed or a graph factory skipped it.
                # Keep this explicit and never claim a stored record exists.
                final_payload["status"] = "failed"
                final_payload.setdefault("errors", [])
                final_payload["errors"] = [
                    *final_payload.get("errors", []),
                    {
                        "node": "service",
                        "code": "DECISION_NOT_PERSISTED",
                        "message": "The log node did not persist this decision cycle.",
                    },
                ]
            self._latest = final_payload
            self._publish_completed(final_payload)
            return final_payload
        except Exception as exc:  # noqa: BLE001
            LOG.exception("Agent graph execution failed for %s", requested_id)
            now = self._now()
            failed_payload: dict[str, Any] = {
                "cycle_id": requested_id,
                "trigger": normalized_trigger,
                "started_at": started_at,
                "observed_at": None,
                "executed_at": now,
                "finished_at": now,
                "duration_ms": round(max(0.0, (time.monotonic() - started_monotonic) * 1000.0), 3),
                "active_node": "log",
                "mode": None,
                "provenance": "UNKNOWN",
                "snapshot_ref": None,
                "world": None,
                "resource": {},
                "forecast": {},
                "policy": {},
                "urgency": {},
                "proposals": [],
                "plan": None,
                "safety": None,
                "commands": [],
                "explanation": None,
                "advice": None,
                "node_results": [],
                "errors": [
                    {
                        "node": "graph",
                        "code": "GRAPH_EXECUTION_FAILED",
                        "message": f"{exc.__class__.__name__}: {exc}"[:480],
                    }
                ],
                "status": "failed",
            }
            try:
                GraphStateModel.model_validate(failed_payload)
            except Exception:  # noqa: BLE001
                pass
            if self.database is not None:
                try:
                    self._save_decision(failed_payload)
                except Exception:  # noqa: BLE001
                    LOG.exception("Failed graph record could not be saved")
                    failed_payload["errors"].append(
                        {
                            "node": "log",
                            "code": "DECISION_PERSIST_FAILED",
                            "message": "The failed execution record could not be saved.",
                        }
                    )
            self._latest = failed_payload
            self._publish_completed(failed_payload)
            return failed_payload
        finally:
            with self._progress_lock:
                self._active_cycle_id = None
                self._active_node = None
                self._execution_status = "idle"
            self._cycle_lock.release()

    def _now(self) -> float:
        try:
            return _epoch(self.clock())
        except Exception:  # noqa: BLE001
            return time.time()

    def _save_decision(self, payload: Mapping[str, Any]) -> str | None:
        if self.database is None:
            raise RuntimeError("DECISION_DATABASE_UNAVAILABLE")
        clean = copy.deepcopy(_public_payload(payload))
        cycle_id = str(clean.get("cycle_id") or "")
        if not cycle_id:
            raise ValueError("Decision cycle has no cycle_id.")
        # The record is written once by this method, so the stored log result
        # can truthfully report persistence without rewriting history later.
        node_results = clean.get("node_results")
        if isinstance(node_results, list) and node_results:
            last = node_results[-1]
            if isinstance(last, dict) and last.get("node") == "log":
                summary = dict(last.get("summary") or {})
                summary["persisted"] = True
                summary["cycle_id"] = cycle_id
                last["summary"] = summary
        now_epoch = clean.get("finished_at") or clean.get("started_at") or self._now()
        try:
            finished = float(now_epoch)
        except TypeError, ValueError:
            finished = self._now()
        ts = _naive(finished)
        plan = clean.get("plan") if isinstance(clean.get("plan"), Mapping) else None
        final_decision_status = (
            str(plan.get("status")) if isinstance(plan, Mapping) and plan.get("status") else None
        )
        with self.database.session() as session:
            existing = session.get(DecisionCycleRecord, cycle_id)
            if existing is not None:
                # Historical decision records are immutable and never rewritten.
                return existing.cycle_id
            session.add(
                DecisionCycleRecord(
                    cycle_id=cycle_id,
                    ts=ts,
                    status=str(clean.get("status") or "failed"),
                    mode=clean.get("mode"),
                    trigger=str(clean.get("trigger") or "manual"),
                    provenance=str(clean.get("provenance") or "UNKNOWN"),
                    duration_ms=clean.get("duration_ms"),
                    world_timestamp=(
                        int(clean["observed_at"]) if clean.get("observed_at") is not None else None
                    ),
                    snapshot_ref=clean.get("snapshot_ref"),
                    final_decision_status=final_decision_status,
                    payload=clean,
                )
            )
        return cycle_id

    def _publish_completed(self, payload: Mapping[str, Any]) -> None:
        if self.events is None:
            return
        public = _public_payload(payload)
        try:
            self.events.publish(
                "decision",
                {
                    **public,
                    "timestamp": self._now(),
                    "summary": _decision_summary(public),
                },
            )
        except Exception:  # noqa: BLE001
            LOG.exception("Decision event publish failed")
        advice = public.get("advice")
        if isinstance(advice, Mapping) and advice.get("items"):
            try:
                self.events.publish(
                    "advice_new",
                    {
                        "cycle_id": public.get("cycle_id"),
                        "advice": advice,
                        "status": public.get("status"),
                    },
                )
            except Exception:  # noqa: BLE001
                LOG.exception("Advice event publish failed")


class AgentCycleMonitor:
    """Periodic scheduler for the graph, matching existing monitor patterns."""

    def __init__(
        self,
        service: AgentGraphService,
        *,
        interval_s: float = AGENT_CYCLE_INTERVAL_S,
        run_immediately: bool = True,
    ) -> None:
        self.service = service
        self.interval_s = max(0.1, float(interval_s))
        self.run_immediately = run_immediately
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="samanvay-agent-cycle", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        if self.run_immediately:
            self._tick()
        while not self._stop.wait(self.interval_s):
            self._tick()

    def _tick(self) -> None:
        try:
            self.service.run_cycle(trigger="schedule")
        except Exception:  # noqa: BLE001 - scheduler must not die or block telemetry
            LOG.exception("Scheduled agent graph cycle failed")

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
