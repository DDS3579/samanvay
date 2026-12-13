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
    except (TypeError, ValueError):
        return None
    return number if 0.0 <= number <= 100.0 else None


@lru_cache(maxsize=8)
def load_resource_policy(pack: str) -> ResourcePolicy:
    """Load `resource.min_level_pct` from packs/<pack>.yaml. Never raises."""
    active = (pack or "").strip()
    if not active:
        return ResourcePolicy(pack=active, error="No active pack is configured.")
    path = PACK_DIR / f"{active}.yaml"
    if not path.is_file():
        return ResourcePolicy(pack=active, error=f"Pack file not found: {path.name}")
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001 - a broken pack must not stop the app
        LOG.warning("Pack file %s could not be read: %s", path, exc)
        return ResourcePolicy(pack=active, error=f"Pack file could not be read: {exc}")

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
        source=f"packs/{path.name}:resource.min_level_pct",
    )


def clear_cache() -> None:
    load_resource_policy.cache_clear()


def pack_path(pack: str) -> Path:
    return PACK_DIR / f"{pack}.yaml"
