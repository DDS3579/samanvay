"""S-17 Forecaster v1: feature engineering, model ladder, TTC and serving.

The package is split into pure modules (features, exponential decay, direct
models, evaluation, TTC projection) and a service module that owns the model
lifecycle and API payload.
"""

from __future__ import annotations

FORECAST_VERSION = "1.0.0"
MODEL_LADDER = (
    "gradient_boosting",
    "ridge",
    "exponential_decay",
    "none",
)
