"""Persistence and lookup for versioned calibration revisions.

Rules
-----
- One calibration belongs to one node and one sensor.
- Every save creates a new revision. Older revisions stay in the database.
- Creating a revision never rewrites historical readings.
- A new revision applies only to telemetry that is processed after it exists.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from backend.app.calibration import (
    SENSORS,
    CalibrationError,
    CalibrationValues,
    SensorSpec,
    validate_parameters,
)
from backend.app.config import RESERVOIR_NODE_ID, SUPPORTED_FARM_IDS
from backend.app.db import Database
from backend.app.models import Calibration, utcnow

LOG = logging.getLogger("samanvay.calibration")

SENSOR_NODE_TYPES: dict[str, str] = {spec.sensor: spec.node_type for spec in SENSORS.values()}


@dataclass(frozen=True)
class CalibrationRecord:
    """A stored revision, detached from the SQLAlchemy session."""

    id: str
    node_id: str
    sensor: str
    metric: str
    version: int
    method: str
    parameters: dict[str, float]
    created_at: datetime
    is_active: bool
    activated_at: datetime | None = None
    extra: dict[str, object] = field(default_factory=dict)


def node_type_of(node_id: str) -> str | None:
    if node_id == RESERVOIR_NODE_ID:
        return "reservoir"
    if node_id in SUPPORTED_FARM_IDS:
        return "farm"
    return None


def validate_node_and_sensor(node_id: str, sensor: str) -> SensorSpec:
    node_type = node_type_of(node_id)
    if node_type is None:
        raise CalibrationError("unknown_node", f"Unknown node ID: {node_id}")
    spec = SENSORS.get(sensor)
    if spec is None:
        raise CalibrationError(
            "unsupported_sensor",
            f"Unknown sensor {sensor!r}. Supported sensors: {', '.join(SENSORS)}.",
        )
    if spec.node_type != node_type:
        raise CalibrationError(
            "unsupported_sensor",
            f"Node {node_id} is a {node_type} node and has no {sensor!r} sensor.",
        )
    return spec


def _to_record(row: Calibration) -> CalibrationRecord:
    return CalibrationRecord(
        id=row.id,
        node_id=row.node_id,
        sensor=row.sensor,
        metric=row.metric,
        version=row.version,
        method=row.method,
        parameters={key: float(value) for key, value in dict(row.parameters).items()},
        created_at=row.created_at,
        is_active=bool(row.is_active),
        activated_at=row.activated_at,
    )


class CalibrationService:
    """Create, activate and look up calibration revisions."""

    def __init__(
        self, database: Database, *, clock: Callable[[], datetime] = utcnow
    ) -> None:
        self.database = database
        self.clock = clock

    # ------------------------------------------------------------------
    def create_revision(
        self,
        *,
        node_id: str,
        sensor: str,
        parameters: Mapping[str, float],
        activate: bool = False,
    ) -> CalibrationRecord:
        """Validate and persist one new revision. Raises CalibrationError."""
        spec = validate_node_and_sensor(node_id, sensor)
        clean = {name: float(value) for name, value in dict(parameters).items()}
        validate_parameters(sensor, clean)

        now = self.clock()
        with self.database.session() as session:
            current_max = session.scalar(
                select(func.max(Calibration.version)).where(
                    Calibration.node_id == node_id,
                    Calibration.sensor == sensor,
                )
            )
            version = int(current_max or 0) + 1
            calibration_id = f"cal-{node_id}-{sensor}-v{version}"
            row = Calibration(
                id=calibration_id,
                node_id=node_id,
                sensor=sensor,
                metric=spec.metric,
                version=version,
                method=spec.method,
                parameters=clean,
                created_at=now,
                is_active=False,
            )
            session.add(row)
            if activate:
                self._deactivate_others(session, node_id, sensor, now)
                row.is_active = True
                row.activated_at = now
            try:
                session.flush()
            except IntegrityError as exc:  # concurrent revision, asked to retry
                raise CalibrationError(
                    "revision_conflict", "Another revision was saved at the same time. Retry."
                ) from exc
            record = _to_record(row)

        LOG.info(
            "Calibration created: %s node=%s sensor=%s version=%s active=%s",
            record.id,
            record.node_id,
            record.sensor,
            record.version,
            record.is_active,
        )
        return record

    # ------------------------------------------------------------------
    def activate(self, calibration_id: str) -> CalibrationRecord:
        """Make one stored revision active for its node and sensor."""
        now = self.clock()
        with self.database.session() as session:
            row = session.get(Calibration, calibration_id)
            if row is None:
                raise CalibrationError(
                    "unknown_calibration", f"Unknown calibration ID: {calibration_id}"
                )
            self._deactivate_others(session, row.node_id, row.sensor, now)
            row.is_active = True
            if row.activated_at is None:
                row.activated_at = now
            session.flush()
            record = _to_record(row)

        LOG.info("Calibration activated: %s", record.id)
        return record

    # ------------------------------------------------------------------
    def list_revisions(
        self, *, node_id: str | None = None, sensor: str | None = None
    ) -> list[CalibrationRecord]:
        statement = select(Calibration)
        if node_id is not None:
            statement = statement.where(Calibration.node_id == node_id)
        if sensor is not None:
            statement = statement.where(Calibration.sensor == sensor)
        statement = statement.order_by(
            Calibration.node_id,
            Calibration.sensor,
            Calibration.version.desc(),
        )
        with self.database.session() as session:
            return [_to_record(row) for row in session.scalars(statement)]

    # ------------------------------------------------------------------
    def active_for_node(self, node_id: str) -> dict[str, CalibrationValues]:
        """Active revision per sensor for one node, keyed by sensor name."""
        with self.database.session() as session:
            rows = list(
                session.scalars(
                    select(Calibration).where(
                        Calibration.node_id == node_id,
                        Calibration.is_active.is_(True),
                    )
                )
            )
        return {
            row.sensor: CalibrationValues(
                calibration_id=row.id,
                version=row.version,
                sensor=row.sensor,
                method=row.method,
                parameters={key: float(value) for key, value in dict(row.parameters).items()},
            )
            for row in rows
        }

    def active_for_sensor(self, node_id: str, sensor: str) -> CalibrationRecord | None:
        with self.database.session() as session:
            row = session.scalar(
                select(Calibration).where(
                    Calibration.node_id == node_id,
                    Calibration.sensor == sensor,
                    Calibration.is_active.is_(True),
                )
            )
            return _to_record(row) if row is not None else None

    # ------------------------------------------------------------------
    @staticmethod
    def _deactivate_others(
        session, node_id: str, sensor: str, now: datetime
    ) -> None:  # noqa: ANN001 - SQLAlchemy session
        for other in session.scalars(
            select(Calibration).where(
                Calibration.node_id == node_id,
                Calibration.sensor == sensor,
                Calibration.is_active.is_(True),
            )
        ):
            other.is_active = False
            other.activated_at = other.activated_at or now


def revision_ids(records: Iterable[CalibrationRecord]) -> list[str]:
    """Small helper used by tests and reports."""
    return [record.id for record in records]
