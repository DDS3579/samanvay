"""Environment configuration for the Samanvay backend."""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_DB_PATH = "data/samanvay.db"

PROJECT_NAME = "Samanvay"
APP_VERSION = "0.1.0"

# Single source of truth for deployment identities (contract v1.0).
SUPPORTED_FARM_IDS: tuple[str, ...] = ("farm_a", "farm_b", "farm_c", "farm_d")
RESERVOIR_NODE_ID = "reservoir"
FARM_CAPACITY = 4
DEFAULT_ACTIVE_FARM_IDS: tuple[str, ...] = ("farm_a", "farm_b")
DEFAULT_PACK = "irrigation"
DEFAULT_MODE = "observe"
MODES: tuple[str, ...] = ("observe", "auto", "manual")

# Browser origins allowed to call the REST API. The dashboard runs on a
# different port than the API, so the browser needs CORS to read responses.
DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
)


class ConfigurationError(RuntimeError):
    """Raised when the backend configuration is unusable."""


@dataclass(frozen=True)
class Settings:
    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8000

    mqtt_host: str = "127.0.0.1"
    mqtt_port: int = 1883
    mqtt_user: str = "core"
    mqtt_password: str = field(default="", repr=False)
    mqtt_keepalive: int = 30
    mqtt_heartbeat_interval_s: int = 5
    mqtt_protocol: str = "3.1.1"

    db_path: Path = REPO_ROOT / DEFAULT_DB_PATH
    log_level: str = "INFO"

    farm_capacity: int = FARM_CAPACITY
    active_farm_ids: tuple[str, ...] = DEFAULT_ACTIVE_FARM_IDS
    reservoir_node_id: str = RESERVOIR_NODE_ID
    pack: str = DEFAULT_PACK
    mode: str = DEFAULT_MODE

    ws_state_interval_s: float = 2.0
    ws_queue_size: int = 100

    # Deployment provenance, from HARDWARE. "unknown" when not configured.
    hardware: str = "unknown"
    # How often the alert engine re-checks time-dependent conditions.
    alert_evaluation_interval_s: float = 5.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "active_farm_ids", parse_active_farm_ids(self.active_farm_ids))
        if not 1 <= int(self.farm_capacity) <= FARM_CAPACITY:
            raise ConfigurationError(
                f"FARM_CAPACITY must be between 1 and {FARM_CAPACITY}, got {self.farm_capacity}."
            )
        if len(self.active_farm_ids) > self.farm_capacity:
            raise ConfigurationError(
                "ACTIVE_FARM_IDS has more entries than FARM_CAPACITY allows "
                f"({len(self.active_farm_ids)} > {self.farm_capacity})."
            )
        if self.mode not in MODES:
            raise ConfigurationError(
                f"Unsupported DEFAULT_MODE {self.mode!r}. Supported values: {', '.join(MODES)}."
            )
        if not str(self.pack).strip():
            raise ConfigurationError("PACK must not be empty.")
        if float(self.ws_state_interval_s) <= 0:
            raise ConfigurationError("WS_STATE_INTERVAL_S must be greater than zero.")
        if int(self.ws_queue_size) < 1:
            raise ConfigurationError("WS_QUEUE_SIZE must be at least 1.")
        if float(self.alert_evaluation_interval_s) <= 0:
            raise ConfigurationError("ALERT_EVALUATION_INTERVAL_S must be greater than zero.")
    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        load_env_file: bool = True,
    ) -> Settings:
        if env is None:
            if load_env_file:
                try:
                    from dotenv import load_dotenv

                    load_dotenv()
                except ImportError:  # pragma: no cover - dependency is declared
                    pass
            env = os.environ

        password = (env.get("MQTT_PASSWORD") or "").strip()
        if not password:
            raise ConfigurationError(
                "MQTT_PASSWORD is not set. Add the core MQTT account password "
                "to the .env file (MQTT_USER/MQTT_PASSWORD). "
                "The backend must not use the simulator account."
            )
        user = (env.get("MQTT_USER") or "").strip()
        if not user:
            raise ConfigurationError(
                "MQTT_USER is not set. Set the core MQTT account username "
                "in the .env file, for example MQTT_USER=core."
            )

        protocol = (env.get("MQTT_PROTOCOL") or "3.1.1").strip()
        if protocol not in ("3.1", "3.1.1"):
            raise ConfigurationError(
                f"Unsupported MQTT_PROTOCOL {protocol!r}. Supported values: 3.1, 3.1.1."
            )

        return cls(
            app_env=(env.get("APP_ENV") or "development").strip(),
            app_host=(env.get("APP_HOST") or "127.0.0.1").strip(),
            app_port=_env_int(env, "APP_PORT", 8000),
            mqtt_host=(env.get("MQTT_HOST") or "127.0.0.1").strip(),
            mqtt_port=_env_int(env, "MQTT_PORT", 1883),
            mqtt_user=user,
            mqtt_password=password,
            mqtt_keepalive=_env_int(env, "MQTT_KEEPALIVE", 30),
            mqtt_heartbeat_interval_s=_env_int(env, "MQTT_HEARTBEAT_INTERVAL_S", 5),
            mqtt_protocol=protocol,
            db_path=resolve_db_path(env.get("DB_PATH") or DEFAULT_DB_PATH),
            log_level=(env.get("LOG_LEVEL") or "INFO").strip().upper(),
            farm_capacity=_env_int(env, "FARM_CAPACITY", FARM_CAPACITY),
            active_farm_ids=_env_active_farms(env),
            reservoir_node_id=(env.get("RESERVOIR_NODE_ID") or RESERVOIR_NODE_ID).strip(),
            pack=(env.get("PACK") or DEFAULT_PACK).strip(),
            mode=(env.get("DEFAULT_MODE") or DEFAULT_MODE).strip().lower(),
            ws_state_interval_s=_env_float(env, "WS_STATE_INTERVAL_S", 2.0),
            ws_queue_size=_env_int(env, "WS_QUEUE_SIZE", 100),
            hardware=_env_hardware(env),
            alert_evaluation_interval_s=_env_float(
                env, "ALERT_EVALUATION_INTERVAL_S", 5.0
            ),
        )


