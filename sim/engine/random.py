"""Stable seeded random streams (S-13).

Never uses Python's process-randomised `hash()`. Seeds are derived with
SHA-256 over the scenario seed and component identity, so each farm, sensor,
weather and fault stream is independent and reproducible across runs.
"""

from __future__ import annotations

import hashlib
import random


def derive_seed(base_seed: int, *parts: object) -> int:
    material = "|".join(str(part) for part in (base_seed, *parts))
    digest = hashlib.sha256(material.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def stream(base_seed: int, *parts: object) -> random.Random:
    return random.Random(derive_seed(base_seed, *parts))
