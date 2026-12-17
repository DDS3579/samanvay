"""S-14 safety service: authoritative context, persistence and integration.

This layer owns:
- loading and validating safety thresholds from the active pack;
- building the authoritative safety context from S-08/S-09/S-12/S-13 data;
- the single lock that makes safety evaluation plus command reservation atomic;
- persisting every evaluation as an immutable audit record;
- creating/resolving safety alerts through the existing AlertService;
- broadcasting meaningful `safety_result` / `safety_alert` events.

It never publishes MQTT commands. The S-12 simulation transport remains the only
dispatch path.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Protocol

import yaml
from sqlalchemy import func, select

from backend.app.alert_rules import (
    ALERT_KILL_SWITCH_ACTIVE,
    ALERT_SAFETY_CONCURRENCY_LIMIT,
    ALERT_SAFETY_CONFIGURATION_INVALID,
    ALERT_SAFETY_DATA_INVALID,
    ALERT_SAFETY_MOISTURE_SATURATION,
    ALERT_SAFETY_NODE_UNAVAILABLE,
    ALERT_SAFETY_RESERVOIR_LOW,
    ALERT_SAFETY_RULE_TRIGGERED,
    ALERT_SAFETY_RUNTIME_CLAMPED,
    ALERT_SAFETY_SOAK_INTERVAL,
    SAFETY_ALERT_TYPES,
    SEVERITY_CRITICAL,
    SEVERITY_WARNING,
    AlertCandidate,
)
from backend.app.alert_service import alert_payload
from backend.app.calibration import FRESHNESS_THRESHOLD_S
from backend.app.config import REPO_ROOT
from backend.app.db import Database
from backend.app.engine import actuation as actuation_engine
from backend.app.engine import safety as engine
from backend.app.models import Alert, CommandRecord, SafetyEvaluation, utcnow
from backend.app.node_health import build_node_health
from backend.app.state import WorldState

LOG = logging.getLogger("samanvay.safety")

PACK_DIR = REPO_ROOT / "packs"
DEFAULT_PACK = "irrigation"

#: CommandRecord.source -> safety origin. Manual and agent have no API yet.
SOURCE_ORIGINS: dict[str, str] = {
    "automatic": "automatic",
    "s12_allocator": "automatic",
    "s12_simulation": "automatic",
    "manual": "manual",
    "operator": "manual",
    "agent": "agent",
    "kill_switch": "automatic",
}

SAFETY_ALERT_DEFS: dict[str, tuple[str, str]] = {
    # alert_type -> (severity, suggested action)
    ALERT_SAFETY_RESERVOIR_LOW: (
        SEVERITY_CRITICAL,
        "Inspect the reservoir level and the water supply. Irrigation is blocked by S1.",
    ),
    ALERT_SAFETY_RUNTIME_CLAMPED: (
        SEVERITY_WARNING,
        "Review the requested runtime. S2 reduced it to the allowed maximum.",
    ),
    ALERT_SAFETY_SOAK_INTERVAL: (
        SEVERITY_CRITICAL,
        "Wait for the minimum soak interval before another ON command.",
    ),
    ALERT_SAFETY_CONCURRENCY_LIMIT: (
        SEVERITY_CRITICAL,
        "Wait for another pump command to reach a terminal state. S4 limits concurrency.",
    ),
    ALERT_SAFETY_MOISTURE_SATURATION: (
        SEVERITY_CRITICAL,
        "Inspect the soil moisture reading. S5 blocks irrigation at or above saturation.",
    ),
    ALERT_SAFETY_DATA_INVALID: (
        SEVERITY_CRITICAL,
        "Inspect sensor calibration, quality, freshness and node error evidence.",
    ),
    ALERT_KILL_SWITCH_ACTIVE: (
        SEVERITY_CRITICAL,
        "The trusted safety state blocks ON commands. Do not start any pump.",
    ),
    ALERT_SAFETY_NODE_UNAVAILABLE: (
        SEVERITY_CRITICAL,
        "Check node connectivity, reserved status and recent contact evidence.",
    ),
    ALERT_SAFETY_CONFIGURATION_INVALID: (
        SEVERITY_CRITICAL,
        "Review the active pack safety configuration. ON commands fail closed.",
    ),
    ALERT_SAFETY_RULE_TRIGGERED: (
        SEVERITY_CRITICAL,
        "Review the safety rule that fired before any action.",
    ),
}

#: Rule ID -> possible alert types that evaluation can raise/resolve.
RULE_ALERTS: dict[str, tuple[str, ...]] = {
    "S1": (ALERT_SAFETY_RESERVOIR_LOW, ALERT_SAFETY_DATA_INVALID),
    "S2": (
        ALERT_SAFETY_RUNTIME_CLAMPED,
        ALERT_SAFETY_CONFIGURATION_INVALID,
        ALERT_SAFETY_RULE_TRIGGERED,
    ),
    "S3": (ALERT_SAFETY_SOAK_INTERVAL,),
    "S4": (ALERT_SAFETY_CONCURRENCY_LIMIT,),
    "S5": (ALERT_SAFETY_MOISTURE_SATURATION, ALERT_SAFETY_DATA_INVALID),
    "S6": (ALERT_SAFETY_DATA_INVALID,),
    "S7": (ALERT_KILL_SWITCH_ACTIVE,),
    "S8": (ALERT_SAFETY_NODE_UNAVAILABLE, ALERT_SAFETY_DATA_INVALID),
}

NODE_SAFETY_ALERTS: tuple[str, ...] = (
    ALERT_SAFETY_RESERVOIR_LOW,
    ALERT_SAFETY_RUNTIME_CLAMPED,
    ALERT_SAFETY_SOAK_INTERVAL,
    ALERT_SAFETY_CONCURRENCY_LIMIT,
    ALERT_SAFETY_MOISTURE_SATURATION,
    ALERT_SAFETY_DATA_INVALID,
    ALERT_KILL_SWITCH_ACTIVE,
    ALERT_SAFETY_NODE_UNAVAILABLE,
    ALERT_SAFETY_RULE_TRIGGERED,
)


class SafetyError(ValueError):
    def __init__(self, message: str, code: str = "SAFETY_ERROR") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class SafetyStateProvider(Protocol):
    """Trusted backend safety-state source. S-15 will add the operator switch."""

    def state(self) -> engine.KillSwitchContext: ...


class CommissioningProvider(Protocol):
    def no_prior_watering(self, node_id: str) -> tuple[bool, str | None]: ...


class SafetyContextProvider(Protocol):
    def build(self, request: engine.SafetyCommandRequest) -> engine.SafetyContext: ...


class SafetyGateway(Protocol):
    def authorize(self, request: engine.SafetyCommandRequest) -> engine.SafetyResult: ...


class EventSink(Protocol):
    def publish(self, event: str, data: Mapping[str, Any]) -> bool: ...


class AlertSink(Protocol):
    def apply_condition(self, candidate: AlertCandidate, *, active: bool = True): ...


class UnknownSafetyStateProvider:
    """Default fail-closed provider: no authoritative switch state exists yet."""

    def state(self) -> engine.KillSwitchContext:
        return engine.KillSwitchContext(
            state="unknown",
            source="no_authoritative_kill_switch_state",
        )


class StaticSafetyStateProvider:
    """Explicit backend state source for tests and bounded simulation fixtures."""

    def __init__(self, state: str, *, source: str = "explicit_static_state") -> None:
        self._state = state
        self._source = source

    def state(self) -> engine.KillSwitchContext:
        return engine.KillSwitchContext(state=self._state, source=self._source)


class NoCommissioningProvider:
    """Default: no trustworthy commissioning record exists."""

    def no_prior_watering(self, node_id: str) -> tuple[bool, str | None]:
        return False, None


class StaticCommissioningProvider:
    """Explicit commissioning record used by fixtures/tests."""

    def __init__(self, *, reference: str = "fixture-commissioning") -> None:
        self.reference = reference

    def no_prior_watering(self, node_id: str) -> tuple[bool, str | None]:
        return True, self.reference


class StaticSafetyContextProvider:
    """Fixture context provider. Never used by the production wiring."""

    def __init__(
        self,
        context: engine.SafetyContext
        | Callable[[engine.SafetyCommandRequest], engine.SafetyContext],
    ) -> None:
        self._context = context

    def build(self, request: engine.SafetyCommandRequest) -> engine.SafetyContext:
        if callable(self._context):
            return self._context(request)
        return self._context.model_copy(deep=True)


# ----------------------------------------------------------------------
# Pack configuration
# ----------------------------------------------------------------------

def _num(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def load_safety_config(pack: str = DEFAULT_PACK) -> engine.SafetyConfig:
    """Read and validate S-14 thresholds from `packs/<pack>.yaml`.

    Never raises. Invalid or missing values are recorded in `config_error` so
    the engine fails closed. No hardcoded fallback is silently used.
    """
    active = (pack or "").strip()
    path = PACK_DIR / f"{active}.yaml"
    errors: list[str] = []
    if not active:
        return engine.SafetyConfig(
            pack="",
            pack_version="unknown",
            config_error="No active pack is configured.",
        )
    if not path.is_file():
        return engine.SafetyConfig(
            pack=active,
            pack_version="unknown",
            source=f"packs/{active}.yaml",
            config_error=f"Pack file not found: {path.name}",
        )
    try:
        raw_bytes = path.read_bytes()
        data = yaml.safe_load(raw_bytes.decode("utf-8")) or {}
    except Exception as exc:  # noqa: BLE001 - broken pack must fail closed, not crash
        return engine.SafetyConfig(
            pack=active,
            pack_version="unknown",
            source=f"packs/{active}.yaml",
            config_error=f"Pack file could not be read: {exc}",
        )
    if not isinstance(data, Mapping):
        return engine.SafetyConfig(
            pack=active,
            pack_version="unknown",
            source=f"packs/{active}.yaml",
            config_error="Pack file is not a mapping.",
        )
    pack_version = "sha256:" + hashlib.sha256(raw_bytes).hexdigest()[:12]
    resource = data.get("resource") if isinstance(data.get("resource"), Mapping) else {}
    policy = data.get("policy") if isinstance(data.get("policy"), Mapping) else {}
    safety = policy.get("safety") if isinstance(policy.get("safety"), Mapping) else {}

    def section_float(mapping: Mapping[str, Any], key: str, label: str) -> float:
        number = _num(mapping.get(key))
        if number is None:
            errors.append(f"{label} is missing or not numeric.")
            return math.nan
        return number

    min_level = section_float(resource, "min_level_pct", "resource.min_level_pct")
    soak = section_float(safety, "soak_min", "policy.safety.soak_min")
    saturation = section_float(safety, "saturation_pct", "policy.safety.saturation_pct")
    max_cmd = section_float(
        safety, "max_command_duration_s", "policy.safety.max_command_duration_s"
    )
    raw_concurrent = safety.get("max_concurrent", policy.get("max_concurrent"))
    if isinstance(raw_concurrent, bool) or not isinstance(raw_concurrent, int):
        # Accept a float that is a whole number only; reject 2.5 and text.
        number = _num(raw_concurrent)
        if number is None or not float(number).is_integer():
            errors.append("policy.safety.max_concurrent is missing or not an integer.")
            concurrent = 0
        else:
            concurrent = int(number)
    else:
        concurrent = raw_concurrent

    actuators: dict[str, engine.ActuatorLimit] = {}
    raw_actuators = data.get("actuators")
    if not isinstance(raw_actuators, list):
        errors.append("actuators list is missing.")
        raw_actuators = []
    for index, entry in enumerate(raw_actuators):
        if not isinstance(entry, Mapping):
            errors.append(f"actuators[{index}] is not a mapping.")
            continue
        node_id = str(entry.get("node") or entry.get("node_id") or "").strip()
        actuator_id = str(entry.get("id") or "").strip()
        max_on = _num(entry.get("max_on_s", entry.get("max_run_s")))
        if not node_id or not actuator_id:
            errors.append(f"actuators[{index}] is missing node or id.")
            continue
        if max_on is None or max_on <= 0.0:
            errors.append(f"actuators[{index}] ({node_id}) max_on_s is missing or not positive.")
            continue
        if node_id in actuators:
            errors.append(f"actuators has duplicate node configuration for {node_id}.")
            continue
        actuators[node_id] = engine.ActuatorLimit(
            node_id=node_id, actuator_id=actuator_id, max_on_s=max_on
        )

    # Keep defaults only as placeholder numbers; config_error forces BLOCK.
    return engine.SafetyConfig(
        pack=active,
        pack_version=pack_version,
        source=f"packs/{active}.yaml",
        min_level_pct=min_level if math.isfinite(min_level) else 0.0,
        soak_min=soak if math.isfinite(soak) else 0.0,
        max_concurrent=concurrent,
        saturation_pct=saturation if math.isfinite(saturation) else 0.0,
        max_command_duration_s=max_cmd if math.isfinite(max_cmd) else 0.0,
        protocol_max_duration_s=engine.PROTOCOL_MAX_DURATION_S,
        actuators=actuators,
        config_error="; ".join(errors) if errors else None,
    )


# ----------------------------------------------------------------------
# Authoritative context
# ----------------------------------------------------------------------

def _epoch(value: datetime | None) -> float | None:
    if value is None:
        return None
    return float(value.replace(tzinfo=UTC).timestamp())


def _naive(epoch: float) -> datetime:
    return datetime.fromtimestamp(epoch, UTC).replace(tzinfo=None)


def provenance_from_hardware(hardware: str | None) -> str:
    value = (hardware or "").strip().lower()
    if value in ("sim", "simulated", "simulator"):
        return "SIMULATED"
    if value in ("real", "hardware", "physical"):
        return "PHYSICAL"
    if value == "mixed":
        return "MIXED"
    return "UNKNOWN"


def _measurement_from_snapshot(
    metric: Any, *, now_epoch: float, threshold: float, provenance: str
) -> engine.MeasurementContext:
    """Convert one S-08 snapshot metric into safety evidence.

    Only records the calibrated value; raw ADC/distance is never promoted to a
    calibrated value. Freshness is recomputed from the original stored quality
    and the current evaluation clock.
    """
    calibrated = bool(metric.calibrated)
    value = metric.calibrated_value if calibrated else None
    received_at = metric.received_at
    age = None if received_at is None else max(0.0, now_epoch - float(received_at))
    quality = metric.quality
    original = quality
    if quality == "stale":
        original = "valid" if calibrated else "uncalibrated"
    if original in ("valid", "uncalibrated"):
        quality = "stale" if (age is None or age > threshold) else original
    return engine.MeasurementContext(
        metric=metric.metric,
        value=float(value) if value is not None else None,
        raw=metric.raw,
        raw_unit=metric.raw_unit,
        unit=metric.calibrated_unit or metric.unit if calibrated else metric.unit,
        calibrated=calibrated,
        quality=quality,
        original_quality=original,
        received_at=float(received_at) if received_at is not None else None,
        age_seconds=round(age, 3) if age is not None else None,
        calibration_id=metric.calibration_id,
        calibration_version=metric.calibration_version,
        provenance=provenance,
    )


class BackendSafetyContextProvider:
    """Build S-14 context from the live S-08/S-09/S-12/S-13 backend state."""

    def __init__(
        self,
        database: Database,
        state: WorldState,
        *,
        clock: Callable[[], datetime] = utcnow,
        safety_state: SafetyStateProvider | None = None,
        commissioning: CommissioningProvider | None = None,
        provenance: str = "UNKNOWN",
    ) -> None:
        self.database = database
        self.state = state
        self.clock = clock
        self.safety_state = safety_state or UnknownSafetyStateProvider()
        self.commissioning = commissioning or NoCommissioningProvider()
        self.provenance = provenance

    def build(self, request: engine.SafetyCommandRequest) -> engine.SafetyContext:
        now_dt = self.clock()
        now = _epoch(now_dt) or 0.0
        snapshot = self.state.snapshot()
        threshold = FRESHNESS_THRESHOLD_S
        views = {
            view.node_id: view
            for view in build_node_health(
                snapshot, now_epoch=now, provenance=self.provenance
            )
        }

        nodes: dict[str, engine.NodeSafetyContext] = {}
        for node in [*snapshot.farms, *( [snapshot.reservoir] if snapshot.reservoir else [] )]:
            view = views.get(node.node_id)
            nodes[node.node_id] = engine.NodeSafetyContext(
                node_id=node.node_id,
                node_type=node.node_type,
                configured=True,
                deployment_status=node.deployment_status,
                connection_state=node.connection_state,
                last_contact_at=(
                    float(view.last_contact_at)
                    if view is not None and view.last_contact_at is not None
                    else (float(node.last_seen) if node.last_seen is not None else None)
                ),
                last_status_at=(
                    float(view.last_status_at)
                    if view is not None and view.last_status_at is not None
                    else (
                        float(node.last_status_seen)
                        if node.last_status_seen is not None
                        else None
                    )
                ),
                last_telemetry_at=(
                    float(view.last_telemetry_at)
                    if view is not None and view.last_telemetry_at is not None
                    else (
                        float(node.last_telemetry_seen)
                        if node.last_telemetry_seen is not None
                        else None
                    )
                ),
            )

        reservoir_measurement = None
        if snapshot.reservoir is not None:
            metric = next(
                (item for item in snapshot.reservoir.metrics if item.metric == "dist_cm"),
                None,
            )
            if metric is not None:
                reservoir_measurement = _measurement_from_snapshot(
                    metric, now_epoch=now, threshold=threshold, provenance=self.provenance
                )

        moisture_measurement = None
        farm = next((item for item in snapshot.farms if item.node_id == request.node_id), None)
        if farm is not None:
            metric = next(
                (item for item in farm.metrics if item.metric == "soil_raw"), None
            )
            if metric is not None:
                moisture_measurement = _measurement_from_snapshot(
                    metric, now_epoch=now, threshold=threshold, provenance=self.provenance
                )

        # S-12 completed actuator runtime evidence. S-13 does not persist a
        # per-command pumped volume, so this is not metered delivery evidence.
        watering = engine.WateringEvidence()
        try:
            with self.database.session() as session:
                row = session.scalars(
                    select(CommandRecord)
                    .where(
                        CommandRecord.node_id == request.node_id,
                        CommandRecord.actuator == "pump",
                        CommandRecord.command == "on",
                        CommandRecord.state == "done",
                    )
                    .order_by(CommandRecord.updated.desc(), CommandRecord.ts.desc())
                    .limit(1)
                ).first()
                completed_at = None
                if row is not None:
                    completed = row.completed_at or row.last_ack_at or row.updated
                    completed_at = _epoch(completed)
                commissioned, reference = self.commissioning.no_prior_watering(
                    request.node_id
                )
            if completed_at is not None:
                watering = engine.WateringEvidence(
                    history_known=True,
                    last_completed_at=completed_at,
                    command_id=row.cmd_id if row is not None else None,
                    evidence_source="completed_actuator_runtime",
                    evidence_note=(
                        "S-12 simulated command done acknowledgement is completed "
                        "actuator runtime evidence. S-13 does not persist per-command "
                        "pumped volume, so this is not independently metered water "
                        "delivery."
                        if row is not None and row.provenance == "simulation"
                        else "Completed actuator runtime acknowledgement. No metered "
                        "delivered volume is available in this deployment."
                    ),
                    commissioned_no_prior_watering=commissioned,
                    commissioning_reference=reference,
                )
            elif commissioned:
                watering = engine.WateringEvidence(
                    history_known=True,
                    commissioned_no_prior_watering=True,
                    commissioning_reference=reference,
                    evidence_source="commissioning_record",
                    evidence_note="Explicit commissioning record says no prior watering exists.",
                )
            else:
                watering = engine.WateringEvidence(
                    history_known=True,
                    evidence_source="unavailable",
                    evidence_note="No completed watering evidence or commissioning record exists.",
                )
        except Exception as exc:  # noqa: BLE001 - fail closed on history error
            LOG.exception("Safety watering history query failed")
            watering = engine.WateringEvidence(
                history_known=False,
                evidence_note=f"history query failed: {exc.__class__.__name__}",
            )

        concurrency = engine.ConcurrencyContext()
        try:
            with self.database.session() as session:
                rows = list(
                    session.scalars(
                        select(CommandRecord).where(
                            CommandRecord.command == "on",
                            CommandRecord.actuator == "pump",
                            CommandRecord.safety_outcome.in_(("ALLOW", "CLAMP")),
                            CommandRecord.lifecycle_status.in_(
                                sorted(actuation_engine.IN_FLIGHT_STATUSES)
                            ),
                        )
                    )
                )
            active_rows = []
            reserved_rows = []
            for row in rows:
                if request.command_id is not None and row.cmd_id == request.command_id:
                    continue
                if row.lifecycle_status == actuation_engine.STARTED:
                    active_rows.append(row)
                else:
                    reserved_rows.append(row)
            unknown: list[str] = []
            for row in [*active_rows, *reserved_rows]:
                node = nodes.get(row.node_id)
                if node is None or node.connection_state != "online":
                    unknown.append(f"{row.node_id}/{row.actuator}")
            concurrency = engine.ConcurrencyContext(
                active_pump_count=len(active_rows),
                reserved_pump_count=len(reserved_rows),
                active_actuator_ids=[f"{row.node_id}/{row.actuator}" for row in active_rows],
                reserved_actuator_ids=[
                    f"{row.node_id}/{row.actuator}" for row in reserved_rows
                ],
                pump_state_unknown=bool(unknown),
                unknown_actuator_ids=unknown,
            )
        except Exception as exc:  # noqa: BLE001 - fail closed on concurrency evidence error
            LOG.exception("Safety concurrency context query failed")
            concurrency = engine.ConcurrencyContext(
                pump_state_unknown=True,
                unknown_actuator_ids=[f"query_failed:{exc.__class__.__name__}"],
            )

        try:
            kill_switch = self.safety_state.state()
        except Exception as exc:  # noqa: BLE001 - never default to OFF
            LOG.exception("Safety kill-switch state provider failed")
            kill_switch = engine.KillSwitchContext(
                state="unknown", source=f"provider_error:{exc.__class__.__name__}"
            )

        return engine.SafetyContext(
            evaluated_at=now,
            provenance=self.provenance,
            nodes=nodes,
            reservoir=reservoir_measurement,
            moisture=moisture_measurement,
            watering=watering,
            concurrency=concurrency,
            kill_switch=kill_switch,
            freshness_threshold_s=threshold,
        )


# ----------------------------------------------------------------------
# Service
# ----------------------------------------------------------------------

class SafetyService:
    """Single safety gateway + audit store. No dispatch, no MQTT client."""

    def __init__(
        self,
        database: Database,
        state: WorldState,
        *,
        alerts: AlertSink | None = None,
        events: EventSink | None = None,
        clock: Callable[[], datetime] = utcnow,
        config_loader: Callable[[str], engine.SafetyConfig] | None = None,
        context_provider: SafetyContextProvider | None = None,
        safety_state: SafetyStateProvider | None = None,
        commissioning: CommissioningProvider | None = None,
        provenance: str | None = None,
    ) -> None:
        self.database = database
        self.state = state
        self.alerts = alerts
        self.events = events
        self.clock = clock
        self.config_loader = config_loader or load_safety_config
        self.provenance = provenance or "UNKNOWN"
        self.context_provider = context_provider or BackendSafetyContextProvider(
            database,
            state,
            clock=clock,
            safety_state=safety_state,
            commissioning=commissioning,
            provenance=self.provenance,
        )
        self._lock = threading.RLock()
        self._active_alert_sigs: dict[str, str] = {}
        self._last_result_signature: str | None = None

    # ------------------------------------------------------------------
    # Configuration and status
    # ------------------------------------------------------------------
    def configuration(self) -> engine.SafetyConfig:
        try:
            return self.config_loader(self.state.pack or DEFAULT_PACK)
        except Exception as exc:  # noqa: BLE001 - fail closed
            LOG.exception("Safety configuration loader failed")
            return engine.SafetyConfig(
                pack=self.state.pack or "",
                pack_version="unknown",
                config_error=f"loader failed: {exc.__class__.__name__}",
            )

    def _kill_switch_state(self) -> engine.KillSwitchContext:
        provider = self.context_provider
        safety_state = getattr(provider, "safety_state", None)
        if safety_state is None:
            return engine.KillSwitchContext(
                state="unknown", source="context_provider_has_no_state_source"
            )
        try:
            return safety_state.state()
        except Exception as exc:  # noqa: BLE001
            LOG.exception("Safety kill-switch state lookup failed")
            return engine.KillSwitchContext(
                state="unknown", source=f"provider_error:{exc.__class__.__name__}"
            )

    def status(self) -> dict[str, Any]:
        config = self.configuration()
        errors = engine.config_errors(config)
        kill_switch = self._kill_switch_state()
        with self.database.session() as session:
            rows = session.execute(
                select(SafetyEvaluation.outcome, func.count()).group_by(
                    SafetyEvaluation.outcome
                )
            ).all()
            total = session.scalar(select(func.count()).select_from(SafetyEvaluation)) or 0
            alert_counts = session.execute(
                select(Alert.type, func.count())
                .where(
                    Alert.status.in_(("active", "acknowledged")),
                    Alert.type.in_(
                        (*SAFETY_ALERT_TYPES, ALERT_KILL_SWITCH_ACTIVE, ALERT_SAFETY_RULE_TRIGGERED)
                    ),
                )
                .group_by(Alert.type)
            ).all()
        counts = {"ALLOW": 0, "CLAMP": 0, "BLOCK": 0}
        for outcome, count in rows:
            counts[outcome] = int(count)
        return {
            "available": True,
            "safety_engine_version": engine.SAFETY_ENGINE_VERSION,
            "provenance": self.provenance,
            "pack": config.pack,
            "pack_version": config.pack_version,
            "configuration_valid": not errors,
            "configuration_errors": errors,
            "configuration": {
                "pack": config.pack,
                "pack_version": config.pack_version,
                "source": config.source,
                "min_level_pct": config.min_level_pct,
                "soak_min": config.soak_min,
                "max_concurrent": config.max_concurrent,
                "saturation_pct": config.saturation_pct,
                "max_command_duration_s": config.max_command_duration_s,
                "protocol_max_duration_s": config.protocol_max_duration_s,
                "actuators": [
                    item.model_dump() for item in config.actuators.values()
                ],
            },
            "kill_switch": {
                "state": kill_switch.state,
                "source": kill_switch.source,
                "authoritative": kill_switch.state in ("on", "off"),
            },
            "counts": {
                "total": int(total),
                "allow": counts["ALLOW"],
                "clamp": counts["CLAMP"],
                "block": counts["BLOCK"],
            },
            "open_safety_alerts": {str(key): int(count) for key, count in alert_counts},
            "safety_alert_types": [
                *SAFETY_ALERT_TYPES,
                ALERT_KILL_SWITCH_ACTIVE,
                ALERT_SAFETY_RULE_TRIGGERED,
            ],
            "deferred_to_s15": [
                "physical_kill_switch",
            ],
        }

    # ------------------------------------------------------------------
    # Evaluation + atomic reservation
    # ------------------------------------------------------------------
    def authorize(self, request: engine.SafetyCommandRequest) -> engine.SafetyResult:
        """Evaluate one command, persist it and reserve/link its command row.

        The lock covers context retrieval, rule evaluation, audit insert and
        command-row link, so two concurrent requests cannot both pass based on
        the same stale concurrency count.
        """
        with self._lock:
            try:
                return self._authorize_locked(request)
            except Exception as exc:  # noqa: BLE001 - fail closed, never allow on error
                LOG.exception("Safety evaluation failed; failing closed")
                config = self.configuration()
                context = engine.SafetyContext(
                    evaluated_at=_epoch(self.clock()) or 0.0,
                    provenance=self.provenance,
                    context_error=f"evaluation_error:{exc.__class__.__name__}",
                    kill_switch=engine.KillSwitchContext(
                        state="unknown", source="evaluation_error"
                    ),
                )
                result = engine.evaluate(
                    request, context, config, evaluation_id=f"safe-{uuid.uuid4().hex}"
                )
                # If even the engine failed, build a conservative result.
                if result.outcome != engine.OUTCOME_BLOCK:
                    result = self._forced_block_result(request, context, config)
                self._persist_and_alert(request, result, None)
                return result

    def evaluate(self, request: engine.SafetyCommandRequest) -> engine.SafetyResult:
        """Alias for authorize (preview callers have no command_id)."""
        return self.authorize(request)

    def _authorize_locked(self, request: engine.SafetyCommandRequest) -> engine.SafetyResult:
        config = self.configuration()
        # Preserve the original requested runtime across reevaluations.
        previous_id: str | None = None
        if request.command_id is not None:
            with self.database.session() as session:
                previous = session.scalars(
                    select(SafetyEvaluation)
                    .where(SafetyEvaluation.cmd_id == request.command_id)
                    .order_by(SafetyEvaluation.created_at.desc(), SafetyEvaluation.id.desc())
                    .limit(1)
                ).first()
                if previous is not None:
                    previous_id = previous.id
                    if (
                        request.command == "on"
                        and previous.requested_duration_s is not None
                    ):
                        request = request.model_copy(
                            update={
                                "requested_duration_s": float(previous.requested_duration_s)
                            }
                        )
        try:
            context = self.context_provider.build(request)
        except Exception as exc:  # noqa: BLE001 - fail closed on missing context
            LOG.exception("Safety context retrieval failed")
            context = engine.SafetyContext(
                evaluated_at=_epoch(self.clock()) or 0.0,
                provenance=self.provenance,
                context_error=f"context_unavailable:{exc.__class__.__name__}",
            )
        evaluation_id = f"safe-{uuid.uuid4().hex}"
        result = engine.evaluate(request, context, config, evaluation_id=evaluation_id)
        self._persist_and_alert(request, result, previous_id)
        return result

    def _forced_block_result(
        self,
        request: engine.SafetyCommandRequest,
        context: engine.SafetyContext,
        config: engine.SafetyConfig,
    ) -> engine.SafetyResult:
        rules = [
            engine.RuleResult(
                rule_id=rule_id,
                rule_name=engine.RULE_NAMES[rule_id],
                status=engine.RULE_UNKNOWN,
                reason_codes=["SAFETY_EVALUATION_ERROR"],
                evidence={"context_error": context.context_error},
            )
            for rule_id in engine.RULE_IDS
        ]
        failed = list(engine.RULE_IDS)
        return engine.SafetyResult(
            evaluation_id=f"safe-{uuid.uuid4().hex}",
            command_id=request.command_id,
            command_origin=request.origin,
            node_id=request.node_id,
            actuator=request.actuator,
            command=request.command,
            requested_duration_s=(
                float(request.requested_duration_s)
                if request.requested_duration_s is not None
                else None
            ),
            approved_duration_s=None,
            outcome=engine.OUTCOME_BLOCK,
            rule_results=rules,
            failed_rule_ids=failed,
            warnings=["SAFETY_EVALUATION_ERROR"],
            reason_codes=["SAFETY_EVALUATION_ERROR"],
            evidence_snapshot={
                "request": request.model_dump(mode="json"),
                "context": context.model_dump(mode="json"),
                "config": config.model_dump(mode="json"),
            },
            pack_id=config.pack,
            configuration_version=config.pack_version,
            pack_version=config.pack_version,
            evaluated_at=float(context.evaluated_at),
            provenance=context.provenance,
            simulation_only=str(context.provenance).upper() != "PHYSICAL",
        )

    def _persist_and_alert(
        self,
        request: engine.SafetyCommandRequest,
        result: engine.SafetyResult,
        previous_evaluation_id: str | None,
    ) -> None:
        now = self.clock()
        evaluated_dt = _naive(float(result.evaluated_at))
        command_row: CommandRecord | None = None
        with self.database.session() as session:
            session.add(
                SafetyEvaluation(
                    id=result.evaluation_id,
                    cmd_id=request.command_id,
                    node_id=result.node_id,
                    actuator=result.actuator,
                    origin=result.command_origin,
                    command=result.command,
                    requested_duration_s=result.requested_duration_s,
                    approved_duration_s=result.approved_duration_s,
                    outcome=result.outcome,
                    failed_rule_ids=list(result.failed_rule_ids),
                    warnings=list(result.warnings),
                    reason_codes=list(result.reason_codes),
                    rule_results=[rule.model_dump(mode="json") for rule in result.rule_results],
                    evidence_snapshot=dict(result.evidence_snapshot),
                    pack_id=result.pack_id,
                    configuration_version=result.configuration_version,
                    pack_version=result.pack_version,
                    safety_engine_version=result.safety_engine_version,
                    evaluated_at=evaluated_dt,
                    provenance=result.provenance,
                    dispatch_outcome=(
                        "BLOCKED"
                        if result.outcome == engine.OUTCOME_BLOCK
                        else ("AUTHORIZED" if request.command == "on" else "PENDING")
                    ),
                    previous_evaluation_id=previous_evaluation_id,
                    created_at=now,
                )
            )
            if request.command_id is not None:
                command_row = session.get(CommandRecord, request.command_id)
                if command_row is not None:
                    command_row.safety_evaluation_id = result.evaluation_id
                    command_row.safety_outcome = result.outcome
                    command_row.updated = now
                    if (
                        result.outcome in (engine.OUTCOME_ALLOW, engine.OUTCOME_CLAMP)
                        and result.command == "on"
                        and result.approved_duration_s is not None
                    ):
                        approved = int(result.approved_duration_s)
                        command_row.duration_s = approved
                        try:
                            payload = json.loads(command_row.payload or "{}")
                        except Exception:  # noqa: BLE001
                            payload = {}
                        payload.update(
                            {
                                "v": 1,
                                "cmd_id": command_row.cmd_id,
                                "node_id": command_row.node_id,
                                "actuator": command_row.actuator,
                                "command": command_row.command,
                                "duration_s": approved,
                            }
                        )
                        # Validate the updated payload against contract v1.0.
                        from backend.app.schemas import CommandMessage

                        wire = CommandMessage.model_validate(payload).model_dump()
                        command_row.payload = json.dumps(
                            wire, sort_keys=True, separators=(",", ":")
                        )
                    session.flush()
        self._apply_alerts(result)
        self._publish_result(result)

    def mark_dispatch(self, evaluation_id: str, outcome: str) -> None:
        """Record the dispatch outcome on an existing evaluation record."""
        with self._lock, self.database.session() as session:
            row = session.get(SafetyEvaluation, evaluation_id)
            if row is None:
                return
            row.dispatch_outcome = outcome
            session.flush()

    # ------------------------------------------------------------------
    # Alerts and broadcast
    # ------------------------------------------------------------------
    def _alert_candidate(
        self,
        alert_type: str,
        *,
        node_id: str | None,
        rule_id: str | None,
        result: engine.SafetyResult,
        title: str,
        description: str,
        evidence: Mapping[str, Any],
    ) -> AlertCandidate:
        severity, action = SAFETY_ALERT_DEFS[alert_type]
        dedupe_node = node_id or "global"
        return AlertCandidate(
            type=alert_type,
            severity=severity,
            dedupe_key=f"safety:{alert_type}:{dedupe_node}",
            node_id=node_id,
            title=title,
            description=description,
            suggested_action=action,
            source=f"rule.safety.{rule_id.lower() if rule_id else 'config'}.v1",
            evidence={
                "rule_id": rule_id,
                "command_id": result.command_id,
                "evaluation_id": result.evaluation_id,
                "node_id": result.node_id,
                "actuator": result.actuator,
                "outcome": result.outcome,
                "reason_codes": list(result.reason_codes),
                "warnings": list(result.warnings),
                "failed_rule_ids": list(result.failed_rule_ids),
                "provenance": result.provenance,
                **dict(evidence),
            },
            provenance=str(result.provenance).lower(),
        )

    def _apply_alerts(self, result: engine.SafetyResult) -> None:
        if self.alerts is None:
            return
        triggered: dict[str, AlertCandidate] = {}
        if result.outcome == engine.OUTCOME_BLOCK:
            config_failed = any(
                "SAFETY_CONFIGURATION_INVALID" in rule.reason_codes
                or "ACTUATOR_CONFIG_INVALID" in rule.reason_codes
                for rule in result.rule_results
            )
            if config_failed:
                alert_type = ALERT_SAFETY_CONFIGURATION_INVALID
                candidate = self._alert_candidate(
                    alert_type,
                    node_id=None,
                    rule_id=None,
                    result=result,
                    title="Safety configuration is invalid",
                    description=(
                        "Safety thresholds or actuator limits in the active pack are missing "
                        "or invalid. All ON commands fail closed."
                    ),
                    evidence={},
                )
                triggered[candidate.dedupe_key] = candidate
            for rule in result.rule_results:
                if rule.status not in (engine.RULE_BLOCK, engine.RULE_UNKNOWN):
                    continue
                if rule.rule_id == "S2":
                    rule_alerts: list[str] = []
                    if any(
                        code in ("ACTUATOR_CONFIG_INVALID", "SAFETY_CONFIGURATION_INVALID")
                        for code in rule.reason_codes
                    ):
                        continue  # config alert already emitted
                    rule_alerts.append(ALERT_SAFETY_RULE_TRIGGERED)
                else:
                    rule_alerts = list(RULE_ALERTS.get(rule.rule_id, ()))
                for alert_type in rule_alerts:
                    if (
                        alert_type == ALERT_SAFETY_DATA_INVALID
                        and rule.rule_id == "S1"
                        and "RESERVOIR_BELOW_MINIMUM" in rule.reason_codes
                    ):
                        continue
                    if (
                        alert_type == ALERT_SAFETY_DATA_INVALID
                        and rule.rule_id == "S5"
                        and "MOISTURE_AT_OR_ABOVE_SATURATION" in rule.reason_codes
                    ):
                        continue
                    if alert_type == ALERT_SAFETY_RESERVOIR_LOW and not (
                        "RESERVOIR_BELOW_MINIMUM" in rule.reason_codes
                        or "RESERVOIR_LEVEL_UNKNOWN" in rule.reason_codes
                        or "RESERVOIR_LEVEL_UNCALIBRATED" in rule.reason_codes
                        or "RESERVOIR_DATA_STALE" in rule.reason_codes
                    ):
                        continue
                    if (
                        alert_type == ALERT_SAFETY_MOISTURE_SATURATION
                        and rule.rule_id == "S5"
                        and "MOISTURE_AT_OR_ABOVE_SATURATION" not in rule.reason_codes
                    ):
                        continue
                    if alert_type == ALERT_SAFETY_SOAK_INTERVAL and not (
                        "SOAK_INTERVAL_ACTIVE" in rule.reason_codes
                        or "WATERING_HISTORY_UNKNOWN" in rule.reason_codes
                        or "INVALID_WATERING_TIMESTAMP" in rule.reason_codes
                    ):
                        continue
                    if alert_type == ALERT_SAFETY_CONCURRENCY_LIMIT and not (
                        "MAX_CONCURRENT_PUMPS_REACHED" in rule.reason_codes
                        or "PUMP_STATE_UNKNOWN" in rule.reason_codes
                    ):
                        continue
                    if alert_type == ALERT_KILL_SWITCH_ACTIVE and not (
                        "KILL_SWITCH_ACTIVE" in rule.reason_codes
                        or "KILL_SWITCH_STATE_UNKNOWN" in rule.reason_codes
                    ):
                        continue
                    if alert_type == ALERT_SAFETY_NODE_UNAVAILABLE and rule.rule_id == "S8":
                        pass
                    candidate = self._alert_candidate(
                        alert_type,
                        node_id=result.node_id,
                        rule_id=rule.rule_id,
                        result=result,
                        title=f"Safety rule {rule.rule_id} blocked a command for {result.node_id}",
                        description=(
                            f"{rule.rule_name} blocked a proposed {result.command.upper()} "
                            f"command for {result.node_id}. Reasons: "
                            f"{', '.join(rule.reason_codes)}."
                        ),
                        evidence={"rule_evidence": rule.evidence},
                    )
                    triggered[candidate.dedupe_key] = candidate
        elif result.outcome == engine.OUTCOME_CLAMP and result.command == "on":
            candidate = self._alert_candidate(
                ALERT_SAFETY_RUNTIME_CLAMPED,
                node_id=result.node_id,
                rule_id="S2",
                result=result,
                title=f"Runtime clamped for {result.node_id}",
                description=(
                    f"Requested runtime {result.requested_duration_s} s was reduced to "
                    f"{result.approved_duration_s} s by S2."
                ),
                evidence={
                    "requested_duration_s": result.requested_duration_s,
                    "approved_duration_s": result.approved_duration_s,
                },
            )
            triggered[candidate.dedupe_key] = candidate

        if result.command == "on" and result.outcome == engine.OUTCOME_BLOCK:
            active_keys = set(triggered)
            for key in list(self._active_alert_sigs):
                if key not in active_keys:
                    self._resolve_alert_key(key, result, triggered)
        elif result.command == "on" and result.outcome in (
            engine.OUTCOME_ALLOW,
            engine.OUTCOME_CLAMP,
        ):
            for alert_type in NODE_SAFETY_ALERTS:
                key = f"safety:{alert_type}:{result.node_id}"
                if key not in triggered:
                    self._resolve_alert_key(key, result, triggered)
            # A valid config clears the global configuration alert.
            global_key = f"safety:{ALERT_SAFETY_CONFIGURATION_INVALID}:global"
            if global_key not in triggered:
                self._resolve_alert_key(global_key, result, triggered)

        for key, candidate in triggered.items():
            signature = hashlib.sha256(
                json.dumps(
                    {
                        "type": candidate.type,
                        "severity": candidate.severity,
                        "title": candidate.title,
                        "description": candidate.description,
                        "reason_codes": candidate.evidence.get("reason_codes"),
                        "failed_rule_ids": candidate.evidence.get("failed_rule_ids"),
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest()
            if self._active_alert_sigs.get(key) == signature:
                continue  # unchanged unresolved condition; no duplicate alert/event
            self._active_alert_sigs[key] = signature
            try:
                record = self.alerts.apply_condition(candidate, active=True)
            except Exception:  # noqa: BLE001 - alerting must not break evaluation
                LOG.exception("Safety alert could not be stored for %s", key)
                continue
            if record is not None:
                self._publish("safety_alert", alert_payload(record))

    def _resolve_alert_key(
        self,
        key: str,
        result: engine.SafetyResult,
        triggered: Mapping[str, AlertCandidate],
    ) -> None:
        if key in triggered:
            return
        # Avoid repeated resolve calls when we know nothing was active.
        if key not in self._active_alert_sigs:
            return
        self._active_alert_sigs.pop(key, None)
        alert_type = key.split(":")[1] if key.count(":") >= 2 else ALERT_SAFETY_RULE_TRIGGERED
        severity, action = SAFETY_ALERT_DEFS.get(
            alert_type, (SEVERITY_WARNING, "Review the safety condition.")
        )
        dummy = AlertCandidate(
            type=alert_type,
            severity=severity,
            dedupe_key=key,
            title="",
            description="",
            suggested_action=action,
            source="rule.safety.resolve.v1",
            provenance=str(result.provenance).lower(),
        )
        try:
            record = self.alerts.apply_condition(dummy, active=False)
        except Exception:  # noqa: BLE001
            LOG.exception("Safety alert could not be resolved for %s", key)
            return
        if record is not None:
            self._publish("safety_alert", alert_payload(record))

    def _publish_result(self, result: engine.SafetyResult) -> None:
        if self.events is None:
            return
        sig = hashlib.sha256(
            json.dumps(
                {
                    "command_id": result.command_id,
                    "node_id": result.node_id,
                    "actuator": result.actuator,
                    "command": result.command,
                    "origin": result.command_origin,
                    "requested": result.requested_duration_s,
                    "approved": result.approved_duration_s,
                    "outcome": result.outcome,
                    "failed": result.failed_rule_ids,
                    "warnings": result.warnings,
                    "reasons": result.reason_codes,
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        if sig == self._last_result_signature and result.command_id is None:
            return
        self._last_result_signature = sig
        self._publish("safety_result", evaluation_payload_from_result(result))

    def _publish(self, event: str, data: Mapping[str, Any]) -> None:
        if self.events is None:
            return
        try:
            self.events.publish(event, dict(data))
        except Exception:  # noqa: BLE001
            LOG.exception("Safety event publish failed: %s", event)

    # ------------------------------------------------------------------
    # Read helpers
    # ------------------------------------------------------------------
    @staticmethod
    def evaluation_payload(row: SafetyEvaluation) -> dict[str, Any]:
        evaluated = _epoch(row.evaluated_at) or 0.0
        return {
            "evaluation_id": row.id,
            "command_id": row.cmd_id,
            "command_origin": row.origin,
            "node_id": row.node_id,
            "actuator": row.actuator,
            "command": row.command,
            "requested_duration_s": row.requested_duration_s,
            "approved_duration_s": row.approved_duration_s,
            "outcome": row.outcome,
            "rule_results": list(row.rule_results or []),
            "failed_rule_ids": list(row.failed_rule_ids or []),
            "warnings": list(row.warnings or []),
            "reason_codes": list(row.reason_codes or []),
            "evidence_snapshot": dict(row.evidence_snapshot or {}),
            "pack_id": row.pack_id,
            "configuration_version": row.configuration_version,
            "pack_version": row.pack_version,
            "safety_engine_version": row.safety_engine_version,
            "evaluated_at": evaluated,
            "provenance": row.provenance,
            "simulation_only": str(row.provenance).upper() != "PHYSICAL",
            "dispatch_outcome": row.dispatch_outcome,
            "previous_evaluation_id": row.previous_evaluation_id,
        }

    def list_evaluations(
        self,
        *,
        node_id: str | None = None,
        outcome: str | None = None,
        cmd_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        statement = select(SafetyEvaluation)
        if node_id is not None:
            statement = statement.where(SafetyEvaluation.node_id == node_id)
        if outcome is not None:
            statement = statement.where(SafetyEvaluation.outcome == outcome)
        if cmd_id is not None:
            statement = statement.where(SafetyEvaluation.cmd_id == cmd_id)
        statement = statement.order_by(
            SafetyEvaluation.evaluated_at.desc(),
            SafetyEvaluation.created_at.desc(),
            SafetyEvaluation.id.desc(),
        ).limit(max(1, min(int(limit), 500)))
        with self.database.session() as session:
            rows = list(session.scalars(statement))
            return [self.evaluation_payload(row) for row in rows]

    def get_evaluation(self, evaluation_id: str) -> dict[str, Any] | None:
        with self.database.session() as session:
            row = session.get(SafetyEvaluation, evaluation_id)
            return self.evaluation_payload(row) if row is not None else None

    def latest_for_command(self, cmd_id: str) -> dict[str, Any] | None:
        with self.database.session() as session:
            row = session.scalars(
                select(SafetyEvaluation)
                .where(SafetyEvaluation.cmd_id == cmd_id)
                .order_by(SafetyEvaluation.created_at.desc(), SafetyEvaluation.id.desc())
                .limit(1)
            ).first()
            return self.evaluation_payload(row) if row is not None else None


def evaluation_payload_from_result(result: engine.SafetyResult) -> dict[str, Any]:
    return {
        "evaluation_id": result.evaluation_id,
        "command_id": result.command_id,
        "command_origin": result.command_origin,
        "node_id": result.node_id,
        "actuator": result.actuator,
        "command": result.command,
        "requested_duration_s": result.requested_duration_s,
        "approved_duration_s": result.approved_duration_s,
        "outcome": result.outcome,
        "rule_results": [rule.model_dump(mode="json") for rule in result.rule_results],
        "failed_rule_ids": list(result.failed_rule_ids),
        "warnings": list(result.warnings),
        "reason_codes": list(result.reason_codes),
        "evidence_snapshot": dict(result.evidence_snapshot),
        "pack_id": result.pack_id,
        "configuration_version": result.configuration_version,
        "pack_version": result.pack_version,
        "safety_engine_version": result.safety_engine_version,
        "evaluated_at": result.evaluated_at,
        "provenance": result.provenance,
        "simulation_only": result.simulation_only,
        "dispatch_outcome": (
            "BLOCKED"
            if result.outcome == engine.OUTCOME_BLOCK
            else ("AUTHORIZED" if result.command == "on" else "PENDING")
        ),
        "previous_evaluation_id": None,
    }


class FailClosedSafetyGateway:
    """Default gateway when no SafetyService is wired.

    ON commands fail closed. OFF stop requests remain representable with an
    unconfirmed-delivery warning. This gateway persists nothing and is normally
    replaced by SafetyService in main.py.
    """

    def authorize(self, request: engine.SafetyCommandRequest) -> engine.SafetyResult:
        now = datetime.now(UTC).replace(tzinfo=None)
        nodes = {
            node_id: engine.NodeSafetyContext(
                node_id=node_id,
                node_type="farm",
                configured=True,
                deployment_status="active",
                connection_state="offline",
            )
            for node_id in ("farm_a", "farm_b", "farm_c", "farm_d")
        }
        context = engine.SafetyContext(
            evaluated_at=_epoch(now) or 0.0,
            provenance="UNKNOWN",
            nodes=nodes,
            context_error="safety_service_not_configured",
            kill_switch=engine.KillSwitchContext(
                state="unknown", source="safety_service_not_configured"
            ),
        )
        return engine.evaluate(
            request,
            context,
            None,
            evaluation_id=f"safe-{uuid.uuid4().hex}",
        )