def _env_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return int(str(raw).strip())
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer, got {raw!r}.") from exc


def _env_float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return float(str(raw).strip())
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a number, got {raw!r}.") from exc


def _env_hardware(env: Mapping[str, str]) -> str:
    """Deployment provenance. Anything not recognised stays unknown."""
    raw = (env.get("HARDWARE") or "").strip().lower()
    if raw in ("real", "sim", "mixed"):
        return raw
    return "unknown"


def _env_active_farms(env: Mapping[str, str]) -> tuple[str, ...]:
    raw = env.get("ACTIVE_FARM_IDS")
    if raw is None or str(raw).strip() == "":
        return DEFAULT_ACTIVE_FARM_IDS
    return parse_active_farm_ids(str(raw))


def parse_active_farm_ids(raw: str | Iterable[str]) -> tuple[str, ...]:
    """Validate and normalise the active farm list."""
    items = (
        [part.strip() for part in raw.split(",")]
        if isinstance(raw, str)
        else [str(part).strip() for part in raw]
    )
    farm_ids = tuple(item for item in items if item)
    if not farm_ids:
        raise ConfigurationError("ACTIVE_FARM_IDS is empty. Configure at least one active farm.")
    unknown = [farm_id for farm_id in farm_ids if farm_id not in SUPPORTED_FARM_IDS]
    if unknown:
        raise ConfigurationError(
            f"ACTIVE_FARM_IDS contains unsupported farm IDs: {', '.join(unknown)}. "
            f"Supported IDs: {', '.join(SUPPORTED_FARM_IDS)}."
        )
    duplicates = sorted({farm_id for farm_id in farm_ids if farm_ids.count(farm_id) > 1})
    if duplicates:
        raise ConfigurationError(
            f"ACTIVE_FARM_IDS contains duplicate farm IDs: {', '.join(duplicates)}."
        )
    if len(farm_ids) > FARM_CAPACITY:
        raise ConfigurationError(
            f"ACTIVE_FARM_IDS has {len(farm_ids)} entries but capacity is {FARM_CAPACITY}."
        )
    return farm_ids


def cors_origins_from_env(
    env: Mapping[str, str] | None = None,
    *,
    load_env_file: bool = True,
) -> tuple[str, ...]:
    """Browser origins allowed to read the REST API.

    The dashboard is served from a different port than the API, so the browser
    requires an Access-Control-Allow-Origin header. Reads only; no credential
    is shared. Override with a comma separated CORS_ORIGINS value.
    """
    if env is None:
        if load_env_file:
            try:
                from dotenv import load_dotenv

                load_dotenv()
            except ImportError:  # pragma: no cover - dependency is declared
                pass
        env = os.environ

    raw = env.get("CORS_ORIGINS")
    if raw is None or not str(raw).strip():
        return DEFAULT_CORS_ORIGINS
    return tuple(part.strip() for part in str(raw).split(",") if part.strip())


def resolve_db_path(raw: str | Path) -> Path:
    """Relative database paths always resolve from the repository root."""
    path = Path(raw)
    if not path.is_absolute():
        path = REPO_ROOT / path
    return path
