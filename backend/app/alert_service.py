"""Persistent alert storage and the deterministic alert engine.

The engine compares the latest world state with the open alerts in SQLite.
An alert is created once per condition, updated while it continues, and
resolved when it clears. History is never deleted.
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import func, select

from backend.app.alert_rules import (
    ALERT_LOW_RESERVOIR,
    OPEN_STATUSES,
    STATUS_ACKNOWLEDGED,
    STATUS_ACTIVE,
    STATUS_RESOLVED,
    AlertCandidate,
    MetricObservation,
    NodeObservation,
    RuleConfig,
    StuckFinding,
    build_candidates,
)
from backend.app.calibration import FRESHNESS_THRESHOLD_S
from backend.app.db import Database
from backend.app.models import Alert, Reading, utcnow
from backend.app.pack_config import load_resource_policy

LOG = logging.getLogger("samanvay.alerts")

STUCK_METRICS = ("soil_raw", "soil_temp_c", "air_temp_c", "humidity_pct")
STUCK_TOLERANCE: dict[str, float] = {
    "soil_raw": 0.0,
    "soil_temp_c": 0.05,
    "air_temp_c": 0.05,
    "humidity_pct": 0.05,
}
#: Minimum peer movement that counts as "the other farm changed".
STUCK_PEER_DELTA: dict[str, float] = {
    "soil_raw": 1.0,
    "soil_temp_c": 0.1,
    "air_temp_c": 0.1,
    "humidity_pct": 0.1,
}


class EventSink(Protocol):
    def publish(self, event: str, data: Mapping[str, Any]) -> bool: ...


@dataclass(frozen=True)
class AlertRecord:
    id: str
    type: str
    severity: str
    status: str
    title: str
    description: str
    node_id: str | None
    metric: str | None
    dedupe_key: str
    created_at: datetime
    last_observed_at: datetime
    acknowledged_at: datetime | None
    acknowledged_by: str | None
    resolved_at: datetime | None
    evidence: dict[str, Any]
    suggested_action: str
    source: str
    provenance: str


@dataclass(frozen=True)
class AlertEvaluation:
    created: list[AlertRecord]
    updated: list[AlertRecord]
    resolved: list[AlertRecord]

    @property
    def changed(self) -> bool:
        return bool(self.created or self.updated or self.resolved)


def _to_record(row: Alert) -> AlertRecord:
    return AlertRecord(
        id=row.id,
        type=row.type,
        severity=row.severity,
        status=row.status,
        title=row.title,
        description=row.description,
        node_id=row.node_id,
        metric=row.metric,
        dedupe_key=row.dedupe_key,
        created_at=row.created_at,
        last_observed_at=row.last_observed_at,
        acknowledged_at=row.acknowledged_at,
        acknowledged_by=row.acknowledged_by,
        resolved_at=row.resolved_at,
        evidence=dict(row.evidence or {}),
        suggested_action=row.suggested_action,
        source=row.source,
        provenance=row.provenance,
    )


def _naive(epoch_seconds: float) -> datetime:
    return datetime.fromtimestamp(epoch_seconds, UTC).replace(tzinfo=None)


class AlertService:
    """CRUD and lifecycle for alerts. All writes go through SQLite."""

    def __init__(
        self,
        database: Database,
        *,
        clock=utcnow,
        events: EventSink | None = None,
    ) -> None:
        self.database = database
        self.clock = clock
        self.events = events
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    def list_alerts(
        self,
        *,
        status: str | None = None,
        severity: str | None = None,
        node_id: str | None = None,
        alert_type: str | None = None,
        limit: int = 100,
    ) -> list[AlertRecord]:
        statement = select(Alert)
        if status == "open":
            statement = statement.where(Alert.status.in_(OPEN_STATUSES))
        elif status is not None:
            statement = statement.where(Alert.status == status)
        if severity is not None:
            statement = statement.where(Alert.severity == severity)
        if node_id is not None:
            statement = statement.where(Alert.node_id == node_id)
        if alert_type is not None:
            statement = statement.where(Alert.type == alert_type)
        statement = statement.order_by(Alert.created_at.desc(), Alert.id.desc()).limit(limit)
        with self.database.session() as session:
            return [_to_record(row) for row in session.scalars(statement)]

    def get(self, alert_id: str) -> AlertRecord | None:
        with self.database.session() as session:
            row = session.get(Alert, alert_id)
            return _to_record(row) if row is not None else None

    def counts(self) -> dict[str, int]:
        with self.database.session() as session:
            rows = session.execute(
                select(Alert.status, Alert.severity, func.count())
                .where(Alert.status.in_(OPEN_STATUSES))
                .group_by(Alert.status, Alert.severity)
            ).all()
        counts = {
            "active": 0,
            "acknowledged": 0,
            "open": 0,
            "critical": 0,
            "warning": 0,
            "info": 0,
        }
        for status, severity, count in rows:
            counts[status] = counts.get(status, 0) + count
            counts["open"] += count
            counts[severity] = counts.get(severity, 0) + count
        return counts

    def open_node_keys(self) -> dict[str, str]:
        """Node ID -> highest open alert type, used for node health."""
        priority = {"critical": 0, "warning": 1, "info": 2}
        result: dict[str, str] = {}
        with self.database.session() as session:
            rows = session.scalars(
                select(Alert).where(Alert.status.in_(OPEN_STATUSES))
            ).all()
        ranked: dict[str, tuple[int, str]] = {}
        for row in rows:
            if row.node_id is None:
                continue
            rank = (priority.get(row.severity, 9), row.type)
            current = ranked.get(row.node_id)
            if current is None or rank < current:
                ranked[row.node_id] = rank
        for node_id, (_, alert_type) in ranked.items():
            result[node_id] = alert_type
        return result

    # ------------------------------------------------------------------
    def acknowledge(self, alert_id: str, *, actor: str | None = None) -> AlertRecord:
        """Acknowledge an open alert. Raises LookupError or ValueError."""
        now = self.clock()
        with self.database.session() as session:
            row = session.get(Alert, alert_id)
            if row is None:
                raise LookupError(f"Unknown alert ID: {alert_id}")
            if row.status == STATUS_RESOLVED:
                raise ValueError("A resolved alert cannot be acknowledged.")
            if row.status == STATUS_ACKNOWLEDGED:
                return _to_record(row)
            row.status = STATUS_ACKNOWLEDGED
            row.acknowledged_at = now
            row.acknowledged_by = (actor or "").strip() or None
            session.flush()
            record = _to_record(row)

        self._publish("alert_update", record)
        LOG.info("Alert acknowledged: %s", record.id)
        return record

    # ------------------------------------------------------------------
    def apply_condition(
        self, candidate: AlertCandidate, *, active: bool = True
    ) -> AlertRecord | None:
        """Create, update or resolve one condition by dedupe key.

        Unlike `evaluate`, this touches only this key. Used by S-12 command
        alerts so a command event can never resolve unrelated S-09 alerts.
        """
        now = self.clock()
        created = False
        with self._lock, self.database.session() as session:
            row = session.scalars(
                select(Alert)
                .where(
                    Alert.dedupe_key == candidate.dedupe_key,
                    Alert.status.in_(OPEN_STATUSES),
                )
                .order_by(Alert.created_at.desc())
            ).first()

            if not active:
                if row is None:
                    return None
                row.status = STATUS_RESOLVED
                row.resolved_at = now
                session.flush()
                record = _to_record(row)
                resolved_id = record.id
            elif row is None:
                row = Alert(
                    id=f"alert-{uuid.uuid4().hex}",
                    type=candidate.type,
                    severity=candidate.severity,
                    status=STATUS_ACTIVE,
                    title=candidate.title,
                    description=candidate.description,
                    node_id=candidate.node_id,
                    metric=candidate.metric,
                    dedupe_key=candidate.dedupe_key,
                    created_at=now,
                    last_observed_at=now,
                    evidence=dict(candidate.evidence),
                    suggested_action=candidate.suggested_action,
                    source=candidate.source,
                    provenance=candidate.provenance,
                )
                session.add(row)
                session.flush()
                created = True
                record = _to_record(row)
                resolved_id = None
            else:
                row.severity = candidate.severity
                row.title = candidate.title
                row.description = candidate.description
                row.evidence = dict(candidate.evidence)
                row.last_observed_at = now
                session.flush()
                record = _to_record(row)
                resolved_id = None

        self._publish("alert" if created else "alert_update", record)
        LOG.info(
            "Command alert %s: %s (%s)",
            "resolved" if resolved_id else ("created" if created else "updated"),
            record.id,
            record.dedupe_key,
        )
        return record

    # ------------------------------------------------------------------
    def evaluate(self, candidates: Sequence[AlertCandidate]) -> AlertEvaluation:
        """Apply one deterministic evaluation pass. One transaction."""
        now = self.clock()
        created: list[AlertRecord] = []
        updated: list[AlertRecord] = []
        resolved: list[AlertRecord] = []

        with self._lock, self.database.session() as session:
            open_rows = list(
                session.scalars(
                    select(Alert).where(Alert.status.in_(OPEN_STATUSES))
                )
            )
            open_by_key = {row.dedupe_key: row for row in open_rows}
            seen: set[str] = set()

            for candidate in candidates:
                if candidate.dedupe_key in seen:
                    continue
                seen.add(candidate.dedupe_key)
                row = open_by_key.get(candidate.dedupe_key)
                if row is None:
                    row = Alert(
                        id=f"alert-{uuid.uuid4().hex}",
                        type=candidate.type,
                        severity=candidate.severity,
                        status=STATUS_ACTIVE,
                        title=candidate.title,
                        description=candidate.description,
                        node_id=candidate.node_id,
                        metric=candidate.metric,
                        dedupe_key=candidate.dedupe_key,
                        created_at=now,
                        last_observed_at=now,
                        evidence=dict(candidate.evidence),
                        suggested_action=candidate.suggested_action,
                        source=candidate.source,
                        provenance=candidate.provenance,
                    )
                    session.add(row)
                    created.append(_to_record(row))
                    continue

                meaningful = False
                if row.severity != candidate.severity:
                    row.severity = candidate.severity
                    meaningful = True
                if row.title != candidate.title:
                    row.title = candidate.title
                    meaningful = True
                if row.description != candidate.description:
                    row.description = candidate.description
                    meaningful = True
                if dict(row.evidence or {}) != dict(candidate.evidence):
                    row.evidence = dict(candidate.evidence)
                    meaningful = True
                row.last_observed_at = now
                if meaningful:
                    updated.append(_to_record(row))

            for key, row in open_by_key.items():
                if key in seen:
                    continue
                row.status = STATUS_RESOLVED
                row.resolved_at = now
                resolved.append(_to_record(row))

            session.flush()
            # Snapshot the records before the session closes.
            created = [_to_record(session.get(Alert, record.id)) for record in created]
            updated = [_to_record(session.get(Alert, record.id)) for record in updated]
            resolved = [_to_record(session.get(Alert, record.id)) for record in resolved]

        for record in created:
            self._publish("alert", record)
        for record in updated:
            self._publish("alert_update", record)
        for record in resolved:
            self._publish("alert_update", record)

        return AlertEvaluation(created=created, updated=updated, resolved=resolved)

    # ------------------------------------------------------------------
    def _publish(self, event: str, record: AlertRecord) -> None:
        if self.events is None:
            return
        try:
            self.events.publish(event, alert_payload(record))
        except Exception:  # noqa: BLE001 - events must never break evaluation
            LOG.exception("Alert event publish failed for %s", record.id)

    def sources(self) -> dict[str, Any]:
        from backend.app.alert_rules import UNAVAILABLE_RULES

        return {
            "available": list(
                {
                    "node_offline",
                    "stale_data",
                    "stuck_sensor",
                    "sensor_fault",
                    "low_reservoir",
                }
            ),
            "unavailable": dict(UNAVAILABLE_RULES),
        }


def alert_payload(record: AlertRecord) -> dict[str, Any]:
    """JSON-safe alert payload for WebSocket events."""
    return {
        "id": record.id,
        "type": record.type,
        "severity": record.severity,
        "status": record.status,
        "title": record.title,
        "description": record.description,
        "node_id": record.node_id,
        "metric": record.metric,
        "dedupe_key": record.dedupe_key,
        "created_at": int(record.created_at.replace(tzinfo=UTC).timestamp()),
        "last_observed_at": int(record.last_observed_at.replace(tzinfo=UTC).timestamp()),
        "acknowledged_at": (
            int(record.acknowledged_at.replace(tzinfo=UTC).timestamp())
            if record.acknowledged_at
            else None
        ),
        "acknowledged_by": record.acknowledged_by,
        "resolved_at": (
            int(record.resolved_at.replace(tzinfo=UTC).timestamp())
            if record.resolved_at
            else None
        ),
        "evidence": record.evidence,
        "suggested_action": record.suggested_action,
        "source": record.source,
        "provenance": record.provenance,
    }


class AlertEngine:
    """Builds observations and evaluates the alert rules."""

    def __init__(
        self,
        database: Database,
        state,  # noqa: ANN001 - WorldState, duck-typed to avoid a cycle
        service: AlertService,
        *,
        clock=utcnow,
        now_epoch=None,  # noqa: ANN001 - Callable[[], float] | None
        config: RuleConfig | None = None,
    ) -> None:
        self.database = database
        self.state = state
        self.service = service
        self.clock = clock
        self._now_epoch = now_epoch
        self._config = config
        self._run_lock = threading.Lock()

    def _epoch_now(self) -> float:
        if self._now_epoch is not None:
            return float(self._now_epoch())
        return float(self.clock().replace(tzinfo=UTC).timestamp())

    def observations(self, now: float) -> list[NodeObservation]:
        snapshot = self.state.snapshot()
        nodes = [*snapshot.farms]
        if snapshot.reservoir is not None:
            nodes.append(snapshot.reservoir)

        result: list[NodeObservation] = []
        for node in nodes:
            metrics = tuple(
                MetricObservation(
                    metric=item.metric,
                    value=item.value,
                    raw=item.raw,
                    unit=item.unit,
                    raw_unit=item.raw_unit,
                    quality=item.quality,
                    calibrated=item.calibrated,
                    calibration_id=item.calibration_id,
                    age_seconds=item.age_seconds,
                )
                for item in node.metrics
            )
            result.append(
                NodeObservation(
                    node_id=node.node_id,
                    node_type=node.node_type,
                    deployment_status=node.deployment_status,
                    connection_state=node.connection_state,
                    last_telemetry_epoch=node.last_telemetry_seen or node.last_seen,
                    last_status_epoch=node.last_status_seen,
                    metrics=metrics,
                )
            )
        return result

    def _config_for_pack(self) -> RuleConfig:
        if self._config is not None:
            return self._config
        policy = load_resource_policy(self.state.pack)
        return RuleConfig(
            freshness_s=FRESHNESS_THRESHOLD_S,
            low_reservoir_threshold_pct=policy.min_level_pct,
        )

    # ------------------------------------------------------------------
    def stuck_findings(self, nodes: Sequence[NodeObservation], now: float) -> list[StuckFinding]:
        config = self._config_for_pack()
        fresh = {
            node.node_id
            for node in nodes
            if node.is_active
            and node.connection_state != "offline"
            and node.last_telemetry_epoch is not None
            and now - node.last_telemetry_epoch <= config.freshness_s
        }
        if len(fresh) < 2:
            return []

        window_start = _naive(now - config.stuck_window_s)
        with self.database.session() as session:
            rows = session.execute(
                select(
                    Reading.node_id,
                    Reading.metric,
                    Reading.ts,
                    Reading.raw,
                    Reading.value,
                    Reading.quality,
                )
                .where(
                    Reading.node_id.in_(sorted(fresh)),
                    Reading.metric.in_(STUCK_METRICS),
                    Reading.ts >= window_start,
                    Reading.quality.in_(("valid", "uncalibrated")),
                )
                .order_by(Reading.ts)
            ).all()

        samples: dict[tuple[str, str], list[tuple[datetime, float]]] = {}
        for node_id, metric, ts, raw, value, _quality in rows:
            number = raw if raw is not None else value
            if number is None:
                continue
            samples.setdefault((node_id, metric), []).append((ts, float(number)))

        findings: list[StuckFinding] = []
        for (node_id, metric), series in samples.items():
            if len(series) < config.stuck_min_samples:
                continue
            values = [value for _, value in series]
            tolerance = STUCK_TOLERANCE.get(metric, 0.05)
            if max(values) - min(values) > tolerance:
                continue
            unchanged_for = (series[-1][0] - series[0][0]).total_seconds()
            if unchanged_for < config.stuck_window_s * 0.9:
                continue

            peer_node: str | None = None
            peer_change: float | None = None
            for (other_id, other_metric), other_series in samples.items():
                if other_id == node_id or other_metric != metric:
                    continue
                other_values = [value for _, value in other_series]
                if len(other_values) < config.stuck_min_samples:
                    continue
                change = max(other_values) - min(other_values)
                if change > STUCK_PEER_DELTA.get(metric, 0.1):
                    peer_node = other_id
                    peer_change = round(change, 2)
                    break

            if peer_node is None:
                continue
            findings.append(
                StuckFinding(
                    node_id=node_id,
                    metric=metric,
                    value=round(values[-1], 2),
                    unchanged_for_s=unchanged_for,
                    sample_count=len(series),
                    peer_node_id=peer_node,
                    peer_change=peer_change,
                )
            )
        return findings

    # ------------------------------------------------------------------
    def run(self) -> AlertEvaluation:
        if not self._run_lock.acquire(blocking=False):
            LOG.debug("Alert evaluation already running; skipping this tick")
            return AlertEvaluation(created=[], updated=[], resolved=[])
        try:
            now = self._epoch_now()
            nodes = self.observations(now)
            config = self._config_for_pack()
            findings = self.stuck_findings(nodes, now)
            keep_low_open = any(
                alert.type == ALERT_LOW_RESERVOIR
                for alert in self.service.list_alerts(status="open", limit=200)
            )
            candidates = build_candidates(
                nodes,
                now=now,
                config=config,
                stuck_findings=findings,
                keep_low_reservoir_open=keep_low_open,
            )
            return self.service.evaluate(candidates)
        finally:
            self._run_lock.release()


class AlertMonitor:
    """Small periodic evaluator that follows the application lifecycle."""

    def __init__(
        self,
        engine: AlertEngine,
        *,
        interval_s: float = 5.0,
        events: EventSink | None = None,
    ) -> None:
        self.engine = engine
        self.interval_s = interval_s
        self.events = events
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="samanvay-alert-monitor", daemon=True
        )
        self._thread.start()
        LOG.info("Alert monitor started (interval %.1fs)", self.interval_s)

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(timeout=5)
        LOG.info("Alert monitor stopped")

    def evaluate_once(self) -> AlertEvaluation:
        try:
            return self.engine.run()
        except Exception:  # noqa: BLE001 - the monitor must keep running
            LOG.exception("Alert evaluation failed")
            return AlertEvaluation(created=[], updated=[], resolved=[])

    def _loop(self) -> None:
        # Evaluate immediately after startup so restored alerts are reconciled.
        while not self._stop.is_set():
            self.evaluate_once()
            if self._stop.wait(self.interval_s):
                break
