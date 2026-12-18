"""In-memory world state for the Samanvay deployment.

SQLite stays the source of persisted history. This module keeps the latest
known operating situation in memory so API reads do not touch the database.

Concurrency: MQTT ingest runs on Paho's network thread, HTTP handlers run on
FastAPI's threads. All shared mutations and snapshot copies are guarded by one
re-entrant lock. Database work always happens outside the lock.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from backend.app.api.models import (
    DatabaseSnapshot,
    DeploymentSnapshot,
    FarmSnapshot,
    FeatureAvailability,
    IntelligenceSnapshot,
    MeasurementSnapshot,
    MqttSnapshot,
    NodeSnapshot,
    ReservoirSnapshot,
    WorldSnapshot,
)
from backend.app.calibration import apply_freshness
from backend.app.config import (
    APP_VERSION,
    FARM_CAPACITY,
    PROJECT_NAME,
    RESERVOIR_NODE_ID,
    SUPPORTED_FARM_IDS,
    parse_active_farm_ids,
)
from backend.app.db import Database
from backend.app.ingest import (
    FARM_METRICS,
    RESERVOIR_METRICS,
    StatusUpdate,
    TelemetryUpdate,
)
from backend.app.models import NodeStatusRecord, Reading, utcnow

LOG = logging.getLogger("samanvay.state")

UNKNOWN = "unknown"
ONLINE = "online"
OFFLINE = "offline"

_KNOWN_STATES = {ONLINE, OFFLINE}


def _epoch(value: datetime | None) -> int | None:
    if value is None:
        return None
    return int(value.replace(tzinfo=UTC).timestamp())


def _age_seconds(now: datetime, then: datetime | None) -> float | None:
    if then is None:
        return None
    return round(max((now - then).total_seconds(), 0.0), 3)


@dataclass
class _Measurement:
    metric: str
    value: float | None
    raw: float | None
    unit: str
    quality: str
    received_at: datetime
    raw_unit: str | None = None
    calibrated: bool = False
    calibrated_value: float | None = None
    calibrated_unit: str | None = None
    calibration_id: str | None = None
    calibration_version: int | None = None
    reason: str | None = None


@dataclass
class _Node:
    node_id: str
    node_type: str
    deployment_status: str
    connection_state: str = UNKNOWN
    last_seen: datetime | None = None
    last_status_seen: datetime | None = None
    last_telemetry_seen: datetime | None = None
    uptime_s: int | None = None
    firmware_version: str | None = None
    ip: str | None = None
    rssi: int | None = None
    last_seq: int | None = None
    metrics: dict[str, _Measurement] = field(default_factory=dict)


def _metrics_for(node_type: str) -> dict[str, str]:
    return RESERVOIR_METRICS if node_type == "reservoir" else FARM_METRICS


class WorldState:
    """Latest known state of the whole deployment."""

    def __init__(
        self,
        *,
        active_farm_ids: Iterable[str] = ("farm_a", "farm_b"),
        reservoir_node_id: str = RESERVOIR_NODE_ID,
        farm_capacity: int = FARM_CAPACITY,
        pack: str = "irrigation",
        mode: str = "observe",
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.active_farm_ids = parse_active_farm_ids(active_farm_ids)
        self.reserved_farm_ids = tuple(
            farm_id for farm_id in SUPPORTED_FARM_IDS if farm_id not in self.active_farm_ids
        )
        self.reservoir_node_id = reservoir_node_id
        self.farm_capacity = farm_capacity
        self.pack = pack
        self.mode = mode
        self.clock = clock

        self._lock = threading.RLock()
        self._nodes: dict[str, _Node] = self._build_registry()
        self._database_available = True
        self._urgency_available = False
        self._forecast_available = False

    @classmethod
    def from_settings(cls, settings) -> WorldState:  # noqa: ANN001 - duck-typed settings
        """Build the state from the shared configuration source."""
        return cls(
            active_farm_ids=settings.active_farm_ids,
            reservoir_node_id=settings.reservoir_node_id,
            farm_capacity=settings.farm_capacity,
            pack=settings.pack,
            mode=settings.mode,
        )

    # ------------------------------------------------------------------
    # Registry
    # ------------------------------------------------------------------
    def _build_registry(self) -> dict[str, _Node]:
        nodes: dict[str, _Node] = {}
        for farm_id in SUPPORTED_FARM_IDS:
            nodes[farm_id] = _Node(
                node_id=farm_id,
                node_type="farm",
                deployment_status="active" if farm_id in self.active_farm_ids else "reserved",
            )
        nodes[self.reservoir_node_id] = _Node(
            node_id=self.reservoir_node_id,
            node_type="reservoir",
            deployment_status="active",
        )
        return nodes

    @property
    def node_ids(self) -> tuple[str, ...]:
        return (*SUPPORTED_FARM_IDS, self.reservoir_node_id)

    # ------------------------------------------------------------------
    # Hydration
    # ------------------------------------------------------------------
    def hydrate(self, database: Database) -> None:
        """Restore the latest persisted state. Never raises."""
        statuses: dict[str, dict] = {}
        measurements: dict[tuple[str, str], _Measurement] = {}
        try:
            with database.session() as session:
                for row in session.scalars(select(NodeStatusRecord)):
                    statuses[row.node_id] = {
                        "state": row.state,
                        "last_seen": row.last_seen,
                        "last_status_seen": row.last_status_seen,
                        "last_telemetry_seen": row.last_telemetry_seen,
                        "fw": row.fw,
                        "ip": row.ip,
                        "rssi": row.rssi,
                        "last_seq": row.last_seq,
                        "uptime_s": row.last_uptime_s,
                    }
                measurements = _load_latest_measurements(session)
        except Exception:  # noqa: BLE001 - a broken history must not stop startup
            LOG.exception("World state hydration failed. Starting with an empty state.")
            self.mark_database_available(False)
            return

        nodes = self._build_registry()
        for node_id, values in statuses.items():
            node = nodes.get(node_id)
            if node is None:
                continue
            state = values["state"]
            node.connection_state = state if state in _KNOWN_STATES else UNKNOWN
            node.last_seen = values["last_seen"]
            node.last_status_seen = values["last_status_seen"]
            node.last_telemetry_seen = values["last_telemetry_seen"]
            node.firmware_version = values["fw"]
            node.ip = values["ip"]
            node.rssi = values["rssi"]
            node.last_seq = values["last_seq"]
            node.uptime_s = values["uptime_s"]

        for (node_id, metric), measurement in measurements.items():
            node = nodes.get(node_id)
            if node is None or metric not in _metrics_for(node.node_type):
                continue
            node.metrics[metric] = measurement

        with self._lock:
            self._nodes = nodes
            self._database_available = True
        LOG.info(
            "World state hydrated: %s nodes, %s measurements",
            len(nodes),
            len(measurements),
        )

    # ------------------------------------------------------------------
    # Updates (called from the MQTT thread, after the commit)
    # ------------------------------------------------------------------
    def apply_telemetry(self, update: TelemetryUpdate) -> None:
        with self._lock:
            node = self._nodes.get(update.node_id)
            if node is None:
                LOG.warning("Telemetry for unknown node %s ignored by world state", update.node_id)
                return
            if node.last_seen is not None and update.received_at < node.last_seen:
                LOG.debug("Stale telemetry for %s ignored by world state", update.node_id)
                return

            allowed = _metrics_for(node.node_type)
            for item in update.metrics:
                if item.metric not in allowed:
                    continue
                existing = node.metrics.get(item.metric)
                if existing is not None and existing.received_at > update.received_at:
                    continue
                node.metrics[item.metric] = _Measurement(
                    metric=item.metric,
                    value=item.value,
                    raw=item.raw if item.raw is not None else item.value,
                    unit=item.unit,
                    quality=item.quality,
                    received_at=update.received_at,
                    raw_unit=item.raw_unit,
                    calibrated=item.calibrated,
                    calibrated_value=item.calibrated_value,
                    calibrated_unit=item.calibrated_unit,
                    calibration_id=item.calibration_id,
                    calibration_version=item.calibration_version,
                    reason=item.reason,
                )

            node.connection_state = ONLINE
            node.last_seen = update.received_at
            node.last_telemetry_seen = update.received_at
            node.last_seq = update.seq
            node.uptime_s = update.uptime_s
            node.firmware_version = update.fw or node.firmware_version
            node.rssi = update.rssi

    def apply_status(self, update: StatusUpdate) -> None:
        with self._lock:
            node = self._nodes.get(update.node_id)
            if node is None:
                LOG.warning("Status for unknown node %s ignored by world state", update.node_id)
                return
            if node.last_seen is not None and update.received_at < node.last_seen:
                return
            node.connection_state = update.state if update.state in _KNOWN_STATES else UNKNOWN
            node.last_seen = update.received_at
            node.last_status_seen = update.received_at
            if update.fw:
                node.firmware_version = update.fw
            if update.ip:
                node.ip = update.ip

    def mark_database_available(self, available: bool) -> None:
        with self._lock:
            self._database_available = available

    def set_urgency_available(self, available: bool) -> None:
        """Advertise the S-10 engine in the snapshot. Results stay on /api/urgency."""
        with self._lock:
            self._urgency_available = available

    def set_forecast_available(self, available: bool) -> None:
        """Advertise the S-17 forecaster. Results stay on /api/forecast."""
        with self._lock:
            self._forecast_available = available

    # ------------------------------------------------------------------
    # Snapshots
    # ------------------------------------------------------------------
    def node(self, node_id: str) -> NodeSnapshot | None:
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                return None
            return _node_snapshot(node, self.clock())

    def nodes_snapshot(self) -> list[NodeSnapshot]:
        with self._lock:
            now = self.clock()
            return [_node_snapshot(self._nodes[nid], now) for nid in self.node_ids]

    def snapshot(self, *, mqtt: MqttSnapshot | None = None) -> WorldSnapshot:
        with self._lock:
            now = self.clock()
            farms = [
                _farm_snapshot(self._nodes[farm_id], now) for farm_id in SUPPORTED_FARM_IDS
            ]
            reservoir_node = self._nodes[self.reservoir_node_id]
            return WorldSnapshot(
                project=PROJECT_NAME,
                version=APP_VERSION,
                timestamp=_epoch(now) or 0,
                mode=self.mode,
                active_pack=self.pack,
                deployment=DeploymentSnapshot(
                    farm_capacity=self.farm_capacity,
                    active_farm_ids=list(self.active_farm_ids),
                    reserved_farm_ids=list(self.reserved_farm_ids),
                    reservoir_node_id=self.reservoir_node_id,
                ),
                mqtt=mqtt or MqttSnapshot(connected=False),
                database=DatabaseSnapshot(connected=self._database_available),
                farms=farms,
                reservoir=ReservoirSnapshot(
                    **_node_snapshot(reservoir_node, now).model_dump(),
                    metrics=_measurements(reservoir_node, now),
                ),
                intelligence=_intelligence(
                    self._urgency_available, self._forecast_available
                ),
            )


def _node_snapshot(node: _Node, now: datetime) -> NodeSnapshot:
    return NodeSnapshot(
        node_id=node.node_id,
        node_type=node.node_type,  # type: ignore[arg-type]
        deployment_status=node.deployment_status,  # type: ignore[arg-type]
        connection_state=node.connection_state,  # type: ignore[arg-type]
        last_seen=_epoch(node.last_seen),
        last_status_seen=_epoch(node.last_status_seen),
        last_telemetry_seen=_epoch(node.last_telemetry_seen),
        seconds_since_last_seen=_age_seconds(now, node.last_seen),
        uptime_s=node.uptime_s,
        firmware_version=node.firmware_version,
        ip=node.ip,
        rssi=node.rssi,
        last_seq=node.last_seq,
        metric_count=len(node.metrics),
    )


def _measurements(node: _Node, now: datetime) -> list[MeasurementSnapshot]:
    snapshots: list[MeasurementSnapshot] = []
    for _, measurement in sorted(node.metrics.items()):
        age = _age_seconds(now, measurement.received_at)
        quality, reason = apply_freshness(measurement.quality, measurement.reason, age)
        snapshots.append(
            MeasurementSnapshot(
                metric=measurement.metric,
                value=measurement.value,
                raw=measurement.raw,
                unit=measurement.unit,
                received_at=_epoch(measurement.received_at),
                age_seconds=age,
                quality=quality,
                calibrated=measurement.calibrated,
                raw_unit=measurement.raw_unit,
                calibrated_value=measurement.calibrated_value,
                calibrated_unit=measurement.calibrated_unit,
                calibration_id=measurement.calibration_id,
                calibration_version=measurement.calibration_version,
                quality_reason=reason,
            )
        )
    return snapshots


def _farm_snapshot(node: _Node, now: datetime) -> FarmSnapshot:
    return FarmSnapshot(
        **_node_snapshot(node, now).model_dump(),
        metrics=_measurements(node, now),
    )


def _intelligence(
    urgency_available: bool = False, forecast_available: bool = False
) -> IntelligenceSnapshot:
    unavailable = FeatureAvailability(available=False, reason="not_implemented")
    urgency = (
        FeatureAvailability(available=True, reason=None)
        if urgency_available
        else unavailable
    )
    forecast = (
        FeatureAvailability(available=True, reason=None)
        if forecast_available
        else unavailable
    )
    return IntelligenceSnapshot(
        decision=unavailable,
        forecast=forecast,
        urgency=urgency,
        alerts=unavailable,
    )


def _load_latest_measurements(session: Session) -> dict[tuple[str, str], _Measurement]:
    """One query: newest row per (node_id, metric)."""
    latest_ts = (
        select(Reading.node_id, Reading.metric, func.max(Reading.ts).label("max_ts"))
        .group_by(Reading.node_id, Reading.metric)
        .subquery()
    )
    stmt = (
        select(Reading)
        .join(
            latest_ts,
            and_(
                Reading.node_id == latest_ts.c.node_id,
                Reading.metric == latest_ts.c.metric,
                Reading.ts == latest_ts.c.max_ts,
            ),
        )
        .order_by(Reading.id.desc())
    )
    found: dict[tuple[str, str], _Measurement] = {}
    for row in session.scalars(stmt):
        key = (row.node_id, row.metric)
        if key in found:
            continue
        found[key] = _Measurement(
            metric=row.metric,
            value=row.value,
            raw=row.raw,
            unit=row.unit,
            quality=row.quality,
            received_at=row.ts,
            raw_unit=row.raw_unit,
            calibrated=bool(row.calibrated),
            calibrated_value=row.calibrated_value,
            calibrated_unit=row.calibrated_unit,
            calibration_id=row.calibration_id,
            calibration_version=row.calibration_version,
            reason=row.quality_reason,
        )
    return found
