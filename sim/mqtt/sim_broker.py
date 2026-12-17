"""Dedicated simulation broker isolation (S-13).

The simulation broker must bind only to loopback on port 18884 (default).
Any attempt to initialise a simulation client against another host or port,
including the production broker port 1883, fails closed.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

APPROVED_SIM_HOST = "127.0.0.1"
APPROVED_SIM_PORT = 18884
PRODUCTION_PORT = 1883
PRODUCTION_HOSTS = frozenset({"0.0.0.0", "::", ""})


class SimBrokerError(RuntimeError):
    """The requested broker endpoint is not the approved simulation broker."""


def validate_sim_broker(host: str, port: int) -> tuple[str, int]:
    clean_host = (host or "").strip()
    if clean_host != APPROVED_SIM_HOST:
        raise SimBrokerError(
            "Simulation MQTT must connect to loopback "
            f"{APPROVED_SIM_HOST} only, got {host!r}. "
            "Production brokers are never used by the simulator."
        )
    try:
        clean_port = int(port)
    except (TypeError, ValueError) as exc:
        raise SimBrokerError(f"Simulation MQTT port is not an integer: {port!r}.") from exc
    if clean_port == PRODUCTION_PORT:
        raise SimBrokerError(
            "Simulation MQTT refuses the production port 1883. Use 18884."
        )
    if clean_port != APPROVED_SIM_PORT:
        raise SimBrokerError(
            f"Simulation MQTT must use the approved port {APPROVED_SIM_PORT}, got {clean_port}."
        )
    return clean_host, clean_port


@dataclass(frozen=True)
class SimBrokerConfig:
    host: str = APPROVED_SIM_HOST
    port: int = APPROVED_SIM_PORT
    username: str = "sim"
    password: str = field(default="", repr=False)
    keepalive: int = 30
    protocol: str = "3.1.1"

    def __post_init__(self) -> None:
        host, port = validate_sim_broker(self.host, self.port)
        object.__setattr__(self, "host", host)
        object.__setattr__(self, "port", port)
        if not self.username or self.username.strip().lower() == "core":
            raise SimBrokerError(
                "Simulation MQTT must use the dedicated simulator account, never 'core'."
            )

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        load_env_file: bool = True,
    ) -> SimBrokerConfig:
        if env is None:
            if load_env_file:
                try:
                    from dotenv import load_dotenv

                    load_dotenv()
                except ImportError:  # pragma: no cover
                    pass
            env = os.environ
        username = (env.get("MQTT_SIM_USER") or "").strip()
        password = (env.get("MQTT_SIM_PASSWORD") or "").strip()
        if not username:
            raise SimBrokerError(
                "MQTT_SIM_USER is not set. Use the dedicated simulator account."
            )
        if not password:
            raise SimBrokerError(
                "MQTT_SIM_PASSWORD is not set. Do not use the core MQTT account."
            )
        host = (env.get("MQTT_SIM_HOST") or APPROVED_SIM_HOST).strip()
        try:
            port = int((env.get("MQTT_SIM_PORT") or str(APPROVED_SIM_PORT)).strip())
        except ValueError as exc:
            raise SimBrokerError("MQTT_SIM_PORT must be an integer.") from exc
        validate_sim_broker(host, port)
        protocol = (env.get("MQTT_PROTOCOL") or "3.1.1").strip()
        if protocol not in ("3.1", "3.1.1"):
            raise SimBrokerError(f"Unsupported MQTT_PROTOCOL {protocol!r}.")
        return cls(
            host=host,
            port=port,
            username=username,
            password=password,
            protocol=protocol,
            keepalive=int((env.get("MQTT_KEEPALIVE") or "30").strip() or 30),
        )


def default_sim_client_factory(config: SimBrokerConfig):
    """Build a paho client for the simulation broker only (never the core bridge)."""
    import paho.mqtt.client as mqtt
    from paho.mqtt.client import CallbackAPIVersion

    host, port = validate_sim_broker(config.host, config.port)

    def factory(client_id: str):
        client = mqtt.Client(
            callback_api_version=CallbackAPIVersion.VERSION2,
            client_id=client_id,
            protocol=mqtt.MQTTv311 if config.protocol == "3.1.1" else mqtt.MQTTv31,
        )
        client.username_pw_set(config.username, config.password)
        # The client connects only to the validated loopback simulation broker.
        client.connect_async(host, port, keepalive=config.keepalive)
        return client

    return factory
