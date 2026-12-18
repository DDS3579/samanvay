"""S-15 persistent control plane: operating modes, drought mode and kill switch.

The control plane is authoritative and database-backed. It never publishes MQTT
messages and never enables a physical transport. All ON commands still pass
through the S-14 safety gateway and S-12 simulation transport.
"""

from __future__ import annotations

import logging
import math
import threading
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import yaml
from sqlalchemy import select

from backend.app.alert_rules import (
    ALERT_DROUGHT_CONFIGURATION_INCOMPLETE,
    ALERT_DROUGHT_MODE_ACTIVATED,
    ALERT_DROUGHT_MODE_DEACTIVATED,
    ALERT_KILL_SWITCH_ACTIVE,
    ALERT_KILL_SWITCH_STOP_UNCONFIRMED,
    SEVERITY_CRITICAL,
    SEVERITY_WARNING,
    AlertCandidate,
)
from backend.app.calibration import FRESHNESS_THRESHOLD_S
from backend.app.db import Database
from backend.app.engine import safety as safety_engine
from backend.app.models import (
    DroughtState,
    DroughtTransition,
    KillSwitchEvent,
    KillSwitchState,
    KillSwitchStopRequest,
    OperatingModeState,
    OperatingModeTransition,
    utcnow,
)
from backend.app.pack_config import load_allocation_policy, pack_path
from backend.app.state import WorldState

LOG = logging.getLogger("samanvay.control")

MODE_AUTO = "AUTO"
MODE_MANUAL = "MANUAL"
MODE_OBSERVE = "OBSERVE"
MODES: tuple[str, ...] = (MODE_AUTO, MODE_MANUAL, MODE_OBSERVE)

DEFAULT_DROUGHT_ACTIVATION_PCT = 30.0

RESERVE_NOT_ACTIVE = "NOT_ACTIVE"
RESERVE_APPLIED = "APPLIED"
RESERVE_CONFIGURATION_INCOMPLETE = "CONFIGURATION_INCOMPLETE"

KILL_UNCONFIRMED = "DISPATCHED_UNCONFIRMED"
KILL_CONFIRMED = "CONFIRMED_STOPPED"
KILL_ACKNOWLEDGED = "ACKNOWLEDGED"
KILL_FAILED = "FAILED"

DROUGHT_CRITICAL_ONLY_RESTRICTION = "DROUGHT_CRITICAL_ONLY_RESTRICTION"


class ControlError(ValueError):
    def __init__(self, message: str, code: str = "CONTROL_ERROR", status: int = 409) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


class EventSink(Protocol):
    def publish(self, event: str, data: Mapping[str, Any]) -> bool: ...


class AlertSink(Protocol):
    def apply_condition(self, candidate: AlertCandidate, *, active: bool = True): ...


@dataclass(frozen=True)
class DroughtConfig:
    pack: str
    activation_pct: float | None = 30.0
    activation_source: str = "packs/irrigation.yaml:resource.drought_activation_pct"
    reserve_floor_l: float | None = None
    reserve_source: str | None = None
    error: str | None = None


