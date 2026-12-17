"""MQTT contract v1.0 topic helpers for the simulator."""

from __future__ import annotations

HEARTBEAT_TOPIC = "samanvay/system/heartbeat"

QOS_TELEMETRY = 0
QOS_STATUS = 1
QOS_COMMAND = 1
QOS_ACK = 1
QOS_HEARTBEAT = 0


def telemetry_topic(node_id: str) -> str:
    return f"samanvay/irrigation/{node_id}/telemetry"


def status_topic(node_id: str) -> str:
    return f"samanvay/irrigation/{node_id}/status"


def command_topic(node_id: str) -> str:
    return f"samanvay/irrigation/{node_id}/cmd"


def ack_topic(node_id: str) -> str:
    return f"samanvay/irrigation/{node_id}/ack"
