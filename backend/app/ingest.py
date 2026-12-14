"""Validation, sequence tracking and persistence for incoming MQTT messages."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import ValidationError
from sqlalchemy.orm import Session

from backend.app.calibration import (
    CalibrationValues,
    MeasurementAssessment,
    assess_measurement,
    sensor_for,
)
from backend.app.config import RESERVOIR_NODE_ID, SUPPORTED_FARM_IDS
from backend.app.db import Database
from backend.app.models import (
    CommandRecord,
    NodeStatusEvent,
    NodeStatusRecord,
    Reading,
    utcnow,
)
from backend.app.schemas import (
    AcknowledgementMessage,
    FarmTelemetry,
    NodeStatus,
    ReservoirTelemetry,
)

LOG = logging.getLogger("samanvay.ingest")

FARM_NODE_IDS = SUPPORTED_FARM_IDS
KNOWN_NODE_IDS = (*FARM_NODE_IDS, RESERVOIR_NODE_ID)

TOPIC_PATTERN = re.compile(
    r"^samanvay/irrigation/(?P<node_id>[^/]+)/(?P<kind>telemetry|status|ack)$"
)

FARM_METRICS: dict[str, str] = {
    "soil_raw": "adc",
    "soil_temp_c": "C",
    "air_temp_c": "C",
    "humidity_pct": "%",
}

RESERVOIR_METRICS: dict[str, str] = {
    "dist_cm": "cm",
    "lux": "lux",
    "rain_raw": "adc",
}


@dataclass
class IngestResult:
    accepted: bool
    kind: str
    node_id: str | None = None
    reason: str | None = None
    note: str | None = None


@dataclass(frozen=True)
class MetricValue:
    """One stored sensor value with its calibration provenance."""

    metric: str
    value: float | None
    unit: str
    quality: str
    raw: float | None = None
    raw_unit: str | None = None
    calibrated: bool = False
    calibrated_value: float | None = None
    calibrated_unit: str | None = None
    calibration_id: str | None = None
    calibration_version: int | None = None
    reason: str | None = None


@dataclass(frozen=True)
class TelemetryUpdate:
    """Accepted telemetry, handed to the world state after the commit."""

    node_id: str
    received_at: datetime
    seq: int
    uptime_s: int
    fw: str
    rssi: int
    metrics: tuple[MetricValue, ...]


@dataclass(frozen=True)
class StatusUpdate:
    """Accepted node status, handed to the world state after the commit."""

    node_id: str
    received_at: datetime
    state: str
    fw: str | None = None
    ip: str | None = None


class StateSink(Protocol):
    """Minimal world-state interface used by ingest (no import cycle)."""

    def apply_telemetry(self, update: TelemetryUpdate) -> None: ...

    def apply_status(self, update: StatusUpdate) -> None: ...

    def mark_database_available(self, available: bool) -> None: ...


class EventSink(Protocol):
    """Minimal event-publisher interface used by ingest (no import cycle)."""

    def publish(self, event: str, data: Mapping[str, Any]) -> bool: ...


class CalibrationLookup(Protocol):
    """Minimal calibration lookup interface used by ingest."""

    def active_for_node(self, node_id: str) -> dict[str, CalibrationValues]: ...


def _reject(kind: str, reason: str, node_id: str | None = None) -> IngestResult:
    return IngestResult(accepted=False, kind=kind, node_id=node_id, reason=reason)


class IngestService:
    """One handler for telemetry, status and acknowledgement messages."""

    def __init__(
        self,
        database: Database,
        *,
        clock: Callable[[], datetime] = utcnow,
        state: StateSink | None = None,
        events: EventSink | None = None,
        reserved_node_ids: Collection[str] = (),
        calibrations: CalibrationLookup | None = None,
        on_change: Callable[[str], None] | None = None,
        ack_handler: Callable[[dict[str, Any]], Any] | None = None,
    ) -> None:
        self.database = database
        self.clock = clock
        self.state = state
        self.events = events
        self.calibrations = calibrations
        # One optional hook for derived state (S-10 urgency). It runs after a
        # committed change only, on the caller's thread, and never raises.
        self.on_change = on_change
        # S-12: the command manager owns acknowledgement transitions when it is
        # wired. Without it, the legacy last-state write is kept for the basic
        # CP0 tests.
        self.ack_handler = ack_handler
        # Reserved slots are not deployed, so they are never reported as
        # offline or as a failed active device.
        self.reserved_node_ids = frozenset(reserved_node_ids)

    # ------------------------------------------------------------------
    def handle_message(self, topic: str, payload: bytes | str) -> IngestResult:
        """Parse and persist one MQTT message. Never raises."""
        try:
            return self._handle_message(topic, payload)
        except Exception:  # noqa: BLE001 - callbacks must never crash the bridge
            LOG.exception("Unhandled ingest error for topic %s", topic)
            if self.state is not None:
                self.state.mark_database_available(False)
            return _reject("unknown", "internal_error")

    # ------------------------------------------------------------------
    def _handle_message(self, topic: str, payload: bytes | str) -> IngestResult:
        match = TOPIC_PATTERN.match(topic or "")
        if match is None:
            LOG.debug("Ignoring message on unknown topic %s", topic)
            return _reject("unknown", "unknown_topic")
        node_id = match.group("node_id")
        kind = match.group("kind")

        data = self._decode(payload, kind, node_id)
        if data is None:
            return _reject(kind, "invalid_json", node_id)

        if node_id not in KNOWN_NODE_IDS:
            LOG.warning("Unknown node %s on topic %s", node_id, topic)
            return _reject(kind, "unknown_node", node_id)

        if kind == "telemetry":
            return self._ingest_telemetry(node_id, data)
        if kind == "status":
            return self._ingest_status(node_id, data)
        return self._ingest_ack(node_id, data)

    def _decode(self, payload: bytes | str, kind: str, node_id: str) -> dict[str, Any] | None:
        try:
            if isinstance(payload, (bytes, bytearray)):
                payload = payload.decode("utf-8")
            data = json.loads(payload)
        except (ValueError, UnicodeDecodeError):
            LOG.warning("Invalid JSON on %s for node %s", kind, node_id)
            return None
        if not isinstance(data, dict):
            LOG.warning("Message is not a JSON object on %s for node %s", kind, node_id)
            return None
        return data

    # ------------------------------------------------------------------
    # Telemetry
    # ------------------------------------------------------------------
    def _ingest_telemetry(self, node_id: str, data: dict[str, Any]) -> IngestResult:
        model_type: type[FarmTelemetry] | type[ReservoirTelemetry]
        metrics = RESERVOIR_METRICS if node_id == RESERVOIR_NODE_ID else FARM_METRICS
        model_type = ReservoirTelemetry if node_id == RESERVOIR_NODE_ID else FarmTelemetry

        try:
            telemetry = model_type.model_validate(data)
        except ValidationError as exc:
            LOG.warning("Invalid telemetry from %s: %s", node_id, exc)
            return _reject("telemetry", "invalid_payload", node_id)

        if telemetry.node_id != node_id:
            LOG.warning(
                "Node mismatch on telemetry topic: topic=%s payload=%s", node_id, telemetry.node_id
            )
            return _reject("telemetry", "node_mismatch", node_id)

        node_type = "reservoir" if node_id == RESERVOIR_NODE_ID else "farm"
        # Read the active revisions before the write transaction starts.
        active = (
            self.calibrations.active_for_node(node_id)
            if self.calibrations is not None
            else {}
        )

        received_at = self.clock()
        state_changed = False
        assessments: list[MeasurementAssessment] = []
        with self.database.session() as session:
            status = self._get_or_create_status(session, node_id, received_at)
            previous_state = status.state
            seq_reason, reboot = self._check_sequence(
                status, telemetry.seq, telemetry.uptime_s, node_id
            )
            if seq_reason is not None:
                return _reject("telemetry", seq_reason, node_id)

            for metric, unit in metrics.items():
                raw_value = getattr(telemetry, metric)
                spec = sensor_for(node_type, metric)
                assessment = assess_measurement(
                    node_type=node_type,
                    metric=metric,
                    raw=raw_value,
                    raw_unit=unit,
                    errors=telemetry.err,
                    calibration=active.get(spec.sensor) if spec is not None else None,
                    age_seconds=0.0,
                )
                assessments.append(assessment)
                session.add(
                    Reading(
                        ts=received_at,
                        node_id=node_id,
                        metric=metric,
                        raw=assessment.raw,
                        value=assessment.value,
                        unit=assessment.unit,
                        quality=assessment.quality,
                        raw_unit=assessment.raw_unit,
                        calibrated=assessment.calibrated,
                        calibrated_value=assessment.calibrated_value,
                        calibrated_unit=assessment.calibrated_unit,
                        calibration_id=assessment.calibration_id,
                        calibration_version=assessment.calibration_version,
                        quality_reason=assessment.reason,
                    )
                )

            status.last_seen = received_at
            status.last_telemetry_seen = received_at
            status.fw = telemetry.fw
            status.rssi = telemetry.rssi
            status.last_seq = telemetry.seq
            status.last_uptime_s = telemetry.uptime_s
            if status.state is None:
                status.state = "online"
            state_changed = previous_state != status.state
            if state_changed:
                session.add(
                    NodeStatusEvent(ts=received_at, node_id=node_id, state=status.state)
                )

        self._publish_telemetry(
            node_id=node_id,
            received_at=received_at,
            telemetry=telemetry,
            assessments=assessments,
        )
        self._publish_readings(
            node_id=node_id, received_at=received_at, assessments=assessments
        )
        if state_changed:
            self._publish_node_status(
                node_id=node_id, state="online", received_at=received_at
            )

        note = "reboot" if reboot else None
        self._notify_change(node_id)
        LOG.debug(
            "Telemetry accepted: %s seq=%s uptime=%s", node_id, telemetry.seq, telemetry.uptime_s
        )
        return IngestResult(accepted=True, kind="telemetry", node_id=node_id, note=note)

    # ------------------------------------------------------------------
    # Node status
    # ------------------------------------------------------------------
    def _ingest_status(self, node_id: str, data: dict[str, Any]) -> IngestResult:
        try:
            payload = NodeStatus.model_validate(data)
        except ValidationError as exc:
            LOG.warning("Invalid status from %s: %s", node_id, exc)
            return _reject("status", "invalid_payload", node_id)

        received_at = self.clock()
        state_changed = False
        with self.database.session() as session:
            status = self._get_or_create_status(session, node_id, received_at)
            previous_state = status.state
            status.state = payload.state
            status.last_seen = received_at
            status.last_status_seen = received_at
            if payload.fw:
                status.fw = payload.fw
            if payload.ip:
                status.ip = payload.ip
            state_changed = previous_state != payload.state
            if state_changed:
                session.add(
                    NodeStatusEvent(ts=received_at, node_id=node_id, state=payload.state)
                )

        if state_changed:
            self._publish_node_status(
                node_id=node_id, state=payload.state, received_at=received_at
            )

        if payload.state == "online":
            LOG.info("Node online: %s", node_id)
        else:
            LOG.info("Node offline: %s", node_id)
        if self.state is not None:
            self.state.apply_status(
                StatusUpdate(
                    node_id=node_id,
                    received_at=received_at,
                    state=payload.state,
                    fw=payload.fw,
                    ip=payload.ip,
                )
            )
            self.state.mark_database_available(True)
        self._notify_change(node_id)
        return IngestResult(accepted=True, kind="status", node_id=node_id)

    # ------------------------------------------------------------------
    # Acknowledgements
    # ------------------------------------------------------------------
    def _ingest_ack(self, node_id: str, data: dict[str, Any]) -> IngestResult:
        try:
            ack = AcknowledgementMessage.model_validate(data)
        except ValidationError as exc:
            LOG.warning("Invalid acknowledgement from %s: %s", node_id, exc)
            return _reject("ack", "invalid_payload", node_id)

        if ack.node_id != node_id:
            LOG.warning("Node mismatch on ack topic: topic=%s payload=%s", node_id, ack.node_id)
            return _reject("ack", "node_mismatch", node_id)

        if self.ack_handler is not None:
            from backend.app.engine.actuation import AckRejectedError

            try:
                self.ack_handler(ack.model_dump())
            except AckRejectedError as exc:
                LOG.warning("Acknowledgement rejected: %s (%s)", ack.cmd_id, exc.code)
                return _reject("ack", exc.code.lower(), node_id)
            except ValueError as exc:
                LOG.warning("Acknowledgement invalid: %s (%s)", ack.cmd_id, exc)
                return _reject("ack", "invalid_ack", node_id)
            self._notify_change(node_id)
            return IngestResult(accepted=True, kind="ack", node_id=node_id, note=ack.state)

        with self.database.session() as session:
            command = session.get(CommandRecord, ack.cmd_id)
            if command is None:
                LOG.warning("Acknowledgement for unknown command %s from %s", ack.cmd_id, node_id)
                return _reject("ack", "unknown_command", node_id)
            if command.node_id != ack.node_id:
                LOG.warning(
                    "Acknowledgement node mismatch for command %s: command=%s ack=%s",
                    ack.cmd_id,
                    command.node_id,
                    ack.node_id,
                )
                return _reject("ack", "node_mismatch", node_id)
            command.state = ack.state
            command.reason = ack.reason
            command.updated = self.clock()

        data: dict[str, Any] = {
            "cmd_id": ack.cmd_id,
            "node_id": ack.node_id,
            "state": ack.state,
            "pump_on": ack.pump_on,
        }
        if ack.reason is not None:
            data["reason"] = ack.reason
        self._publish_event("ack", data)
        self._notify_change(node_id)

        LOG.info("Acknowledgement received: %s %s from %s", ack.cmd_id, ack.state, node_id)
        return IngestResult(accepted=True, kind="ack", node_id=node_id, note=ack.state)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _publish_telemetry(
        self,
        *,
        node_id: str,
        received_at: datetime,
        telemetry: FarmTelemetry | ReservoirTelemetry,
        assessments: list[MeasurementAssessment],
    ) -> None:
        """Hand accepted telemetry to the world state. Runs after the commit."""
        if self.state is None:
            return
        values = tuple(
            MetricValue(
                metric=item.metric,
                value=item.value,
                unit=item.unit,
                quality=item.quality,
                raw=item.raw,
                raw_unit=item.raw_unit,
                calibrated=item.calibrated,
                calibrated_value=item.calibrated_value,
                calibrated_unit=item.calibrated_unit,
                calibration_id=item.calibration_id,
                calibration_version=item.calibration_version,
                reason=item.reason,
            )
            for item in assessments
        )
        self.state.apply_telemetry(
            TelemetryUpdate(
                node_id=node_id,
                received_at=received_at,
                seq=telemetry.seq,
                uptime_s=telemetry.uptime_s,
                fw=telemetry.fw,
                rssi=telemetry.rssi,
                metrics=values,
            )
        )
        self.state.mark_database_available(True)

    def _publish_readings(
        self,
        *,
        node_id: str,
        received_at: datetime,
        assessments: list[MeasurementAssessment],
    ) -> None:
        """Emit one reading event per committed metric."""
        if self.events is None:
            return
        for item in assessments:
            self._publish_event(
                "reading",
                {
                    "node_id": node_id,
                    "metric": item.metric,
                    "value": item.value,
                    "unit": item.unit,
                    "quality": item.quality,
                    "raw": item.raw,
                    "calibrated": item.calibrated,
                    "calibration_id": item.calibration_id,
                    "calibration_version": item.calibration_version,
                    "quality_reason": item.reason,
                },
            )

    def _publish_node_status(
        self, *, node_id: str, state: str, received_at: datetime
    ) -> None:
        if node_id in self.reserved_node_ids:
            LOG.debug("Reserved node %s has no presence event", node_id)
            return
        self._publish_event(
            "node_status",
            {
                "node_id": node_id,
                "state": state,
                "last_seen": received_at.replace(tzinfo=UTC).timestamp(),
            },
        )

    def _notify_change(self, node_id: str) -> None:
        """Recalculate derived state after a committed change. Never raises."""
        if self.on_change is None:
            return
        try:
            self.on_change(node_id)
        except Exception:  # noqa: BLE001 - derived state must not break ingest
            LOG.exception("Derived-state hook failed for %s", node_id)

    def _publish_event(self, event: str, data: Mapping[str, Any]) -> None:
        if self.events is None:
            return
        try:
            self.events.publish(event, dict(data))
        except Exception:  # noqa: BLE001 - events must never break ingest
            LOG.exception("Event publish failed for %s", event)

    @staticmethod
    def _get_or_create_status(
        session: Session, node_id: str, now: datetime
    ) -> NodeStatusRecord:
        status = session.get(NodeStatusRecord, node_id)
        if status is None:
            # New rows start with no connectivity state. Telemetry and status
            # messages set the real state, so a first contact still counts as
            # a transition (unknown -> online).
            status = NodeStatusRecord(node_id=node_id, state=None, last_seen=now)
            session.add(status)
        return status

    @staticmethod
    def _check_sequence(
        status: NodeStatusRecord,
        seq: int,
        uptime_s: int,
        node_id: str,
    ) -> tuple[str | None, bool]:
        """Return (rejection reason, reboot detected)."""
        previous_seq = status.last_seq
        previous_uptime = status.last_uptime_s

        if previous_seq is None:
            return None, False

        if seq == previous_seq:
            LOG.info("Duplicate telemetry sequence for %s: seq=%s", node_id, seq)
            return "duplicate_sequence", False

        if seq > previous_seq:
            if seq > previous_seq + 1:
                LOG.warning(
                    "Telemetry sequence gap for %s: %s -> %s", node_id, previous_seq, seq
                )
            return None, False

        if previous_uptime is not None and uptime_s < previous_uptime:
            LOG.info(
                "Node reboot detected for %s: seq %s -> %s, uptime %s -> %s",
                node_id,
                previous_seq,
                seq,
                previous_uptime,
                uptime_s,
            )
            return None, True

        LOG.warning(
            "Stale or out-of-order telemetry for %s: seq %s -> %s", node_id, previous_seq, seq
        )
        return "out_of_order", False
