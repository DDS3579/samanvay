from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


FarmNodeId = Literal["farm_a", "farm_b", "farm_c", "farm_d"]

RejectReason = Literal[
    "bad_format",
    "max_duration",
    "lockout",
    "unknown_actuator",
]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# =====================================
# FARM TELEMETRY
# =====================================

class FarmTelemetry(ContractModel):
    v: Literal[1]
    node_id: FarmNodeId
    seq: int = Field(ge=0)
    uptime_s: int = Field(ge=0)

    soil_raw: int | None = Field(ge=0, le=4095)
    soil_temp_c: float | None = Field(ge=-10, le=60)
    air_temp_c: float | None = Field(ge=-10, le=60)
    humidity_pct: float | None = Field(ge=0, le=100)

    pump_on: bool
    rssi: int
    fw: str = Field(min_length=1)
    err: list[str]


# =====================================
# RESERVOIR TELEMETRY
# =====================================

class ReservoirTelemetry(ContractModel):
    v: Literal[1]
    node_id: Literal["reservoir"]
    seq: int = Field(ge=0)
    uptime_s: int = Field(ge=0)

    dist_cm: float | None = Field(ge=20, le=400)
    lux: float | None = Field(ge=0, le=65535)
    rain_raw: int | None = Field(ge=0, le=4095)

    rssi: int
    fw: str = Field(min_length=1)
    err: list[str]


# =====================================
# ACTUATOR COMMAND
# =====================================

class CommandMessage(ContractModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "allOf": [
                {
                    "if": {
                        "properties": {
                            "command": {"const": "on"}
                        },
                        "required": ["command"]
                    },
                    "then": {
                        "required": ["duration_s"],
                        "properties": {
                            "duration_s": {
                                "type": "integer",
                                "minimum": 1,
                                "maximum": 60
                            }
                        }
                    }
                }
            ]
        }
    )

    v: Literal[1]
    cmd_id: str = Field(min_length=1)
    node_id: FarmNodeId
    actuator: Literal["pump"]
    command: Literal["on", "off"]

    duration_s: int | None = Field(
        default=None,
        ge=1,
        le=60
    )

    @model_validator(mode="after")
    def validate_duration(self):
        if self.command == "on" and self.duration_s is None:
            raise ValueError(
                "ON commands must include duration_s"
            )
        return self


# =====================================
# COMMAND ACKNOWLEDGEMENT
# =====================================

class AcknowledgementMessage(ContractModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "allOf": [
                {
                    "if": {
                        "properties": {
                            "state": {"const": "rejected"}
                        },
                        "required": ["state"]
                    },
                    "then": {
                        "required": ["reason"]
                    }
                }
            ]
        }
    )

    v: Literal[1]
    cmd_id: str = Field(min_length=1)
    node_id: FarmNodeId

    state: Literal[
        "received",
        "started",
        "done",
        "rejected",
        "expired"
    ]

    pump_on: bool
    reason: RejectReason | None = None

    @model_validator(mode="after")
    def validate_rejection(self):
        if self.state == "rejected" and self.reason is None:
            raise ValueError(
                "Rejected acknowledgement must include reason"
            )
        return self


# =====================================
# NODE STATUS
# =====================================

class NodeStatus(ContractModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "allOf": [
                {
                    "if": {
                        "properties": {
                            "state": {"const": "online"}
                        },
                        "required": ["state"]
                    },
                    "then": {
                        "required": ["fw", "ip"]
                    }
                }
            ]
        }
    )

    v: Literal[1]
    state: Literal["online", "offline"]

    fw: str | None = None
    ip: str | None = None

    @model_validator(mode="after")
    def validate_online_status(self):
        if self.state == "online" and (not self.fw or not self.ip):
            raise ValueError(
                "Online status requires firmware and IP address"
            )
        return self


# =====================================
# SYSTEM HEARTBEAT
# =====================================

class HeartbeatMessage(ContractModel):
    v: Literal[1]
    seq: int = Field(ge=0)