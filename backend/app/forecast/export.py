"""S-18 forecast visualization data and poster-ready PNG exports.

All PNGs use matplotlib's Agg backend at 150 dpi. Empty or unavailable data is
refused with an explicit error instead of exporting an empty chart as evidence.
"""

from __future__ import annotations

import io
import math
from datetime import UTC, datetime
from typing import Any

from backend.app import analytics
from backend.app.forecast.snapshot_store import (
    DEFAULT_MATCH_TOLERANCE_S,
    HORIZONS,
    build_evaluation_payload,
    offline_validation_for,
)

EXPORT_DPI = 150
OVERLAY_FIGSIZE = (14.0, 8.0)
SCATTER_FIGSIZE = (12.0, 9.0)
SUMMARY_FIGSIZE = (12.0, 8.0)
DEFAULT_OVERLAY_RANGE_S = 6 * 3600.0
MAX_OVERLAY_RANGE_S = 7 * 24 * 3600.0


class ExportError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _matplotlib():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    return matplotlib, mdates, plt


def _naive(epoch_seconds: float) -> datetime:
    return datetime.fromtimestamp(epoch_seconds, UTC).replace(tzinfo=None)


def _iso(epoch_seconds: float | None) -> str:
    if epoch_seconds is None:
        return "n/a"
    return datetime.fromtimestamp(epoch_seconds, UTC).strftime("%Y-%m-%d %H:%M UTC")


def _source_label(token: str) -> str:
    value = str(token or "").upper()
    if value in ("SIMULATED", "SIM", "SYNTHETIC"):
        return "simulation"
    if value in ("REAL", "MEASURED", "HARDWARE"):
        return "hardware"
    if value == "MIXED":
        return "mixed"
    return "unknown"


def provenance_banner(source: str, training_provenance: str = "") -> str:
    """Honest export provenance label. Real only for genuine hardware source."""
    source_value = source.lower()
    train = training_provenance.upper()
    if source_value == "simulation":
        return "SIMULATED DATA"
    if source_value == "hardware":
        if train in ("SYNTHETIC", "SIMULATED", "SIM"):
            return "HARDWARE OBSERVATIONS · SIMULATED TRAINING"
        if train in ("MIXED",):
            return "HARDWARE OBSERVATIONS · MIXED TRAINING"
        return "REAL HARDWARE DATA"
    if source_value == "mixed":
        return "MIXED SIMULATION + HARDWARE DATA"
    return "UNKNOWN PROVENANCE"