def _num(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def load_drought_config(pack: str) -> DroughtConfig:
    """Load drought activation and optional drought reserve from the active pack.

    No drought reserve value is invented. When the field is absent or invalid,
    `reserve_floor_l` is None and the caller reports CONFIGURATION_INCOMPLETE.
    """
    active = (pack or "").strip()
    if not active:
        return DroughtConfig(
            pack=active, activation_pct=None, error="No active pack is configured."
        )
    path = pack_path(active)
    if not path.is_file():
        return DroughtConfig(
            pack=active, activation_pct=None, error=f"Pack file not found: {path.name}"
        )
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        return DroughtConfig(
            pack=active, activation_pct=None, error=f"Pack could not be read: {exc}"
        )
    resource = data.get("resource") if isinstance(data, Mapping) else None
    if not isinstance(resource, Mapping):
        return DroughtConfig(
            pack=active, activation_pct=None, error="Pack has no resource section."
        )

    raw_activation = resource.get("drought_activation_pct")
    if raw_activation is None:
        activation = DEFAULT_DROUGHT_ACTIVATION_PCT
        activation_source = "default:30.0% (resource.drought_activation_pct absent)"
    else:
        activation = _num(raw_activation)
        activation_source = f"packs/{active}.yaml:resource.drought_activation_pct"
        if activation is None or not 0.0 < activation <= 100.0:
            return DroughtConfig(
                pack=active,
                activation_pct=None,
                activation_source=activation_source,
                error="resource.drought_activation_pct must be a number in (0, 100].",
            )

    raw_reserve = resource.get("drought_reserve_floor_l")
    reserve = _num(raw_reserve)
    reserve_source = f"packs/{active}.yaml:resource.drought_reserve_floor_l"
    if raw_reserve is None or reserve is None:
        reserve = None
    return DroughtConfig(
        pack=active,
        activation_pct=activation,
        activation_source=activation_source,
        reserve_floor_l=reserve,
        reserve_source=reserve_source,
    )


class ForecastProvider(Protocol):
    """Optional S-20 reservoir forecast source."""

    implemented: bool

    def forecast(self) -> dict[str, Any]: ...


class NoForecastProvider:
    """S-20 is not implemented in this repository."""

    implemented = False

    def forecast(self) -> dict[str, Any]:
        return {"available": False, "reason": "S20_NOT_IMPLEMENTED"}


class StaticForecastProvider:
    """Test/fixture forecast source. Explicitly marks itself as implemented."""

    implemented = True

    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def forecast(self) -> dict[str, Any]:
        return dict(self.payload)


class PersistentSafetyStateProvider:
    """Authoritative S-14 kill-switch state backed by the S-15 table.

    No row or an uncommissioned row is UNKNOWN, so ON commands fail closed.
    """

    def __init__(self, database: Database) -> None:
        self.database = database

    def state(self) -> safety_engine.KillSwitchContext:
        try:
            with self.database.session() as session:
                row = session.get(KillSwitchState, 1)
            if row is None or not row.commissioned:
                return safety_engine.KillSwitchContext(
                    state="unknown",
                    source="no_persistent_kill_switch_state",
                )
            return safety_engine.KillSwitchContext(
                state="on" if row.active else "off",
                source="persistent_kill_switch_state",
            )
        except Exception:  # noqa: BLE001 - fail closed
            LOG.exception("Persistent kill-switch state lookup failed")
            return safety_engine.KillSwitchContext(
                state="unknown", source="persistent_state_lookup_error"
            )


def _epoch(value: datetime | None) -> float | None:
    if value is None:
        return None
    return float(value.replace(tzinfo=UTC).timestamp())


def _naive(epoch: float) -> datetime:
    return datetime.fromtimestamp(epoch, UTC).replace(tzinfo=None)


class ControlService:
    """Owns persistent mode, drought and kill-switch state and transitions."""

    def __init__(
        self,
        database: Database,
        state: WorldState,
        *,
        actuation: Any | None = None,
        alerts: AlertSink | None = None,
        events: EventSink | None = None,
        clock: Callable[[], datetime] = utcnow,
        simulation_status: Callable[[], dict[str, Any] | None] | None = None,
        drought_config_loader: Callable[[str], DroughtConfig] | None = None,
        policy_loader: Callable[[str], Any] = load_allocation_policy,
        forecast: ForecastProvider | None = None,
        initialize_safe_defaults: bool = False,
        initial_mode: str = MODE_OBSERVE,
        provenance: str = "UNKNOWN",
    ) -> None:
        self.database = database
        self.state = state
        self.actuation = actuation
        self.alerts = alerts
        self.events = events
        self.clock = clock
        self.simulation_status = simulation_status
        self.drought_config_loader = drought_config_loader or load_drought_config
        self.policy_loader = policy_loader
        self.forecast = forecast or NoForecastProvider()
        self.provenance = provenance
        self._lock = threading.RLock()
        self._activation_lock = threading.Lock()
        self._ensure_rows(initial_mode, initialize_safe_defaults)
        try:
            self.state.mode = self.mode()["mode"].lower()
        except Exception:  # noqa: BLE001 - state remains usable for status checks
            LOG.exception("Could not sync world state mode from persistent control state")

    # ------------------------------------------------------------------
    # Initialization and persistence helpers
    # ------------------------------------------------------------------
    def _ensure_rows(self, initial_mode: str, initialize_safe_defaults: bool) -> None:
        now = self.clock()
        normalized = (initial_mode or MODE_OBSERVE).strip().upper()
        if normalized not in MODES:
            normalized = MODE_OBSERVE
        with self.database.session() as session:
            mode_row = session.get(OperatingModeState, 1)
            if mode_row is None:
                mode_row = OperatingModeState(
                    id=1,
                    mode=normalized,
                    previous_mode=None,
                    changed_at=now,
                    reason="Explicit startup default; no operator change has occurred.",
                    actor="system",
                    source="startup_default",
                )
                session.add(mode_row)
                session.add(
                    OperatingModeTransition(
                        mode=normalized,
                        previous_mode=None,
                        changed_at=now,
                        reason="Explicit startup default at first initialization.",
                        actor="system",
                        source="startup_default",
                    )
                )
            drought_row = session.get(DroughtState, 1)
            if drought_row is None:
                session.add(
                    DroughtState(
                        id=1,
                        active=False,
                        reserve_escalation_status=RESERVE_NOT_ACTIVE,
                        configuration_complete=False,
                        forecast_status=(
                            "IMPLEMENTED"
                            if getattr(self.forecast, "implemented", False)
                            else "NOT_IMPLEMENTED"
                        ),
                        operator_suppressed=False,
                    )
                )
            kill_row = session.get(KillSwitchState, 1)
            if kill_row is None and initialize_safe_defaults:
                now_iso = now
                session.add(
                    KillSwitchState(
                        id=1,
                        active=False,
                        commissioned=True,
                        event_id=None,
                        trigger_source="startup_default",
                        activation_reason=None,
                        stop_summary={},
                        all_confirmed=True,
                    )
                )
                session.add(
                    KillSwitchEvent(
                        id=f"kse-{uuid.uuid4().hex}",
                        event_id=f"ks-{uuid.uuid4().hex[:16]}",
                        action="COMMISSIONED_SAFE_DEFAULT",
                        at=now_iso,
                        actor="system",
                        source="startup_default",
                        reason="Explicit safe simulation default: kill switch released.",
                        stop_results=[],
                        all_confirmed=True,
                    )
                )

    def _mode_row(self, session) -> OperatingModeState:  # noqa: ANN001
        row = session.get(OperatingModeState, 1)
        if row is None:
            raise ControlError("Operating mode state is missing.", "MODE_STATE_MISSING", 503)
        return row

    def _drought_row(self, session) -> DroughtState:  # noqa: ANN001
        row = session.get(DroughtState, 1)
        if row is None:
            raise ControlError("Drought state is missing.", "DROUGHT_STATE_MISSING", 503)
        return row

    def _kill_row(self, session) -> KillSwitchState | None:  # noqa: ANN001
        return session.get(KillSwitchState, 1)

    # ------------------------------------------------------------------
    # Read state
    # ------------------------------------------------------------------
    def mode(self) -> dict[str, Any]:
        with self.database.session() as session:
            row = self._mode_row(session)
            valid = row.mode in MODES
            return {
                "mode": row.mode if valid else MODE_OBSERVE,
                "mode_valid": valid,
                "previous_mode": row.previous_mode,
                "changed_at": _epoch(row.changed_at),
                "reason": row.reason,
                "actor": row.actor,
                "source": row.source,
            }

    def status(self) -> dict[str, Any]:
        self.evaluate_drought()
        with self.database.session() as session:
            mode_row = self._mode_row(session)
            drought = self._drought_row(session)
            kill = self._kill_row(session)
            stops = list(
                session.scalars(
                    select(KillSwitchStopRequest).order_by(
                        KillSwitchStopRequest.id
                    )
                )
            )
        return {
            "simulation_only": True,
            "provenance": self.provenance,
            "mode": self._mode_payload(mode_row),
            "drought": self._drought_payload(drought),
            "kill_switch": self._kill_payload(kill, stops),
            "pumps": self._pump_status(),
        }

    def _mode_payload(self, row: OperatingModeState) -> dict[str, Any]:
        valid = row.mode in MODES
        return {
            "mode": row.mode if valid else MODE_OBSERVE,
            "mode_valid": valid,
            "previous_mode": row.previous_mode,
            "changed_at": _epoch(row.changed_at),
            "reason": row.reason,
            "actor": row.actor,
            "source": row.source,
        }

    def _drought_payload(self, row: DroughtState) -> dict[str, Any]:
        return {
            "active": bool(row.active),
            "activated_at": _epoch(row.activated_at),
            "activation_reason": row.activation_reason,
            "activation_source": row.activation_source,
            "evidence": dict(row.evidence or {}),
            "reserve_escalation_status": row.reserve_escalation_status,
            "configuration_complete": bool(row.configuration_complete),
            "normal_reserve_floor_l": row.normal_reserve_floor_l,
            "effective_reserve_floor_l": row.effective_reserve_floor_l,
            "configured_drought_reserve_floor_l": row.configured_drought_reserve_floor_l,
            "critical_only": bool(row.active),
            "forecast_status": row.forecast_status,
            "forecast_reason": (row.evidence or {}).get("forecast_reason"),
            "forecast_decision_reason": (row.evidence or {}).get("forecast_decision_reason"),
            "operator_suppressed": bool(row.operator_suppressed),
            "deactivated_at": _epoch(row.deactivated_at),
            "deactivation_reason": row.deactivation_reason,
            "deactivation_actor": row.deactivation_actor,
        }

    @staticmethod
    def _with_forecast_context(
        evidence: Any,
        *,
        status: str,
        reason: Any,
        decision_reason: Any,
    ) -> dict[str, Any]:
        updated = dict(evidence or {}) if isinstance(evidence, Mapping) else {}
        updated["forecast_status"] = status
        updated["forecast_reason"] = reason
        updated["forecast_decision_reason"] = decision_reason
        return updated

    def _kill_payload(
        self, row: KillSwitchState | None, stops: list[KillSwitchStopRequest]
    ) -> dict[str, Any]:
        if row is None or not row.commissioned:
            return {
                "state": "unknown",
                "active": None,
                "commissioned": False,
                "authoritative": False,
                "event_id": None,
                "activated_at": None,
                "released_at": None,
                "trigger_source": None,
                "activation_reason": None,
                "release_reason": None,
                "release_actor": None,
                "all_confirmed": False,
                "stop_requests": [],
                "source": "no_persistent_kill_switch_state",
            }
        event_stops = [row_stop for row_stop in stops if row_stop.event_id == row.event_id]
        return {
            "state": "on" if row.active else "off",
            "active": bool(row.active),
            "commissioned": True,
            "authoritative": True,
            "event_id": row.event_id,
            "activated_at": _epoch(row.activated_at),
            "released_at": _epoch(row.released_at),
            "trigger_source": row.trigger_source,
            "activation_reason": row.activation_reason,
            "release_reason": row.release_reason,
            "release_actor": row.release_actor,
            "all_confirmed": bool(row.all_confirmed),
            "stop_requests": [self._stop_payload(item) for item in event_stops],
            "source": "persistent_kill_switch_state",
        }

    @staticmethod
    def _stop_payload(row: KillSwitchStopRequest) -> dict[str, Any]:
        return {
            "node_id": row.node_id,
            "actuator": row.actuator,
            "cmd_id": row.cmd_id,
            "request_id": row.request_id,
            "status": row.status,
            "dispatched_at": _epoch(row.dispatched_at),
            "acknowledged_at": _epoch(row.acknowledged_at),
            "confirmed_at": _epoch(row.confirmed_at),
            "detail": row.detail,
            "pump_on_at_check": row.pump_on_at_check,
        }

    def _pump_status(self) -> list[dict[str, Any]]:
        sim = self._sim_status()
        pumps = sim.get("pumps") if isinstance(sim, dict) else None
        if not isinstance(pumps, dict):
            pumps = {}
        nodes = sorted(set(self.state.active_farm_ids) | set(pumps))
        result = []
        for node_id in nodes:
            item = pumps.get(node_id)
            result.append(
                {
                    "node_id": node_id,
                    "actuator": "pump",
                    "pump_on": item.get("pump_on") if isinstance(item, dict) else None,
                    "state_known": isinstance(item, dict) and isinstance(item.get("pump_on"), bool),
                    "active_cmd_id": item.get("active_cmd_id") if isinstance(item, dict) else None,
                    "simulation_provider": sim is not None,
                }
            )
        return result

    def _sim_status(self) -> dict[str, Any] | None:
        if self.simulation_status is None:
            return None
        try:
            payload = self.simulation_status()
        except Exception:  # noqa: BLE001
            LOG.exception("Simulation status provider failed")
            return None
        return payload if isinstance(payload, dict) else None

    def _pump_state(self, node_id: str) -> dict[str, Any] | None:
        sim = self._sim_status()
        pumps = sim.get("pumps") if isinstance(sim, dict) else None
        if isinstance(pumps, dict):
            item = pumps.get(node_id)
            if isinstance(item, dict):
                return item
        return None

    # ------------------------------------------------------------------
    # Operating mode
    # ------------------------------------------------------------------
    def set_mode(
        self, mode: str, *, reason: str | None = None, actor: str | None = None
    ) -> dict[str, Any]:
        normalized = (mode or "").strip().upper()
        if normalized not in MODES:
            raise ControlError(
                f"Unknown operating mode {mode!r}. Use AUTO, MANUAL or OBSERVE.",
                "INVALID_OPERATING_MODE",
                400,
            )
        now = self.clock()
        with self._lock, self.database.session() as session:
            row = self._mode_row(session)
            if row.mode == normalized:
                return self.status()
            previous = row.mode
            row.previous_mode = previous
            row.mode = normalized
            self.state.mode = normalized.lower()
            row.changed_at = now
            row.reason = (reason or "").strip() or "Operator changed the operating mode."
            row.actor = (actor or "").strip() or None
            row.source = "operator"
            session.add(
                OperatingModeTransition(
                    mode=normalized,
                    previous_mode=previous,
                    changed_at=now,
                    reason=row.reason,
                    actor=row.actor,
                    source="operator",
                )
            )
        self._publish(
            "control_mode_changed",
            {
                "mode": normalized,
                "previous_mode": previous,
                "changed_at": _epoch(now),
                "reason": reason,
                "actor": actor,
                "simulation_only": True,
            },
        )
        return self.status()

    # ------------------------------------------------------------------
    # Drought mode
    # ------------------------------------------------------------------
    def _reservoir_evidence(self, threshold: float) -> dict[str, Any]:
        snapshot = self.state.snapshot()
        node = snapshot.reservoir
        metric = None
        if node is not None:
            metric = next((item for item in node.metrics if item.metric == "dist_cm"), None)
        if metric is None:
            return {
                "available": False,
                "reason": "RESERVOIR_READING_MISSING",
                "value": None,
                "quality": "missing",
                "calibrated": False,
                "age_seconds": None,
                "threshold_pct": threshold,
                "activation_source": "fallback_below_threshold",
            }
        value = metric.calibrated_value if metric.calibrated else None
        now_epoch = _epoch(self.clock()) or 0.0
        received = metric.received_at
        age = (
            max(0.0, now_epoch - float(received))
            if received is not None
            else metric.age_seconds
        )
        quality = metric.quality
        if quality == "stale" and metric.calibrated:
            quality = "stale" if age is None or age > FRESHNESS_THRESHOLD_S else "valid"
        valid = (
            bool(metric.calibrated)
            and value is not None
            and quality == "valid"
            and age is not None
            and age <= FRESHNESS_THRESHOLD_S
            and 0.0 <= float(value) <= 100.0
        )
        reason = None
        if not metric.calibrated:
            reason = "RESERVOIR_UNCALIBRATED"
        elif quality != "valid":
            reason = f"RESERVOIR_QUALITY_{quality.upper()}"
        elif age is None or age > FRESHNESS_THRESHOLD_S:
            reason = "RESERVOIR_READING_STALE"
        elif value is None or not 0.0 <= float(value) <= 100.0:
            reason = "RESERVOIR_OUT_OF_RANGE"
        return {
            "available": valid,
            "reason": reason,
            "value": float(value) if value is not None else None,
            "quality": quality,
            "calibrated": bool(metric.calibrated),
            "age_seconds": age,
            "threshold_pct": threshold,
            "activation_source": "fallback_below_threshold",
            "calibration_id": metric.calibration_id,
            "calibration_version": metric.calibration_version,
        }

    def _reserve_details(self) -> dict[str, Any]:
        policy = self.policy_loader(self.state.pack or "irrigation")
        normal = getattr(policy, "reserve_floor_l", None)
        capacity = getattr(policy, "capacity_l", None)
        config = self.drought_config_loader(self.state.pack or "irrigation")
        reserve = config.reserve_floor_l
        status = RESERVE_CONFIGURATION_INCOMPLETE
        effective = None
        reason = None
        if config.error:
            reason = config.error
        elif reserve is None:
            reason = "resource.drought_reserve_floor_l is missing from the active pack."
        elif normal is not None and reserve < normal:
            reason = "drought reserve floor is below the normal reserve floor."
        elif capacity is not None and reserve > capacity:
            reason = "drought reserve floor exceeds validated resource capacity."
        else:
            status = RESERVE_APPLIED
            effective = float(reserve)
        return {
            "status": status,
            "complete": status == RESERVE_APPLIED,
            "normal_reserve_floor_l": normal,
            "configured_drought_reserve_floor_l": reserve,
            "effective_reserve_floor_l": effective,
            "capacity_l": capacity,
            "reason": reason,
            "source": config.reserve_source,
        }

    def evaluate_drought(self) -> dict[str, Any]:
        """Apply activation logic from forecast (if S-20 exists) or fallback."""
        with self._lock:
            now = self.clock()
            activated: dict[str, Any] | None = None
            with self.database.session() as session:
                row = self._drought_row(session)
                payload = self._drought_payload(row)
                if row.active:
                    return payload
                config = self.drought_config_loader(self.state.pack or "irrigation")
                threshold = config.activation_pct
                if threshold is None:
                    row.forecast_status = "UNKNOWN"
                    return self._drought_payload(row)
                reservoir = self._reservoir_evidence(threshold)
                implemented = bool(getattr(self.forecast, "implemented", False))
                if implemented:
                    try:
                        forecast_payload = self.forecast.forecast()
                    except Exception as exc:  # noqa: BLE001
                        forecast_payload = {
                            "available": False,
                            "reason": f"FORECAST_PROVIDER_ERROR:{exc.__class__.__name__}",
                        }
                    if not self._forecast_valid(forecast_payload):
                        row.forecast_status = "UNKNOWN"
                        row.evidence = self._with_forecast_context(
                            row.evidence,
                            status="UNKNOWN",
                            reason=forecast_payload.get("reason")
                            or forecast_payload.get("reason_code")
                            or "FORECAST_UNAVAILABLE",
                            decision_reason="FORECAST_UNAVAILABLE",
                        )
                        return self._drought_payload(row)
                    row.forecast_status = "AVAILABLE"
                    row.evidence = self._with_forecast_context(
                        row.evidence,
                        status="AVAILABLE",
                        reason=None,
                        decision_reason=forecast_payload.get("decision_reason"),
                    )
                    if row.operator_suppressed:
                        if reservoir.get("available") and reservoir.get("value") is not None:
                            recovered = float(reservoir["value"]) >= float(threshold)
                            fresh_after_release = False
                            age = reservoir.get("age_seconds")
                            if recovered and age is not None and row.deactivated_at is not None:
                                sample_at = now - timedelta(seconds=float(age))
                                fresh_after_release = sample_at > row.deactivated_at
                            if recovered and fresh_after_release:
                                row.operator_suppressed = False
                                row.deactivation_reason = (
                                    "Reservoir recovered to or above the activation threshold; "
                                    "operator suppression cleared."
                                )
                                return self._drought_payload(row)
                            return self._drought_payload(row)
                        return self._drought_payload(row)
                    if not forecast_payload.get("predicts_reserve_breach_before_refill"):
                        return self._drought_payload(row)
                    if not reservoir.get("available"):
                        return self._drought_payload(row)
                    activated = self._activate_drought_locked(
                        session,
                        row,
                        now,
                        reason=(
                            "S-20 forecast predicts the reservoir will reach the reserve "
                            "floor before refill."
                        ),
                        source="S20_FORECAST",
                        evidence={"reservoir": reservoir, "forecast": forecast_payload},
                    )
                    payload = activated
                else:
                    row.forecast_status = "NOT_IMPLEMENTED"
                    if row.operator_suppressed:
                        if reservoir.get("available") and reservoir.get("value") is not None:
                            if float(reservoir["value"]) >= float(threshold):
                                row.operator_suppressed = False
                                row.deactivation_reason = (
                                    "Reservoir recovered to or above the activation threshold; "
                                    "operator suppression cleared."
                                )
                        payload = self._drought_payload(row)
                    elif not reservoir.get("available"):
                        payload = self._drought_payload(row)
                    elif float(reservoir["value"]) < float(threshold):
                        activated = self._activate_drought_locked(
                            session,
                            row,
                            now,
                            reason=(
                                f"Calibrated reservoir level {float(reservoir['value']):.2f}% "
                                f"is below the configured {float(threshold):.2f}% "
                                "drought activation threshold."
                            ),
                            source="FALLBACK_BELOW_THRESHOLD",
                            evidence={"reservoir": reservoir, "forecast_status": "NOT_IMPLEMENTED"},
                        )
                        payload = activated
                    else:
                        payload = self._drought_payload(row)
            if activated is not None:
                self._apply_drought_alert(activated, str(activated.get("event_id")))
                self._publish("drought_mode_changed", activated)
            return payload

    @staticmethod
    def _forecast_valid(payload: Any) -> bool:
        if not isinstance(payload, Mapping):
            return False
        if not payload.get("available"):
            return False
        if payload.get("stale"):
            return False
        if payload.get("valid") is False:
            return False
        if payload.get("trustworthy") is False:
            return False
        return isinstance(payload.get("predicts_reserve_breach_before_refill"), bool)

    def _activate_drought_locked(
        self,
        session,  # noqa: ANN001
        row: DroughtState,
        now: datetime,
        *,
        reason: str,
        source: str,
        evidence: dict[str, Any],
    ) -> dict[str, Any]:
        reserve = self._reserve_details()
        event_id = f"drought-{uuid.uuid4().hex[:16]}"
        row.active = True
        row.activated_at = now
        row.activation_reason = reason
        row.activation_source = source
        row.evidence = {
            **evidence,
            "critical_only_policy": "active",
            "reserve": reserve,
            "activation_pct": self._threshold_for_evidence(),
        }
        row.reserve_escalation_status = reserve["status"]
        row.configuration_complete = bool(reserve["complete"])
        row.normal_reserve_floor_l = reserve["normal_reserve_floor_l"]
        row.effective_reserve_floor_l = reserve["effective_reserve_floor_l"]
        row.configured_drought_reserve_floor_l = reserve["configured_drought_reserve_floor_l"]
        row.operator_suppressed = False
        row.deactivated_at = None
        row.deactivation_reason = None
        row.deactivation_actor = None
        session.add(
            DroughtTransition(
                active=True,
                changed_at=now,
                reason=reason,
                source=source,
                actor="system",
                evidence=dict(row.evidence),
                reserve_escalation_status=reserve["status"],
                effective_reserve_floor_l=reserve["effective_reserve_floor_l"],
                event_id=event_id,
            )
        )
        payload = self._drought_payload(row)
        payload["event_id"] = event_id
        session.flush()
        return payload

    def _threshold_for_evidence(self) -> float | None:
        config = self.drought_config_loader(self.state.pack or "irrigation")
        return config.activation_pct

    def deactivate_drought(
        self, *, reason: str | None = None, actor: str | None = None, confirm: bool = False
    ) -> dict[str, Any]:
        if not confirm:
            raise ControlError(
                "Explicit confirmation is required to deactivate drought mode.",
                "CONFIRMATION_REQUIRED",
                400,
            )
        now = self.clock()
        self._lock.acquire()
        try:
            with self.database.session() as session:
                row = self._drought_row(session)
                if not row.active:
                    return self._drought_payload(row)
                event_id = f"drought-{uuid.uuid4().hex[:16]}"
                row.active = False
                row.deactivated_at = now
                row.deactivation_reason = (
                    (reason or "").strip() or "Operator deactivated drought mode."
                )
                row.deactivation_actor = (actor or "").strip() or None
                row.operator_suppressed = True
                row.reserve_escalation_status = RESERVE_NOT_ACTIVE
                row.effective_reserve_floor_l = None
                row.configuration_complete = False
                session.add(
                    DroughtTransition(
                        active=False,
                        changed_at=now,
                        reason=row.deactivation_reason,
                        source="operator",
                        actor=row.deactivation_actor,
                        evidence=dict(row.evidence or {}),
                        reserve_escalation_status=RESERVE_NOT_ACTIVE,
                        effective_reserve_floor_l=None,
                        event_id=event_id,
                    )
                )
                payload = self._drought_payload(row)
                payload["event_id"] = event_id
        finally:
            self._lock.release()
        self._resolve_alert("control:drought:active")
        self._resolve_alert("control:drought:config_incomplete")
        self._alert(
            ALERT_DROUGHT_MODE_DEACTIVATED,
            SEVERITY_WARNING,
            "control:drought:deactivated",
            "Drought mode deactivated",
            "An operator deactivated drought mode. Normal reserve policy applies. "
            "The system will not auto-activate again until the reservoir recovers above "
            "the activation threshold.",
            {"reason": payload.get("deactivation_reason"), "actor": actor, "event_id": event_id},
            active=True,
        )
        self._publish("drought_mode_changed", payload)
        return payload

    def drought_policy(self) -> dict[str, Any]:
        self.evaluate_drought()
        with self.database.session() as session:
            row = self._drought_row(session)
            return {
                "active": bool(row.active),
                "critical_only": bool(row.active),
                "reserve_escalation_status": row.reserve_escalation_status,
                "configuration_complete": bool(row.configuration_complete),
                "normal_reserve_floor_l": row.normal_reserve_floor_l,
                "effective_reserve_floor_l": row.effective_reserve_floor_l,
                "activation_reason": row.activation_reason,
            }

    def critical_eligibility(self, node_id: str) -> dict[str, Any]:
        """Return whether a farm is demonstrably below its critical threshold."""
        with self.database.session() as session:
            row = self._drought_row(session)
            active = bool(row.active)
        if not active:
            return {
                "allowed": True,
                "reason": None,
                "drought_active": False,
                "currently_below_critical": None,
            }
        snapshot = self.state.snapshot()
        farm = next((item for item in snapshot.farms if item.node_id == node_id), None)
        metric = None
        if farm is not None:
            metric = next((item for item in farm.metrics if item.metric == "soil_raw"), None)
        policy = self.policy_loader(self.state.pack or "irrigation")
        spec = policy.consumer(node_id) if hasattr(policy, "consumer") else None
        critical = getattr(spec, "critical", None)
        base = {
            "drought_active": True,
            "node_id": node_id,
            "critical_moisture": critical,
            "value": None,
            "quality": None,
            "calibrated": False,
            "age_seconds": None,
            "reason": DROUGHT_CRITICAL_ONLY_RESTRICTION,
        }
        if farm is None or metric is None:
            return {**base, "allowed": False, "detail": "Farm or moisture reading is missing."}
        value = metric.calibrated_value if metric.calibrated else None
        now_epoch = _epoch(self.clock()) or 0.0
        received = metric.received_at
        age = (
            max(0.0, now_epoch - float(received))
            if received is not None
            else metric.age_seconds
        )
        quality = metric.quality
        if quality == "stale" and metric.calibrated:
            quality = "stale" if age is None or age > FRESHNESS_THRESHOLD_S else "valid"
        calibrated = bool(metric.calibrated)
        base.update(
            {
                "value": float(value) if value is not None else None,
                "quality": quality,
                "calibrated": calibrated,
                "age_seconds": age,
            }
        )
        if not calibrated or value is None:
            return {**base, "allowed": False, "detail": "Moisture is not calibrated."}
        if quality != "valid":
            return {**base, "allowed": False, "detail": f"Moisture quality is {quality}."}
        if age is None or age > FRESHNESS_THRESHOLD_S:
            return {**base, "allowed": False, "detail": "Moisture reading is stale."}
        if not 0.0 <= float(value) <= 100.0:
            return {**base, "allowed": False, "detail": "Moisture reading is out of range."}
        if critical is None or not math.isfinite(float(critical)):
            return {**base, "allowed": False, "detail": "Critical threshold is not configured."}
        below = float(value) < float(critical)
        return {
            **base,
            "allowed": below,
            "currently_below_critical": below,
            "detail": (
                "Moisture is strictly below the critical threshold."
                if below
                else "Moisture is at or above the critical threshold."
            ),
        }

    # ------------------------------------------------------------------
    # Command gate
    # ------------------------------------------------------------------
    def authorize_command(
        self, *, source: str, command: str, node_id: str
    ) -> tuple[bool, str | None, str | None]:
        """Gate ON commands after S-14 and before simulation dispatch."""
        if command == "off":
            return True, None, "OFF requests are stop requests."
        self.evaluate_drought()
        normalized_source = (source or "").strip().lower()
        is_manual = normalized_source in ("manual", "operator")
        with self.database.session() as session:
            mode_row = self._mode_row(session)
            kill = self._kill_row(session)
            drought = self._drought_row(session)
            mode = mode_row.mode if mode_row.mode in MODES else MODE_OBSERVE
            kill_active = bool(kill is not None and kill.commissioned and kill.active)
            kill_unknown = bool(kill is None or not kill.commissioned)
            drought_active = bool(drought.active)
        if kill_unknown:
            return (
                False,
                "KILL_SWITCH_STATE_UNKNOWN",
                "The software kill switch state is unknown; ON commands fail closed.",
            )
        if kill_active:
            return False, "KILL_SWITCH_ACTIVE", "The software kill switch is active."
        if mode == MODE_OBSERVE:
            return False, "OBSERVE_MODE_BLOCKS_ON", "OBSERVE mode does not permit ON commands."
        if is_manual and mode != MODE_MANUAL:
            return False, "MANUAL_MODE_REQUIRED", "Manual ON requests require MANUAL mode."
        if not is_manual and mode != MODE_AUTO:
            return False, "AUTO_MODE_REQUIRED", "Automatic ON commands require AUTO mode."
        if drought_active:
            eligibility = self.critical_eligibility(node_id)
            if not eligibility["allowed"]:
                return (
                    False,
                    DROUGHT_CRITICAL_ONLY_RESTRICTION,
                    eligibility.get("detail") or "Drought mode is critical-only.",
                )
        return True, None, None

    # ------------------------------------------------------------------
    # Kill switch
    # ------------------------------------------------------------------
    def activate_kill_switch(
        self, *, reason: str | None = None, actor: str | None = None, confirm: bool = False
    ) -> dict[str, Any]:
        if not confirm:
            raise ControlError(
                "Explicit confirmation is required to activate the kill switch.",
                "CONFIRMATION_REQUIRED",
                400,
            )
        with self._activation_lock:
            now = self.clock()
            with self._lock, self.database.session() as session:
                row = self._kill_row(session)
                if row is not None and row.commissioned and row.active:
                    already = True
                    event_id = row.event_id
                else:
                    already = False
                    event_id = f"ks-{uuid.uuid4().hex[:16]}"
                    if row is None:
                        row = KillSwitchState(
                            id=1,
                            active=True,
                            commissioned=True,
                            event_id=event_id,
                            activated_at=now,
                            trigger_source="operator",
                            activation_reason=(reason or "").strip()
                            or "Operator activated the software kill switch.",
                            stop_summary={},
                            all_confirmed=False,
                        )
                        session.add(row)
                    else:
                        row.commissioned = True
                        row.active = True
                        row.event_id = event_id
                        row.activated_at = now
                        row.released_at = None
                        row.trigger_source="operator"
                        row.activation_reason = (reason or "").strip() or (
                            "Operator activated the software kill switch."
                        )
                        row.release_reason = None
                        row.release_actor = None
                        row.stop_summary = {}
                        row.all_confirmed = False
                    session.add(
                        KillSwitchEvent(
                            id=f"kse-{uuid.uuid4().hex}",
                            event_id=event_id,
                            action="ACTIVATED",
                            at=now,
                            actor=(actor or "").strip() or None,
                            source="operator",
                            reason=row.activation_reason,
                            stop_results=[],
                            all_confirmed=False,
                        )
                    )
                    session.flush()
            if already:
                return {**self.status(), "already_active": True}

            # Latch is committed before any OFF request is attempted.
            stop_rows = self._fanout_off(event_id, now)
            all_confirmed = self._all_confirmed(stop_rows)
            summary = {
                "total": len(stop_rows),
                "confirmed": sum(1 for row in stop_rows if row["status"] == KILL_CONFIRMED),
                "unconfirmed": sum(
                    1 for row in stop_rows if row["status"] != KILL_CONFIRMED
                ),
                "results": stop_rows,
            }
            with self._lock, self.database.session() as session:
                row = self._kill_row(session)
                if row is not None and row.event_id == event_id:
                    row.all_confirmed = all_confirmed
                    row.stop_summary = summary
                event = session.scalars(
                    select(KillSwitchEvent).where(
                        KillSwitchEvent.event_id == event_id,
                        KillSwitchEvent.action == "ACTIVATED",
                    )
                ).first()
                if event is not None:
                    event.stop_results = stop_rows
                    event.all_confirmed = all_confirmed
            self._alert(
                ALERT_KILL_SWITCH_ACTIVE,
                SEVERITY_CRITICAL,
                "control:kill_switch:active",
                "Software kill switch is active",
                "The software kill switch is latched. All ON commands are blocked. "
                "OFF requests were sent to simulated pumps; this is not physical power "
                "disconnection.",
                {"event_id": event_id, "summary": summary},
                active=True,
            )
            if not all_confirmed:
                self._alert(
                    ALERT_KILL_SWITCH_STOP_UNCONFIRMED,
                    SEVERITY_CRITICAL,
                    "control:kill_switch:stop_unconfirmed",
                    "One or more simulated pump stops are unconfirmed",
                    "At least one OFF request is unconfirmed or the pump state is unknown. "
                    "Keep the kill switch active.",
                    {"event_id": event_id, "summary": summary},
                    active=True,
                )
            self._publish(
                "kill_switch_activated",
                {
                    "event_id": event_id,
                    "active": True,
                    "activated_at": _epoch(now),
                    "reason": reason,
                    "actor": actor,
                    "all_confirmed": all_confirmed,
                    "summary": summary,
                    "simulation_only": True,
                },
            )
            for item in stop_rows:
                self._publish("kill_switch_stop_update", {"event_id": event_id, **item})
            return self.status()

    def _fanout_off(self, event_id: str, now: datetime) -> list[dict[str, Any]]:
        sim = self._sim_status()
        pumps = sim.get("pumps") if isinstance(sim, dict) else None
        nodes = sorted(
            set(self.state.active_farm_ids)
            | (set(pumps) if isinstance(pumps, dict) else set())
        )
        results: list[dict[str, Any]] = []
        for node_id in nodes:
            request_id = f"{event_id}:{node_id}:pump"
            payload = None
            error = None
            if self.actuation is None:
                error = "Actuation service is unavailable."
            else:
                try:
                    payload = self.actuation.create_off_command(
                        node_id,
                        "pump",
                        request_id=request_id,
                        source="kill_switch",
                    )
                except Exception as exc:  # noqa: BLE001
                    LOG.exception("Kill-switch OFF request failed for %s", node_id)
                    error = f"{exc.__class__.__name__}: {exc}"
            cmd_id = payload.get("cmd_id") if isinstance(payload, Mapping) else None
            lifecycle = payload.get("lifecycle_status") if isinstance(payload, Mapping) else None
            pump = self._pump_state(node_id)
            pump_on = pump.get("pump_on") if isinstance(pump, dict) else None
            status_value = KILL_UNCONFIRMED
            detail = error
            if payload is None and error is None:
                detail = "OFF request was not created."
            elif lifecycle == "CANCELLED":
                detail = payload.get("failure_reason") or "OFF command was cancelled."
            elif isinstance(pump_on, bool):
                if pump_on is False:
                    status_value = KILL_CONFIRMED
                    detail = "Simulator reports pump is off."
                else:
                    status_value = KILL_UNCONFIRMED
                    detail = "Simulator reports pump is still on."
            elif lifecycle == "DONE":
                status_value = KILL_ACKNOWLEDGED
                detail = "OFF was acknowledged, but simulator pump state is unknown."
            elif isinstance(pump, dict):
                detail = "OFF dispatched, but pump state is unknown."
            else:
                detail = "OFF dispatched, but no simulator pump state is available."
            if status_value == KILL_UNCONFIRMED and error is not None:
                status_value = KILL_FAILED
            acknowledged_at = None
            if isinstance(payload, Mapping) and payload.get("last_ack_state") == "done":
                acknowledged_at = now
            confirmed_at = now if status_value == KILL_CONFIRMED else None
            self._upsert_stop_request(
                event_id=event_id,
                request_id=request_id,
                cmd_id=cmd_id,
                node_id=node_id,
                status_value=status_value,
                dispatched_at=now if cmd_id else None,
                acknowledged_at=acknowledged_at,
                confirmed_at=confirmed_at,
                detail=detail,
                pump_on_at_check=pump_on if isinstance(pump_on, bool) else None,
                now=now,
            )
            results.append(
                {
                    "node_id": node_id,
                    "actuator": "pump",
                    "cmd_id": cmd_id,
                    "request_id": request_id,
                    "status": status_value,
                    "detail": detail,
                    "pump_on_at_check": pump_on if isinstance(pump_on, bool) else None,
                }
            )
        return results

    def _upsert_stop_request(
        self,
        *,
        event_id: str,
        request_id: str,
        cmd_id: str | None,
        node_id: str,
        status_value: str,
        dispatched_at: datetime | None,
        acknowledged_at: datetime | None,
        confirmed_at: datetime | None,
        detail: str | None,
        pump_on_at_check: bool | None,
        now: datetime,
    ) -> None:
        with self._lock, self.database.session() as session:
            row = session.scalars(
                select(KillSwitchStopRequest).where(
                    KillSwitchStopRequest.event_id == event_id,
                    KillSwitchStopRequest.request_id == request_id,
                )
            ).first()
            if row is None:
                row = KillSwitchStopRequest(
                    event_id=event_id,
                    cmd_id=cmd_id,
                    node_id=node_id,
                    actuator="pump",
                    request_id=request_id,
                    status=status_value,
                    dispatched_at=dispatched_at,
                    acknowledged_at=acknowledged_at,
                    confirmed_at=confirmed_at,
                    detail=detail,
                    pump_on_at_check=pump_on_at_check,
                    updated_at=now,
                )
                session.add(row)
            else:
                row.cmd_id = cmd_id or row.cmd_id
                row.status = status_value
                row.dispatched_at = dispatched_at or row.dispatched_at
                row.acknowledged_at = acknowledged_at or row.acknowledged_at
                row.confirmed_at = confirmed_at or row.confirmed_at
                row.detail = detail
                row.pump_on_at_check = pump_on_at_check
                row.updated_at = now

    @staticmethod
    def _all_confirmed(stop_rows: list[dict[str, Any]]) -> bool:
        return all(item["status"] == KILL_CONFIRMED for item in stop_rows)

    def release_kill_switch(
        self, *, reason: str | None = None, actor: str | None = None, confirm: bool = False
    ) -> dict[str, Any]:
        if not confirm:
            raise ControlError(
                "Explicit confirmation is required to release the kill switch.",
                "CONFIRMATION_REQUIRED",
                400,
            )
        with self._activation_lock:
            now = self.clock()
            with self._lock, self.database.session() as session:
                row = self._kill_row(session)
                if row is None or not row.commissioned or not row.active:
                    return self.status()
                event_id = row.event_id
                stops = list(
                    session.scalars(
                        select(KillSwitchStopRequest).where(
                            KillSwitchStopRequest.event_id == event_id
                        )
                    )
                )
                unresolved = [item for item in stops if item.status != KILL_CONFIRMED]
                if unresolved or not row.all_confirmed:
                    raise ControlError(
                        "Release refused: one or more stop requests are unconfirmed.",
                        "KILL_SWITCH_RELEASE_UNSAFE",
                        409,
                    )
            # Verify current simulator pump states independently.
            sim = self._sim_status()
            pumps = sim.get("pumps") if isinstance(sim, dict) else None
            known_nodes = sorted(
                set(self.state.active_farm_ids)
                | (set(pumps) if isinstance(pumps, dict) else set())
            )
            for node_id in known_nodes:
                pump = self._pump_state(node_id)
                if not isinstance(pump, dict) or not isinstance(pump.get("pump_on"), bool):
                    raise ControlError(
                        f"Release refused: pump state for {node_id} is unknown.",
                        "KILL_SWITCH_RELEASE_UNSAFE",
                        409,
                    )
                if pump["pump_on"]:
                    raise ControlError(
                        f"Release refused: simulated pump for {node_id} is still ON.",
                        "KILL_SWITCH_RELEASE_UNSAFE",
                        409,
                    )
            with self._lock, self.database.session() as session:
                row = self._kill_row(session)
                if row is None or row.event_id != event_id or not row.active:
                    return self.status()
                row.active = False
                row.released_at = now
                row.release_reason = (reason or "").strip() or "Operator released the kill switch."
                row.release_actor = (actor or "").strip() or None
                session.add(
                    KillSwitchEvent(
                        id=f"kse-{uuid.uuid4().hex}",
                        event_id=event_id,
                        action="RELEASED",
                        at=now,
                        actor=row.release_actor,
                        source="operator",
                        reason=row.release_reason,
                        stop_results=[self._stop_payload(item) for item in stops],
                        all_confirmed=True,
                    )
                )
            self._resolve_alert("control:kill_switch:active")
            self._resolve_alert("control:kill_switch:stop_unconfirmed")
            self._publish(
                "kill_switch_released",
                {
                    "event_id": event_id,
                    "active": False,
                    "released_at": _epoch(now),
                    "reason": reason,
                    "actor": actor,
                    "simulation_only": True,
                },
            )
            return self.status()

    # ------------------------------------------------------------------
    # History
    # ------------------------------------------------------------------
    def history(self, limit: int = 100) -> dict[str, Any]:
        with self.database.session() as session:
            modes = list(
                session.scalars(
                    select(OperatingModeTransition)
                    .order_by(
                        OperatingModeTransition.changed_at.desc(),
                        OperatingModeTransition.id.desc(),
                    )
                    .limit(limit)
                )
            )
            droughts = list(
                session.scalars(
                    select(DroughtTransition)
                    .order_by(DroughtTransition.changed_at.desc(), DroughtTransition.id.desc())
                    .limit(limit)
                )
            )
            kills = list(
                session.scalars(
                    select(KillSwitchEvent)
                    .order_by(KillSwitchEvent.at.desc(), KillSwitchEvent.id.desc())
                    .limit(limit)
                )
            )
        return {
            "simulation_only": True,
            "mode_transitions": [
                {
                    "mode": row.mode,
                    "previous_mode": row.previous_mode,
                    "changed_at": _epoch(row.changed_at),
                    "reason": row.reason,
                    "actor": row.actor,
                    "source": row.source,
                    "event_id": row.event_id,
                }
                for row in modes
            ],
            "drought_transitions": [
                {
                    "active": bool(row.active),
                    "changed_at": _epoch(row.changed_at),
                    "reason": row.reason,
                    "source": row.source,
                    "actor": row.actor,
                    "evidence": dict(row.evidence or {}),
                    "reserve_escalation_status": row.reserve_escalation_status,
                    "effective_reserve_floor_l": row.effective_reserve_floor_l,
                    "event_id": row.event_id,
                }
                for row in droughts
            ],
            "kill_switch_events": [
                {
                    "id": row.id,
                    "event_id": row.event_id,
                    "action": row.action,
                    "at": _epoch(row.at),
                    "actor": row.actor,
                    "source": row.source,
                    "reason": row.reason,
                    "stop_results": list(row.stop_results or []),
                    "all_confirmed": bool(row.all_confirmed),
                }
                for row in kills
            ],
        }

    # ------------------------------------------------------------------
    # Alert/event helpers
    # ------------------------------------------------------------------
    def _apply_drought_alert(self, payload: Mapping[str, Any], event_id: str) -> None:
        self._alert(
            ALERT_DROUGHT_MODE_ACTIVATED,
            SEVERITY_WARNING,
            "control:drought:active",
            "Drought mode activated",
            str(payload.get("activation_reason") or "Drought mode is active."),
            {
                "event_id": event_id,
                "activation_source": payload.get("activation_source"),
                "evidence": payload.get("evidence"),
                "reserve_escalation_status": payload.get("reserve_escalation_status"),
                "normal_reserve_floor_l": payload.get("normal_reserve_floor_l"),
                "effective_reserve_floor_l": payload.get("effective_reserve_floor_l"),
                "critical_only": True,
            },
            active=True,
        )
        if payload.get("reserve_escalation_status") == RESERVE_CONFIGURATION_INCOMPLETE:
            self._alert(
                ALERT_DROUGHT_CONFIGURATION_INCOMPLETE,
                SEVERITY_CRITICAL,
                "control:drought:config_incomplete",
                "Drought reserve configuration is incomplete",
                "The active pack has no valid resource.drought_reserve_floor_l. "
                "The drought reserve floor was not raised. Only critical-only allocation "
                "is active.",
                {
                    "event_id": event_id,
                    "configured_drought_reserve_floor_l": payload.get(
                        "configured_drought_reserve_floor_l"
                    ),
                    "normal_reserve_floor_l": payload.get("normal_reserve_floor_l"),
                },
                active=True,
            )
        else:
            self._resolve_alert("control:drought:config_incomplete")

    def _alert(
        self,
        alert_type: str,
        severity: str,
        dedupe_key: str,
        title: str,
        description: str,
        evidence: Mapping[str, Any],
        *,
        active: bool,
    ) -> None:
        if self.alerts is None:
            return
        candidate = AlertCandidate(
            type=alert_type,
            severity=severity,
            dedupe_key=dedupe_key,
            title=title,
            description=description,
            suggested_action="Review the Control page and the persisted control history.",
            source=f"control.{alert_type}.v1",
            evidence=dict(evidence),
            provenance=str(self.provenance).lower(),
        )
        try:
            self.alerts.apply_condition(candidate, active=active)
        except Exception:  # noqa: BLE001
            LOG.exception("Control alert failed: %s", alert_type)

    def _resolve_alert(self, dedupe_key: str) -> None:
        if self.alerts is None:
            return
        candidate = AlertCandidate(
            type="control",
            severity=SEVERITY_WARNING,
            dedupe_key=dedupe_key,
            title="",
            description="",
            suggested_action="",
            source="control",
            provenance=str(self.provenance).lower(),
        )
        try:
            self.alerts.apply_condition(candidate, active=False)
        except Exception:  # noqa: BLE001
            LOG.exception("Control alert resolve failed: %s", dedupe_key)

    def _publish(self, event: str, data: Mapping[str, Any]) -> None:
        if self.events is None:
            return
        try:
            self.events.publish(event, dict(data))
        except Exception:  # noqa: BLE001
            LOG.exception("Control event publish failed: %s", event)
