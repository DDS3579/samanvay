"""Node health view built from the live snapshot.

Connectivity, telemetry freshness and sensor quality stay separate facts.
The derived `health` label is a display convenience; the facts behind it are
always returned too.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from backend.app.alert_rules import ALERT_NODE_OFFLINE, ALERT_STALE_DATA
from backend.app.api.models import WorldSnapshot
from backend.app.calibration import (
    FRESHNESS_THRESHOLD_S,
    QUALITY_MISSING,
    QUALITY_OUT_OF_RANGE,
    QUALITY_SENSOR_ERROR,
    QUALITY_STALE,
    QUALITY_UNCALIBRATED,
    QUALITY_VALID,
)

HEALTH_HEALTHY = "healthy"
HEALTH_ATTENTION = "attention"
HEALTH_STALE = "stale"
HEALTH_OFFLINE = "offline"
HEALTH_RESERVED = "reserved"
HEALTH_UNKNOWN = "unknown"

FAULT_QUALITIES = {QUALITY_MISSING, QUALITY_OUT_OF_RANGE, QUALITY_SENSOR_ERROR}

QUALITY_ORDER = (
    QUALITY_VALID,
    QUALITY_UNCALIBRATED,
    QUALITY_STALE,
    QUALITY_MISSING,
    QUALITY_OUT_OF_RANGE,
    QUALITY_SENSOR_ERROR,
)

WORST_ORDER = {
    QUALITY_VALID: 0,
    QUALITY_UNCALIBRATED: 1,
    QUALITY_STALE: 2,
    QUALITY_MISSING: 3,
    QUALITY_OUT_OF_RANGE: 4,
    QUALITY_SENSOR_ERROR: 5,
}


@dataclass(frozen=True)
class NodeHealthView:
    node_id: str
    node_type: str
    deployment_status: str
    connection_state: str
    health: str
    last_contact_at: int | None
    last_telemetry_at: int | None
    last_status_at: int | None
    telemetry_age_seconds: float | None
    telemetry_freshness: str
    firmware_version: str | None
    ip: str | None
    rssi: int | None
    uptime_s: int | None
    last_seq: int | None
    metric_quality: dict[str, int]
    worst_quality: str | None
    calibrated_metric_count: int
    open_alert: str | None
    reasons: list[str]
    provenance: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "node_type": self.node_type,
            "deployment_status": self.deployment_status,
            "connection_state": self.connection_state,
            "health": self.health,
            "last_contact_at": self.last_contact_at,
            "last_telemetry_at": self.last_telemetry_at,
            "last_status_at": self.last_status_at,
            "telemetry_age_seconds": self.telemetry_age_seconds,
            "telemetry_freshness": self.telemetry_freshness,
            "firmware_version": self.firmware_version,
            "ip": self.ip,
            "rssi": self.rssi,
            "uptime_s": self.uptime_s,
            "last_seq": self.last_seq,
            "metric_quality": self.metric_quality,
            "worst_quality": self.worst_quality,
            "calibrated_metric_count": self.calibrated_metric_count,
            "open_alert": self.open_alert,
            "reasons": self.reasons,
            "provenance": self.provenance,
            "freshness_threshold_s": FRESHNESS_THRESHOLD_S,
        }


def _worst(qualities: list[str]) -> str | None:
    if not qualities:
        return None
    return max(qualities, key=lambda quality: WORST_ORDER.get(quality, 9))


def build_node_health(
    snapshot: WorldSnapshot,
    *,
    now_epoch: float,
    open_alerts: dict[str, str] | None = None,
    provenance: str = "unknown",
) -> list[NodeHealthView]:
    """One health view per node, in registry order."""
    open_alerts = open_alerts or {}
    nodes = [*snapshot.farms]
    if snapshot.reservoir is not None:
        nodes.append(snapshot.reservoir)

    views: list[NodeHealthView] = []
    for node in nodes:
        quality_counts = {quality: 0 for quality in QUALITY_ORDER}
        qualities: list[str] = []
        calibrated = 0
        for metric in node.metrics:
            quality = metric.quality if metric.quality in quality_counts else QUALITY_VALID
            quality_counts[quality] += 1
            qualities.append(quality)
            if metric.calibrated:
                calibrated += 1

        telemetry_at = node.last_telemetry_seen or node.last_seen
        age = (
            round(max(0.0, now_epoch - telemetry_at), 1)
            if telemetry_at is not None
            else None
        )
        freshness = (
            "unknown"
            if age is None
            else ("stale" if age > FRESHNESS_THRESHOLD_S else "fresh")
        )
        worst = _worst(qualities)
        open_alert = open_alerts.get(node.node_id)
        reasons: list[str] = []

        if node.deployment_status == "reserved":
            health = HEALTH_RESERVED
            reasons.append("reserved")
        elif node.connection_state == "offline":
            health = HEALTH_OFFLINE
            reasons.append(ALERT_NODE_OFFLINE)
        elif telemetry_at is None:
            health = HEALTH_UNKNOWN
            reasons.append("no_telemetry")
        elif age is not None and age > FRESHNESS_THRESHOLD_S:
            health = HEALTH_STALE
            reasons.append(ALERT_STALE_DATA)
        elif any(
            count > 0 and quality in FAULT_QUALITIES
            for quality, count in quality_counts.items()
        ):
            health = HEALTH_ATTENTION
            reasons.extend(
                f"sensor_fault:{quality}"
                for quality, count in quality_counts.items()
                if count > 0 and quality in FAULT_QUALITIES
            )
        elif open_alert is not None:
            health = HEALTH_ATTENTION
            reasons.append(f"open_alert:{open_alert}")
        else:
            health = HEALTH_HEALTHY

        if open_alert is not None and open_alert not in reasons:
            reasons.append(f"open_alert:{open_alert}")
        if not node.metrics and node.deployment_status != "reserved":
            reasons.append("no_measurements")

        views.append(
            NodeHealthView(
                node_id=node.node_id,
                node_type=node.node_type,
                deployment_status=node.deployment_status,
                connection_state=node.connection_state,
                health=health,
                last_contact_at=node.last_seen,
                last_telemetry_at=telemetry_at,
                last_status_at=node.last_status_seen,
                telemetry_age_seconds=age,
                telemetry_freshness=freshness,
                firmware_version=node.firmware_version,
                ip=node.ip,
                rssi=node.rssi,
                uptime_s=node.uptime_s,
                last_seq=node.last_seq,
                metric_quality=quality_counts,
                worst_quality=worst,
                calibrated_metric_count=calibrated,
                open_alert=open_alert,
                reasons=reasons,
                provenance=provenance,
            )
        )
    return views
