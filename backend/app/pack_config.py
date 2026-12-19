"""Read the parts of the active scenario pack that the backend needs.

The pack file is the source of truth for the low-reservoir threshold. When the
file or the value is missing, the rule is unavailable; no threshold is guessed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from backend.app.config import REPO_ROOT
from backend.app.engine.allocator import AllocationPolicy, load_allocation_policy_data
from backend.app.engine.urgency import UrgencyPolicy, load_urgency_policy_data

LOG = logging.getLogger("samanvay.pack")

PACK_DIR = REPO_ROOT / "packs"


@dataclass(frozen=True)
class ResourcePolicy:
    pack: str
    min_level_pct: float | None = None
    source: str | None = None
    error: str | None = None

    @property
    def low_reservoir_available(self) -> bool:
        return self.min_level_pct is not None


def _safe_float(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except TypeError, ValueError:
        return None
    return number if 0.0 <= number <= 100.0 else None


@lru_cache(maxsize=8)
def load_resource_policy(pack: str) -> ResourcePolicy:
    """Load `resource.min_level_pct` from packs/<pack>.yaml. Never raises."""
    active = (pack or "").strip()
    if not active:
        return ResourcePolicy(pack=active, error="No active pack is configured.")
    data, error = _read_pack(active)
    if data is None:
        return ResourcePolicy(pack=active, error=error)

    resource = data.get("resource") if isinstance(data, dict) else None
    if not isinstance(resource, dict):
        return ResourcePolicy(pack=active, error="Pack has no resource section.")
    threshold = _safe_float(resource.get("min_level_pct"))
    if threshold is None:
        return ResourcePolicy(
            pack=active,
            error="Pack has no usable resource.min_level_pct (0-100).",
        )
    return ResourcePolicy(
        pack=active,
        min_level_pct=threshold,
        source=f"packs/{active}.yaml:resource.min_level_pct",
    )


def _read_pack(pack: str) -> tuple[dict | None, str | None]:
    """Return (data, error). Never raises."""
    active = (pack or "").strip()
    if not active:
        return None, "No active pack is configured."
    path = PACK_DIR / f"{active}.yaml"
    if not path.is_file():
        return None, f"Pack file not found: {path.name}"
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001 - a broken pack must not stop the app
        LOG.warning("Pack file %s could not be read: %s", path, exc)
        return None, f"Pack file could not be read: {exc}"
    if not isinstance(data, dict):
        return None, "Pack file is not a mapping."
    return data, None


@lru_cache(maxsize=8)
def load_urgency_policy(pack: str) -> UrgencyPolicy:
    """Load consumer thresholds and policy weights from the active pack."""
    data, error = _read_pack(pack)
    if data is None:
        return UrgencyPolicy(
            pack=(pack or "").strip(),
            error=error,
            source=f"packs/{pack}.yaml" if pack else None,
        )
    policy = load_urgency_policy_data(data, pack=(pack or "").strip(), source=f"packs/{pack}.yaml")
    if policy.error:
        LOG.warning("Urgency policy is unavailable: %s", policy.error)
    return policy


@lru_cache(maxsize=8)
def load_allocation_policy(pack: str) -> AllocationPolicy:
    """Load resource, consumer, actuator and allocation policy from the pack."""
    data, error = _read_pack(pack)
    if data is None:
        return AllocationPolicy(
            pack=(pack or "").strip(),
            error=error,
            source=f"packs/{pack}.yaml" if pack else None,
        )
    policy = load_allocation_policy_data(
        data, pack=(pack or "").strip(), source=f"packs/{pack}.yaml"
    )
    if policy.error:
        LOG.warning("Allocation policy is unavailable: %s", policy.error)
    return policy


@dataclass(frozen=True)
class CommandPolicy:
    """Structural command limits from the pack. No hardware calibration."""

    pack: str
    max_duration_s: float | None = None
    source: str | None = None
    error: str | None = None


@lru_cache(maxsize=8)
def load_command_policy(pack: str) -> CommandPolicy:
    """Load `policy.safety.max_command_duration_s`. Never raises."""
    data, error = _read_pack(pack)
    if data is None:
        return CommandPolicy(pack=(pack or "").strip(), error=error)
    policy = data.get("policy") if isinstance(data, dict) else None
    safety = policy.get("safety") if isinstance(policy, dict) else None
    raw = safety.get("max_command_duration_s") if isinstance(safety, dict) else None
    try:
        value = float(raw)  # type: ignore[arg-type]
    except TypeError, ValueError:
        return CommandPolicy(
            pack=(pack or "").strip(),
            error="Pack has no policy.safety.max_command_duration_s.",
        )
    if not 1.0 <= value <= 60.0:
        return CommandPolicy(
            pack=(pack or "").strip(),
            error="policy.safety.max_command_duration_s must be 1-60 s.",
        )
    return CommandPolicy(
        pack=(pack or "").strip(),
        max_duration_s=value,
        source=f"packs/{pack}.yaml:policy.safety.max_command_duration_s",
    )


@lru_cache(maxsize=8)
def load_weather_intelligence_config(pack: str):
    """Load S-22A weather-intelligence thresholds from `policy.weather_intelligence`."""
    from backend.app.weather.intelligence import config_from_mapping

    active = (pack or "").strip()
    data, error = _read_pack(active)
    if data is None:
        return config_from_mapping(None, pack=active, source="defaults", error=error)
    policy = data.get("policy") if isinstance(data, dict) else None
    section = policy.get("weather_intelligence") if isinstance(policy, dict) else None
    config = config_from_mapping(
        section, pack=active, source=f"packs/{active}.yaml:policy.weather_intelligence"
    )
    if config.error:
        LOG.warning("Weather-intelligence configuration issue: %s", config.error)
    return config


def clear_cache() -> None:
    load_resource_policy.cache_clear()
    load_urgency_policy.cache_clear()
    load_allocation_policy.cache_clear()
    load_command_policy.cache_clear()
    load_weather_intelligence_config.cache_clear()


def pack_path(pack: str) -> Path:
    return PACK_DIR / f"{pack}.yaml"