def build_overlay_data(
    database: Any,
    forecast_service: Any,
    farm_id: str,
    *,
    now: float | datetime | None = None,
    start: float | None = None,
    end: float | None = None,
    range_s: float = DEFAULT_OVERLAY_RANGE_S,
    bucket_seconds: int = 300,
) -> dict[str, Any]:
    """Build historical calibrated moisture plus current forecast overlay data."""
    if farm_id not in analytics.SUPPORTED_NODE_IDS:
        raise ExportError("UNKNOWN_FARM", "Unknown farm identifier.")
    if not 0.0 < range_s <= MAX_OVERLAY_RANGE_S:
        raise ExportError("INVALID_RANGE", "range must be positive and at most 7 days.")
    if now is None:
        current = float(forecast_service._clock_epoch(None))  # noqa: SLF001
    elif isinstance(now, datetime):
        current = float(now.replace(tzinfo=UTC).timestamp())
    else:
        current = float(now)
    if start is not None and end is not None and start >= end:
        raise ExportError("INVALID_RANGE", "start must be earlier than end.")
    if start is not None and start < 0:
        raise ExportError("INVALID_RANGE", "start must be non-negative.")

    forecast = forecast_service.forecast_node(farm_id, now=current)
    if forecast is None:
        raise ExportError("UNKNOWN_FARM", "Farm is not configured.")
    origin = float(forecast.get("forecast_timestamp") or current)
    forecast_status = str(forecast.get("status") or "unavailable")
    current_moisture = forecast.get("current_moisture")
    history_end = origin if end is None else min(float(end), origin)
    history_start = float(start) if start is not None else max(0.0, history_end - float(range_s))
    if history_end - history_start < 60.0:
        history_start = max(0.0, history_end - 3600.0)
    try:
        series_payload = analytics.build_series(
            database,
            node_id=farm_id,
            metric="soil_raw",
            start=history_start,
            end=history_end,
            bucket_seconds=bucket_seconds,
            limit=5000,
            provenance=getattr(forecast_service, "hardware", "unknown"),
        )
    except Exception as exc:  # noqa: BLE001 - report explicit unavailability
        raise ExportError("ANALYTICS_UNAVAILABLE", str(exc)) from None

    calibrated_groups = [
        {
            "calibration_id": group.get("calibration_id"),
            "calibration_version": group.get("calibration_version"),
            "points": [
                {"ts": int(point["ts"]), "value": float(point["value"])}
                for point in group.get("points", [])
                if point.get("value") is not None
            ],
            "gaps": group.get("gaps", []),
        }
        for group in series_payload.get("series", [])
        if group.get("calibrated") and group.get("unit") == "%"
    ]
    observed_points = [point for group in calibrated_groups for point in group["points"]]
    observed_points.sort(key=lambda item: item["ts"])

    predictions: list[dict[str, Any]] = []
    if forecast_status in ("valid", "out_of_range"):
        for horizon_s in HORIZONS:
            minutes = int(horizon_s // 60)
            value = forecast.get(f"predicted_moisture_{minutes}m")
            output = forecast.get(f"forecast_{minutes}m") or {}
            if value is None or not math.isfinite(float(value)):
                continue
            predictions.append(
                {
                    "horizon_minutes": minutes,
                    "target_ts": int(origin + horizon_s),
                    "value": float(value),
                    "model": output.get("model"),
                    "status": output.get("status"),
                    "clipped": bool(output.get("clipped")),
                }
            )
        predictions.sort(key=lambda item: item["target_ts"])

    training_provenance = forecast.get("training_provenance") or {}
    source = _source_label(str(getattr(forecast_service, "provenance_token", "UNKNOWN")))
    data_quality = forecast.get("data_quality") or {}
    last_input = forecast.get("last_input_timestamp")
    fresh_seconds = max(0.0, origin - float(last_input)) if last_input is not None else None
    available = bool(observed_points) and bool(predictions) and current_moisture is not None
    reason = None
    if not available:
        if forecast_status not in ("valid", "out_of_range"):
            reason = str(forecast.get("status_reason") or "FORECAST_UNAVAILABLE")
        elif not observed_points:
            reason = "NO_HISTORICAL_OBSERVATIONS"
        elif current_moisture is None:
            reason = "NO_CURRENT_MOISTURE"
        else:
            reason = "FORECAST_UNAVAILABLE"
    max_horizon_s = max((item["target_ts"] - origin for item in predictions), default=3600.0)
    axis_end = max(float(end) if end is not None else origin, origin + max_horizon_s) + 600.0
    return {
        "farm_id": farm_id,
        "status": "available" if available else "unavailable",
        "reason": reason,
        "generated_at": int(current),
        "origin_timestamp": int(origin),
        "axis_start": int(history_start),
        "axis_end": int(axis_end),
        "unit": "%",
        "observed_groups": calibrated_groups,
        "observed_point_count": len(observed_points),
        "forecast": {
            "available": available,
            "current_moisture": current_moisture,
            "origin_timestamp": int(origin),
            "predictions": predictions,
            "critical_threshold": forecast.get("critical_threshold"),
            "m_min": forecast.get("m_min"),
            "model_name": (predictions[0]["model"] if predictions else None),
            "model_version": forecast.get("model_version"),
            "selected_model": forecast.get("selected_model") or {},
            "model_training_timestamp": forecast.get("model_training_timestamp"),
            "forecast_timestamp": int(origin),
            "last_input_timestamp": last_input,
            "freshness_seconds": fresh_seconds,
            "data_quality": data_quality,
            "status": forecast_status,
            "status_reason": forecast.get("status_reason"),
            "clipping_warning": bool(forecast.get("clipping_warning")),
            "training_provenance": training_provenance,
            "source": source,
            "provenance_label": provenance_banner(
                source, str(training_provenance.get("provenance") or "")
            ),
        },
        "series_provenance": series_payload.get("provenance"),
    }


def _split_segments(points: list[dict[str, Any]], gaps: list[dict[str, Any]] | None = None):
    ordered = sorted(points, key=lambda item: item["ts"])
    segments: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    gap_list = gaps or []
    deltas = [
        right["ts"] - left["ts"]
        for left, right in zip(ordered, ordered[1:], strict=False)
        if right["ts"] > left["ts"]
    ]
    typical = sorted(deltas)[len(deltas) // 2] if deltas else 0
    jump_threshold = max(120.0, 4.0 * float(typical)) if typical > 0 else None
    for point in ordered:
        previous = current[-1] if current else None
        if previous is not None:
            delta = point["ts"] - previous["ts"]
            in_gap = any(
                gap.get("start", 0) >= previous["ts"]
                and gap.get("end", 0) <= point["ts"]
                and gap.get("end", 0) > gap.get("start", 0)
                for gap in gap_list
            )
            # Analytics gap thresholds can flag the normal sampling interval.
            # Honour a recorded gap only when it is wider than the typical cadence.
            significant_gap = in_gap and (typical <= 0 or delta > 1.5 * typical)
            jumped = jump_threshold is not None and delta > jump_threshold
            if significant_gap or jumped:
                segments.append(current)
                current = []
        current.append(point)
    if current:
        segments.append(current)
    return segments


def _export_date(export_date: str | None) -> str:
    if export_date:
        return export_date
    return datetime.now(UTC).strftime("%Y-%m-%d")


def export_filename(
    kind: str,
    farm_id: str,
    horizon_minutes: int | None = None,
    export_date: str | None = None,
) -> str:
    date = _export_date(export_date)
    suffix = f"_{horizon_minutes}m" if horizon_minutes is not None else ""
    return f"s18_{kind}_{farm_id}{suffix}_{date}.png"


def _provenance_box(ax: Any, label: str) -> None:
    color = (
        "#fff3cd" if "SIMULATED" in label else "#e6f4ea" if "REAL HARDWARE" in label else "#eeeeee"
    )
    edge = (
        "#b7791f" if "SIMULATED" in label else "#2f855a" if "REAL HARDWARE" in label else "#999999"
    )
    ax.text(
        0.995,
        1.008,
        label,
        transform=ax.transAxes,
        ha="right",
        va="bottom",
        fontsize=11,
        fontweight="bold",
        bbox={"facecolor": color, "edgecolor": edge, "boxstyle": "round,pad=0.4"},
    )


def render_overlay_png(data: dict[str, Any], *, export_date: str | None = None) -> bytes:
    if data.get("status") != "available":
        raise ExportError(
            str(data.get("reason") or "FORECAST_UNAVAILABLE"),
            "The moisture forecast overlay is not available for export.",
        )
    if not data.get("observed_point_count") or not data["forecast"]["predictions"]:
        raise ExportError("FORECAST_UNAVAILABLE", "No observed or forecast points to export.")
    _, mdates, plt = _matplotlib()
    fig, ax = plt.subplots(figsize=OVERLAY_FIGSIZE)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    colors = ["#1f4e79", "#2e75b6", "#6b9dc9"]
    chart_values: list[float] = []
    for group in data["observed_groups"]:
        chart_values.extend(
            float(point["value"])
            for point in group.get("points", [])
            if point.get("value") is not None
        )
    forecast = data["forecast"]
    if forecast.get("current_moisture") is not None:
        chart_values.append(float(forecast["current_moisture"]))
    chart_values.extend(float(item["value"]) for item in forecast.get("predictions", []))
    if forecast.get("critical_threshold") is not None:
        chart_values.append(float(forecast["critical_threshold"]))
    if chart_values:
        y_low = max(0.0, min(chart_values) - 5.0)
        y_high = min(100.0, max(chart_values) + 5.0)
        if y_high - y_low < 10.0:
            y_low = max(0.0, y_low - 5.0)
            y_high = min(100.0, y_high + 5.0)
    else:
        y_low, y_high = 0.0, 100.0
    for index, group in enumerate(data["observed_groups"]):
        segments = _split_segments(group["points"], group.get("gaps"))
        labeled = False
        for segment in segments:
            if len(segment) < 1:
                continue
            ax.plot(
                [_naive(item["ts"]) for item in segment],
                [item["value"] for item in segment],
                color=colors[index % len(colors)],
                linewidth=2.4,
                linestyle="-",
                marker="o" if len(segment) == 1 else None,
                markersize=4,
                label="Observed (calibrated)" if not labeled else None,
            )
            labeled = True
    origin = forecast["origin_timestamp"]
    origin_dt = _naive(origin)
    points = []
    if forecast["current_moisture"] is not None:
        points.append((origin_dt, float(forecast["current_moisture"]), "Forecast origin"))
    for item in forecast["predictions"]:
        points.append(
            (
                _naive(item["target_ts"]),
                float(item["value"]),
                f"Forecast +{item['horizon_minutes']}m",
            )
        )
    ax.plot(
        [item[0] for item in points],
        [item[1] for item in points],
        color="#c55a11",
        linewidth=2.4,
        linestyle="--",
        marker="o",
        markersize=6,
        label="Forecast (dashed)",
    )
    annotations = points[1:]
    for index, (stamp, value, label) in enumerate(annotations):
        is_last = index == len(annotations) - 1 and len(annotations) > 1
        ax.annotate(
            f"{label}\n{value:.1f}%",
            xy=(stamp, value),
            xytext=(-14, -30) if is_last else (0, 16),
            textcoords="offset points",
            ha="right" if is_last else "center",
            va="top" if is_last else "bottom",
            fontsize=9,
            color="#8a3d0b",
        )
    ax.axvline(origin_dt, color="#7f7f7f", linestyle=":", linewidth=1.3, label="Forecast origin")
    critical = forecast.get("critical_threshold")
    if critical is not None:
        ax.axhline(
            float(critical),
            color="#b03a2e",
            linestyle=":",
            linewidth=1.0,
            alpha=0.7,
            label=f"Critical threshold ({float(critical):.1f}%)",
        )
    ax.set_title(
        f"Samanvay S-18 — Soil Moisture Forecast Overlay · {data['farm_id']}",
        fontsize=16,
        fontweight="bold",
        pad=28,
    )
    ax.set_xlabel("Time (UTC)", fontsize=11)
    ax.set_ylabel("Calibrated soil moisture (%)", fontsize=11)
    ax.set_ylim(y_low, y_high)
    ax.set_xlim(_naive(data["axis_start"]), _naive(data["axis_end"]))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b\n%H:%M"))
    ax.grid(True, alpha=0.25)
    ax.legend(loc="best", fontsize=9, framealpha=0.95)
    _provenance_box(ax, forecast["provenance_label"])
    training = forecast.get("training_provenance") or {}
    model_label = ", ".join(
        f"+{item['horizon_minutes']}m={item['model']}" for item in forecast["predictions"]
    )
    age_value = forecast.get("freshness_seconds")
    age_label = age_value if age_value is not None else "n/a"
    quality_label = forecast.get("data_quality", {}).get("quality", "n/a")
    model_lines = [
        f"Farm: {data['farm_id']}    Horizon: +30m / +60m    Unit: % moisture",
        f"Model: {model_label}    Version: {forecast.get('model_version') or 'baseline'}",
        f"Forecast generated: {_iso(forecast['forecast_timestamp'])}    "
        f"Last input: {_iso(forecast['last_input_timestamp'])}",
        f"Input age: {age_label} s    Quality: {quality_label}",
        f"Training provenance: {training.get('provenance', 'UNKNOWN')}    "
        f"Source: {forecast.get('source')}",
        f"Export date: {_export_date(export_date)}",
    ]
    fig.text(0.012, 0.018, "\n".join(model_lines), fontsize=8.5, va="bottom", family="monospace")
    fig.tight_layout(rect=(0, 0.17, 1, 0.94))
    buffer = io.BytesIO()
    fig.savefig(
        buffer,
        format="png",
        dpi=EXPORT_DPI,
        facecolor="white",
        metadata={"Software": "Samanvay S-18"},
    )
    plt.close(fig)
    return buffer.getvalue()


def _accuracy_groups(payload: dict[str, Any]) -> list[dict[str, Any]]:
    groups = payload.get("groups") or []
    return [group for group in groups if int(group.get("sample_count") or 0) > 0]


def _payload_provenance(payload: dict[str, Any]) -> tuple[str, str]:
    groups = _accuracy_groups(payload)
    sources = {str(group.get("source") or "unknown") for group in groups}
    provs = {str(group.get("training_provenance") or "UNKNOWN") for group in groups}
    if not groups:
        return "unknown", "UNKNOWN"
    if sources == {"simulation"}:
        source = "simulation"
    elif sources == {"hardware"}:
        source = "hardware"
    elif len(sources & {"simulation", "hardware"}) > 1 or "mixed" in sources:
        source = "mixed"
    else:
        source = next(iter(sources))
    training = next(iter(provs)) if len(provs) == 1 else "MIXED"
    return source, training


def _matched_points_by_group(payload: dict[str, Any]) -> dict[tuple, list[dict[str, Any]]]:
    grouped: dict[tuple, list[dict[str, Any]]] = {}
    for match in payload.get("matches") or []:
        if match.get("actual_moisture") is None or match.get("predicted_moisture") is None:
            continue
        key = (
            match.get("farm_id"),
            match.get("horizon_s"),
            match.get("training_provenance"),
            match.get("source"),
            match.get("model_name"),
            match.get("model_version"),
        )
        grouped.setdefault(key, []).append(match)
    return grouped


def render_accuracy_png(payload: dict[str, Any], *, export_date: str | None = None) -> bytes:
    groups = _accuracy_groups(payload)
    matches = _matched_points_by_group(payload)
    if not groups or not matches:
        raise ExportError(
            "NO_MATCHED_OBSERVATIONS",
            "No matched predicted-versus-actual observations exist for export.",
        )
    _, _, plt = _matplotlib()
    fig, ax = plt.subplots(figsize=SCATTER_FIGSIZE)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    palette = ["#1f4e79", "#c55a11", "#2e7d32", "#6a3d9a", "#b03a2e", "#00838f"]
    color_index = 0
    metrics_lines = []
    for key in sorted(matches):
        farm_id, horizon_s, provenance, source, model_name, model_version = key
        points = matches[key]
        actual = [float(item["actual_moisture"]) for item in points]
        predicted = [float(item["predicted_moisture"]) for item in points]
        color = palette[color_index % len(palette)]
        color_index += 1
        label = (
            f"{farm_id} · +{int(horizon_s // 60)}m · {model_name} "
            f"{model_version or ''} · train={provenance} · source={source}"
        )
        ax.scatter(
            actual,
            predicted,
            s=34,
            alpha=0.75,
            color=color,
            edgecolors="white",
            linewidths=0.4,
            label=label,
        )
        group = next(
            (
                item
                for item in groups
                if item.get("farm_id") == farm_id
                and int(item.get("horizon_s") or 0) == int(horizon_s)
                and item.get("training_provenance") == provenance
                and item.get("source") == source
                and item.get("model_name") == model_name
                and item.get("model_version") == model_version
            ),
            {},
        )
        metrics_lines.append(
            f"{farm_id} +{int(horizon_s // 60)}m | {model_name} {model_version or ''} | "
            f"MAE={_fmt(group.get('mae'), 4)}%  R2={_fmt(group.get('r2'), 4)}  n={len(points)} | "
            f"{_iso(group.get('interval_start'))} to {_iso(group.get('interval_end'))} | "
            f"train={provenance} source={source}"
        )
    axis_values = [
        value
        for points in matches.values()
        for item in points
        for value in (float(item["actual_moisture"]), float(item["predicted_moisture"]))
    ]
    if axis_values:
        axis_low = max(0.0, min(axis_values) - 5.0)
        axis_high = min(100.0, max(axis_values) + 5.0)
        if axis_high - axis_low < 10.0:
            axis_low = max(0.0, axis_low - 5.0)
            axis_high = min(100.0, axis_high + 5.0)
    else:
        axis_low, axis_high = 0.0, 100.0
    ax.plot(
        [max(0.0, axis_low - 5.0), min(100.0, axis_high + 5.0)],
        [max(0.0, axis_low - 5.0), min(100.0, axis_high + 5.0)],
        color="#333333",
        linestyle="--",
        linewidth=1.5,
        label="Perfect prediction (y = x)",
    )
    ax.set_xlim(axis_low, axis_high)
    ax.set_ylim(axis_low, axis_high)
    ax.set_xlabel("Actual calibrated soil moisture (%)", fontsize=11)
    ax.set_ylabel("Predicted soil moisture (%)", fontsize=11)
    ax.set_title(
        "Samanvay S-18 — Predicted vs Actual Soil Moisture", fontsize=16, fontweight="bold", pad=28
    )
    ax.grid(True, alpha=0.25)
    ax.legend(loc="best", fontsize=8, framealpha=0.95)
    source, training = _payload_provenance(payload)
    banner = provenance_banner(source, training)
    _provenance_box(ax, banner)
    footer = [
        "Operational matched forecasts (not S-17 offline validation) · "
        f"Export date: {_export_date(export_date)}",
        *metrics_lines[:6],
    ]
    fig.text(0.012, 0.018, "\n".join(footer), fontsize=8.5, va="bottom", family="monospace")
    fig.tight_layout(rect=(0, 0.16, 1, 0.94))
    buffer = io.BytesIO()
    fig.savefig(
        buffer,
        format="png",
        dpi=EXPORT_DPI,
        facecolor="white",
        metadata={"Software": "Samanvay S-18"},
    )
    plt.close(fig)
    return buffer.getvalue()


def _fmt(value: Any, digits: int = 4) -> str:
    if value is None:
        return "undefined"
    try:
        return f"{float(value):.{digits}f}"
    except TypeError, ValueError:
        return "undefined"


def render_summary_png(
    payload: dict[str, Any],
    *,
    farm_id: str,
    horizon_minutes: int,
    offline_validation: list[dict[str, Any]] | None = None,
    export_date: str | None = None,
) -> bytes:
    groups = [
        group
        for group in _accuracy_groups(payload)
        if group.get("farm_id") == farm_id
        and int(group.get("horizon_minutes") or 0) == int(horizon_minutes)
    ]
    if not payload.get("matches") or not groups:
        raise ExportError(
            "NO_MATCHED_OBSERVATIONS",
            "No matched operational observations exist for this farm and horizon.",
        )
    _, _, plt = _matplotlib()
    fig, ax = plt.subplots(figsize=SUMMARY_FIGSIZE)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    ax.axis("off")
    ax.set_position([0.0, 0.0, 1.0, 1.0])
    title = f"Samanvay S-18 — Forecast Evaluation Summary · {farm_id} · +{horizon_minutes}m"
    fig.text(0.04, 0.95, title, fontsize=16, fontweight="bold", va="top", ha="left")
    interval_starts = [
        group.get("interval_start") for group in groups if group.get("interval_start") is not None
    ]
    interval_ends = [
        group.get("interval_end") for group in groups if group.get("interval_end") is not None
    ]
    interval_text = (
        f"{_iso(min(interval_starts))} to {_iso(max(interval_ends))}"
        if interval_starts and interval_ends
        else "n/a"
    )
    tolerance = payload.get("filters", {}).get("tolerance_s")
    counts = payload.get("counts", {})
    tolerance_label = _fmt(tolerance, 0) if tolerance is not None else "n/a"
    lines = [
        "OBSERVED FORECAST PERFORMANCE (matched snapshots; operational)",
        f"Farm: {farm_id}    Horizon: +{horizon_minutes} minutes    Unit: % moisture",
        f"Evaluation interval: {interval_text}",
        f"Snapshot counts: total={counts.get('total', 0)}  "
        f"matched={counts.get('matched', 0)}  "
        f"awaiting={counts.get('awaiting_actual', 0)}  "
        f"unmatched={counts.get('unmatched', 0)}",
        f"Matching tolerance: {tolerance_label} s    "
        f"Last evaluation update: {_iso(payload.get('generated_at'))}",
    ]
    for group in groups:
        lines.append(
            f"  {group.get('model_name')} {group.get('model_version') or ''} | "
            f"train={group.get('training_provenance')} "
            f"source={group.get('source')} | n={group.get('sample_count')} | "
            f"MAE={_fmt(group.get('mae'))}% | R2={_fmt(group.get('r2'))} | "
            f"{_iso(group.get('interval_start'))} to {_iso(group.get('interval_end'))}"
        )
    lines.append("")
    lines.append("OFFLINE VALIDATION (S-17 held-out evaluation; separate from operational results)")
    offline = [
        item
        for item in (offline_validation or [])
        if item.get("farm_id") == farm_id
        and int(item.get("horizon_minutes") or 0) == int(horizon_minutes)
    ]
    if offline:
        for item in offline:
            persistence = item.get("persistence_baseline") or {}
            lines.append(
                f"  {item.get('model_name')} {item.get('model_version') or ''} | "
                f"train={item.get('training_provenance')} | "
                f"n={item.get('sample_count')} | "
                f"MAE={_fmt(item.get('mae'))}% | R2={_fmt(item.get('r2'))} | "
                f"persistence MAE={_fmt(persistence.get('mae'))}%"
            )
    else:
        lines.append("  No offline validation artifact is available for this farm and horizon.")
    lines.append("")
    lines.append(
        "Provenance rules: synthetic and hardware records are never merged silently; "
        "R2 is undefined for n<2 or constant actual values."
    )
    lines.append(f"Export date: {_export_date(export_date)}")
    source, training = _payload_provenance(payload)
    banner = provenance_banner(source, training)
    fig.text(
        0.96,
        0.95,
        banner,
        ha="right",
        va="top",
        fontsize=11,
        fontweight="bold",
        bbox={
            "facecolor": "#fff3cd" if "SIMULATED" in banner else "#e6f4ea",
            "edgecolor": "#b7791f",
            "boxstyle": "round,pad=0.4",
        },
    )
    fig.text(
        0.04,
        0.87,
        "\n".join(lines),
        ha="left",
        va="top",
        fontsize=10,
        family="monospace",
        linespacing=1.55,
    )
    buffer = io.BytesIO()
    fig.savefig(
        buffer,
        format="png",
        dpi=EXPORT_DPI,
        facecolor="white",
        metadata={"Software": "Samanvay S-18"},
    )
    plt.close(fig)
    return buffer.getvalue()


def render_export(
    kind: str,
    *,
    database: Any,
    forecast_service: Any,
    farm_id: str,
    horizon_minutes: int | None = None,
    now: float | datetime | None = None,
    start: float | None = None,
    end: float | None = None,
    range_s: float = DEFAULT_OVERLAY_RANGE_S,
    tolerance_s: float = DEFAULT_MATCH_TOLERANCE_S,
    offline_validation: list[dict[str, Any]] | None = None,
    export_date: str | None = None,
) -> bytes:
    """Render one S-18 PNG. Raises ExportError for empty/unavailable evidence."""
    if kind == "overlay":
        data = build_overlay_data(
            database,
            forecast_service,
            farm_id,
            now=now,
            start=start,
            end=end,
            range_s=range_s,
        )
        return render_overlay_png(data, export_date=export_date)
    if kind not in ("accuracy", "summary"):
        raise ExportError("UNKNOWN_EXPORT_KIND", "kind must be overlay, accuracy or summary.")
    if horizon_minutes not in (30, 60):
        raise ExportError("INVALID_HORIZON", "horizon_minutes must be 30 or 60.")
    horizon_s = horizon_minutes * 60
    payload = build_evaluation_payload(
        database,
        farm_id=farm_id,
        horizon_s=horizon_s,
        start=start,
        end=end,
        now=now,
        tolerance_s=tolerance_s,
        match=True,
    )
    if kind == "accuracy":
        return render_accuracy_png(payload, export_date=export_date)
    offline = (
        offline_validation
        if offline_validation is not None
        else offline_validation_for(forecast_service, farm_id=farm_id, horizon_s=horizon_s)
    )
    return render_summary_png(
        payload,
        farm_id=farm_id,
        horizon_minutes=horizon_minutes,
        offline_validation=offline,
        export_date=export_date,
    )
