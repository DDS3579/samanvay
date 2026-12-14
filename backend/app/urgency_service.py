"""Urgency service: input preparation for the pure S-10 engine.

The service reads the existing S-08 measurement data and the S-09 world state,
then calls `backend.app.engine.urgency`. It never invents a value, never turns a
score into a command and never renormalises weights for missing components.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import select

from backend.app.calibration import FRESHNESS_THRESHOLD_S, QUALITY_STALE, QUALITY_VALID
from backend.app.db import Database
from backend.app.engine.urgency import (
    METHOD_LINEAR_30M,
    STATUS_SCORED,
    MoistureObservation,
    MoistureSample,
    UrgencyPolicy,
    UrgencyResult,
    WateringEvent,
    evaluate_urgency,
)
from backend.app.models import CommandRecord, Reading, utcnow
from backend.app.pack_config import load_urgency_policy
from backend.app.state import WorldState

LOG = logging.getLogger("samanvay.urgency")

WINDOW_S = 30 * 60.0
SOIL_METRIC = "soil_raw"


class EventSink(Protocol):
    def publish(self, event: str, data: Mapping[str, Any]) -> bool: ...


def _epoch(value: datetime) -> float:
    return float(value.replace(tzinfo=UTC).timestamp())


def _naive(epoch_seconds: float) -> datetime:
    return datetime.fromtimestamp(epoch_seconds, UTC).replace(tzinfo=None)


@dataclass(frozen=True)
class _WateringLookup:
    event: WateringEvent | None
    reason: str | None


class UrgencyService:
    """Builds urgency inputs and caches the latest deterministic result set."""

    def __init__(
        self,
        database: Database,
        state: WorldState,
        *,
        clock=utcnow,  # noqa: ANN001 - Callable[[], datetime]
        events: EventSink | None = None,
        hardware: str = "unknown",
    ) -> None:
        self.database = database
        self.state = state
        self.clock = clock
        self.events = events
        self.hardware = hardware
        self._lock = threading.RLock()
        self._latest: dict[str, Any] = self._empty_payload(self._now())
        self._signature: str | None = None

    # ------------------------------------------------------------------
    # Public reads
    # ------------------------------------------------------------------
    @property
    def provenance(self) -> str:
        return self.hardware if self.hardware in ("real", "sim", "mixed") else "unknown"

    def policy(self) -> UrgencyPolicy:
        return load_urgency_policy(self.state.pack)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._latest)

    def node_snapshot(self, node_id: str) -> dict[str, Any] | None:
        payload = self.snapshot()
        for node in payload["nodes"]:
            if node["node_id"] == node_id:
                return node
        return None

    # ------------------------------------------------------------------
    # Evaluation
    # ------------------------------------------------------------------
    def evaluate_all(self, now: float | None = None) -> dict[str, Any]:
        evaluated_at = self._now() if now is None else now
        policy = self.policy()
        snapshot = self.state.snapshot()
        nodes: list[dict[str, Any]] = []
        for farm in snapshot.farms:
            result = self._evaluate_farm(farm, policy, evaluated_at)
            nodes.append(result.as_dict())

        return {
            "generated_at": int(evaluated_at),
            "active_pack": self.state.pack,
            "method": METHOD_LINEAR_30M,
            "provenance": self.provenance,
            "policy": policy.as_dict(),
            "count": len(nodes),
            "scored_count": sum(1 for node in nodes if node["status"] == STATUS_SCORED),
            "nodes": nodes,
        }

    def refresh(self, node_id: str | None = None) -> dict[str, Any]:
        """Recompute and broadcast only when the result actually changed."""
        try:
            payload = self.evaluate_all()
        except Exception:  # noqa: BLE001 - a refresh must never break ingest
            LOG.exception("Urgency evaluation failed for %s", node_id or "all nodes")
            return self.snapshot()

        signature = self._signature_of(payload)
        changed = False
        with self._lock:
            changed = signature != self._signature
            self._signature = signature
            self._latest = payload

        if changed and self.events is not None:
            try:
                self.events.publish(
                    "urgency_update",
                    {
                        "generated_at": payload["generated_at"],
                        "active_pack": payload["active_pack"],
                        "method": payload["method"],
                        "provenance": payload["provenance"],
                        "count": payload["count"],
                        "scored_count": payload["scored_count"],
                        "nodes": payload["nodes"],
                    },
                )
            except Exception:  # noqa: BLE001 - events must never break ingest
                LOG.exception("Urgency event publish failed")
        return payload

    # ------------------------------------------------------------------
    # Input preparation
    # ------------------------------------------------------------------
    def _evaluate_farm(self, farm, policy: UrgencyPolicy, now: float) -> UrgencyResult:  # noqa: ANN001
        node_id = farm.node_id
        if farm.deployment_status == "reserved":
            return evaluate_urgency(
                node_id=node_id,
                deployment_status="reserved",
                node_online=False,
                now=now,
                moisture=MoistureObservation(None, "%", "missing", False, None),
                policy=policy,
                provenance=self.provenance,
            )

        moisture = self._moisture(farm)
        samples = self._samples(node_id, now)
        watering = self._watering(node_id)
        return evaluate_urgency(
            node_id=node_id,
            deployment_status="active",
            node_online=farm.connection_state == "online",
            now=now,
            moisture=moisture,
            samples=samples,
            watering=watering.event,
            rain=None,  # No trustworthy rain-probability source exists yet (S-19).
            policy=policy,
            provenance=self.provenance,
        )

    @staticmethod
    def _moisture(farm) -> MoistureObservation:  # noqa: ANN001
        metric = next((item for item in farm.metrics if item.metric == SOIL_METRIC), None)
        if metric is None:
            return MoistureObservation(None, "%", "missing", False, None)
        quality = metric.quality
        if (
            quality == QUALITY_VALID
            and metric.age_seconds is not None
            and metric.age_seconds > FRESHNESS_THRESHOLD_S
        ):
            quality = QUALITY_STALE
        return MoistureObservation(
            value=metric.calibrated_value if metric.calibrated else None,
            unit=metric.calibrated_unit or metric.unit,
            quality=quality,
            calibrated=bool(metric.calibrated),
            received_at=(
                None if metric.received_at is None else float(metric.received_at)
            ),
            calibration_id=metric.calibration_id,
            calibration_version=metric.calibration_version,
        )

    def _samples(self, node_id: str, now: float) -> list[MoistureSample]:
        """Valid calibrated readings in the last 30 minutes, one calibration."""
        start = _naive(now - WINDOW_S)
        end = _naive(now)
        try:
            with self.database.session() as session:
                rows = list(
                    session.scalars(
                        select(Reading)
                        .where(
                            Reading.node_id == node_id,
                            Reading.metric == SOIL_METRIC,
                            Reading.ts >= start,
                            Reading.ts <= end,
                            Reading.calibrated.is_(True),
                            Reading.quality == QUALITY_VALID,
                            Reading.value.is_not(None),
                        )
                        .order_by(Reading.ts, Reading.id)
                    )
                )
        except Exception:  # noqa: BLE001 - a trend failure is reported, not faked
            LOG.exception("Urgency trend query failed for %s", node_id)
            return []
        if not rows:
            return []

        # Never merge two calibration revisions into one slope.
        latest = rows[-1]
        same_revision = [
            row
            for row in rows
            if row.calibration_id == latest.calibration_id
            and row.calibration_version == latest.calibration_version
        ]
        return [
            MoistureSample(ts=_epoch(row.ts), value=float(row.value))
            for row in same_revision
            if row.value is not None
        ]

    def _watering(self, node_id: str) -> _WateringLookup:
        """Verified completion only: an acknowledgement with state `done`."""
        try:
            with self.database.session() as session:
                row = session.scalars(
                    select(CommandRecord)
                    .where(
                        CommandRecord.node_id == node_id,
                        CommandRecord.actuator == "pump",
                        CommandRecord.command == "on",
                        CommandRecord.state == "done",
                    )
                    .order_by(CommandRecord.updated.desc(), CommandRecord.ts.desc())
                    .limit(1)
                ).first()
        except Exception:  # noqa: BLE001 - reported as unavailable
            LOG.exception("Urgency watering history query failed for %s", node_id)
            return _WateringLookup(None, "query_failed")
        if row is None:
            return _WateringLookup(None, "no_verified_completion")
        return _WateringLookup(
            WateringEvent(
                completed_at=_epoch(row.updated),
                command_id=row.cmd_id,
                evidence="command_ack_done",
            ),
            None,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _now(self) -> float:
        return _epoch(self.clock())

    @staticmethod
    def _empty_payload(now: float) -> dict[str, Any]:
        return {
            "generated_at": int(now),
            "active_pack": "",
            "method": METHOD_LINEAR_30M,
            "provenance": "unknown",
            "policy": None,
            "count": 0,
            "scored_count": 0,
            "nodes": [],
        }

    @staticmethod
    def _signature_of(payload: dict[str, Any]) -> str:
        """Change detector that ignores the generated timestamp."""
        import json

        return json.dumps(
            {
                "pack": payload.get("active_pack"),
                "nodes": payload.get("nodes"),
            },
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
