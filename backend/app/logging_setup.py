"""Logging configuration for the Samanvay backend."""

from __future__ import annotations

import logging

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s [%(threadName)s] %(message)s"

_configured = False


def configure_logging(level: str | int = "INFO") -> None:
    """Configure root logging once. Repeated calls are harmless."""
    global _configured
    numeric = (
        level
        if isinstance(level, int)
        else getattr(logging, str(level).upper(), logging.INFO)
    )
    root = logging.getLogger()
    if _configured:
        root.setLevel(numeric)
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    root.addHandler(handler)
    root.setLevel(numeric)
    _configured = True
