"use client";

import { useEffect, useMemo, useState } from "react";
import { Download, LineChart } from "lucide-react";

import { ForecastProvenanceBadge } from "@/components/analytics/forecast-provenance-badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT } from "@/i18n";
import { downloadForecastExport, fetchForecast } from "@/lib/api";
import { formatClock, formatDateTime, formatNumber } from "@/lib/format";
import type { SeriesPoint } from "@/lib/types";
import type { ForecastFarm, ForecastResponse, SeriesGroup } from "@/lib/types";

const VIEW_WIDTH = 1000;
const VIEW_HEIGHT = 320;
const PAD_LEFT = 54;
const PAD_RIGHT = 18;
const PAD_TOP = 18;
const PAD_BOTTOM = 36;

const OBSERVED_COLOR = "var(--brand)";
const FORECAST_COLOR = "var(--status-warning)";

interface ForecastPoint {
  horizonMinutes: 30 | 60;
  ts: number;
  value: number;
  model: string;
}

function xFor(ts: number, start: number, end: number): number {
  const span = Math.max(1, end - start);
  return PAD_LEFT + ((ts - start) / span) * (VIEW_WIDTH - PAD_LEFT - PAD_RIGHT);
}

function yFor(value: number, min: number, max: number): number {
  const span = Math.max(1e-9, max - min);
  return PAD_TOP + (1 - (value - min) / span) * (VIEW_HEIGHT - PAD_TOP - PAD_BOTTOM);
}

function splitObservedSegments(
  points: SeriesPoint[],
  gaps: { start: number; end: number }[],
): SeriesPoint[][] {
  const sorted = [...points]
    .filter((point) => point.value !== null && Number.isFinite(point.value))
    .sort((left, right) => left.ts - right.ts);
  if (sorted.length === 0) {
    return [];
  }
  const deltas = sorted
    .slice(1)
    .map((point, index) => point.ts - sorted[index].ts)
    .filter((delta) => delta > 0)
    .sort((left, right) => left - right);
  const typical = deltas.length > 0 ? deltas[Math.floor(deltas.length / 2)] : 0;
  const segments: SeriesPoint[][] = [];
  let current: SeriesPoint[] = [];
  for (const point of sorted) {
    const previous = current[current.length - 1];
    if (previous) {
      const delta = point.ts - previous.ts;
      const inGap = gaps.some(
        (gap) => gap.start >= previous.ts && gap.end <= point.ts && gap.end > gap.start,
      );
      const significantGap = inGap && (typical <= 0 || delta > 1.5 * typical);
      const jumped = typical > 0 && delta > 4 * typical;
      if (significantGap || jumped) {
        segments.push(current);
        current = [];
      }
    }
    current.push(point);
  }
  if (current.length > 0) {
    segments.push(current);
  }
  return segments;
}

function sourceLabel(
  provenance: string,
  t: ReturnType<typeof useT>["t"],
): string {
  const normalized = provenance.toLowerCase();
  if (normalized.includes("sim")) {
    return t("s18.overlay.source_sim");
  }
  if (normalized.includes("hardware") || normalized.includes("real")) {
    return t("s18.overlay.source_hardware");
  }
  return t("s18.overlay.source_unknown");
}

function isForecastAvailable(farm: ForecastFarm | null): boolean {
  if (!farm) {
    return false;
  }
  if (farm.status !== "valid" && farm.status !== "out_of_range") {
    return false;
  }
  const origin = farm.current_moisture ?? farm.current_calibrated_moisture;
  return (
    origin !== null &&
    Number.isFinite(origin) &&
    (farm.predicted_moisture_30m !== null || farm.predicted_moisture_60m !== null)
  );
}

function forecastPoints(farm: ForecastFarm): ForecastPoint[] {
  const origin = farm.forecast_timestamp;
  const points: ForecastPoint[] = [];
  const candidates: Array<{
    horizonMinutes: 30 | 60;
    value: number | null;
    model: string;
  }> = [
    {
      horizonMinutes: 30,
      value: farm.predicted_moisture_30m,
      model: farm.forecast_30m?.model ?? farm.selected_model?.moisture_30m ?? "unknown",
    },
    {
      horizonMinutes: 60,
      value: farm.predicted_moisture_60m,
      model: farm.forecast_60m?.model ?? farm.selected_model?.moisture_60m ?? "unknown",
    },
  ];
  for (const candidate of candidates) {
    if (
      candidate.value === null ||
      !Number.isFinite(candidate.value) ||
      !Number.isFinite(origin)
    ) {
      continue;
    }
    points.push({
      horizonMinutes: candidate.horizonMinutes,
      ts: origin + candidate.horizonMinutes * 60,
      value: candidate.value,
      model: candidate.model,
    });
  }
  return points.sort((left, right) => left.ts - right.ts);
}

export function MoistureForecastSection({
  farmId,
  farmLabel,
  groups,
  seriesStart,
  seriesEnd,
}: {
  farmId: string;
  farmLabel: string;
  groups: SeriesGroup[];
  seriesStart: number;
  seriesEnd: number;
}) {
  const { t, lang } = useT();
  const [forecastResult, setForecastResult] = useState<{
    farmId: string;
    forecast: ForecastResponse | null;
    error: boolean;
  } | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchForecast(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setForecastResult({ farmId, forecast: data, error: false });
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setForecastResult({ farmId, forecast: null, error: true });
        }
      });
    return () => controller.abort();
  }, [farmId]);

  const currentResult = forecastResult?.farmId === farmId ? forecastResult : null;
  const forecast = currentResult?.forecast ?? null;
  const error = currentResult?.error ?? false;
  const farm = forecast?.farms.find((item) => item.farm_id === farmId) ?? null;
  const available = isForecastAvailable(farm);
  const predictions = useMemo(
    () => (available && farm ? forecastPoints(farm) : []),
    [available, farm],
  );

  const observedGroups = useMemo(
    () =>
      groups.filter(
        (group) =>
          group.calibrated &&
          group.unit === "%" &&
          group.points.some((point) => point.value !== null && Number.isFinite(point.value)),
      ),
    [groups],
  );

  const observedSegments = useMemo(
    () =>
      observedGroups.flatMap((group) =>
        splitObservedSegments(group.points, group.gaps),
      ),
    [observedGroups],
  );

  const observedValues = observedSegments.flatMap((segment) =>
    segment.map((point) => point.value as number),
  );
  const originValue =
    available && farm
      ? (farm.current_moisture ?? farm.current_calibrated_moisture)
      : null;
  const originTs = available && farm ? farm.forecast_timestamp : null;

  const domain = useMemo(() => {
    const observedTimes = observedSegments.flatMap((segment) =>
      segment.map((point) => point.ts),
    );
    const times = [...observedTimes];
    if (originTs !== null) {
      times.push(originTs);
    }
    for (const point of predictions) {
      times.push(point.ts);
    }
    const start =
      times.length > 0
        ? Math.min(seriesStart > 0 ? seriesStart : Math.min(...times), ...times)
        : seriesStart;
    const end =
      times.length > 0
        ? Math.max(seriesEnd > 0 ? seriesEnd : Math.max(...times), ...times)
        : seriesEnd;
    const values = [...observedValues];
    if (originValue !== null) {
      values.push(originValue);
    }
    for (const point of predictions) {
      values.push(point.value);
    }
    let min = values.length > 0 ? Math.min(...values) : 0;
    let max = values.length > 0 ? Math.max(...values) : 100;
    min = Math.max(0, min - 5);
    max = Math.min(100, max + 5);
    if (max - min < 10) {
      min = Math.max(0, min - 5);
      max = Math.min(100, max + 5);
    }
    return { start, end: Math.max(end, start + 60), min, max };
  }, [observedSegments, observedValues, originTs, originValue, predictions, seriesStart, seriesEnd]);

  const hasChart =
    observedSegments.length > 0 || (available && predictions.length > 0 && originValue !== null);

  const yTicks = useMemo(
    () =>
      Array.from({ length: 5 }, (_, index) => domain.min + ((domain.max - domain.min) * index) / 4),
    [domain],
  );
  const xTicks = useMemo(
    () =>
      Array.from(
        { length: 5 },
        (_, index) => domain.start + ((domain.end - domain.start) * index) / 4,
      ),
    [domain],
  );

  const handleExport = async () => {
    if (!available) {
      return;
    }
    setExporting(true);
    setExportError(null);
    try {
      await downloadForecastExport({ kind: "overlay", farmId });
    } catch (cause) {
      setExportError(cause instanceof Error ? cause.message : "export failed");
    } finally {
      setExporting(false);
    }
  };

  const provenance = farm?.training_provenance;
  const provenanceText = provenance?.provenance ?? "unknown";
  const simulated =
    provenanceText.toLowerCase().includes("sim") ||
    Boolean(provenance?.trained_on_simulated) ||
    Boolean(provenance?.includes_simulated);
  const hardware =
    !simulated &&
    Boolean(provenance?.trained_on_real) &&
    !provenance?.includes_simulated;
  const ageSeconds =
    typeof farm?.data_quality?.age_seconds === "number"
      ? farm.data_quality.age_seconds
      : null;

  return (
    <Card data-slot="moisture-forecast">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <span className="flex items-center gap-2">
            <LineChart aria-hidden="true" className="size-4" />
            {t("s18.overlay.title")}
          </span>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={handleExport}
            disabled={!available || exporting}
            title={
              available
                ? t("s18.overlay.export")
                : t("s18.overlay.export_unavailable")
            }
          >
            <Download aria-hidden="true" className="size-3.5" />
            {exporting ? t("s18.overlay.exporting") : t("s18.overlay.export")}
          </Button>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <p className="text-[11px] text-muted-foreground">
          {t("s18.overlay.description")}
        </p>

        {forecast === null && !error ? (
          <p className="text-xs text-muted-foreground">{t("s18.overlay.loading")}</p>
        ) : null}
        {error ? (
          <p role="alert" className="text-xs text-status-warning-ink">
            {t("s18.overlay.error")}
          </p>
        ) : null}

        {forecast !== null && farm === null ? (
          <p role="status" className="text-xs text-muted-foreground">
            {t("s18.overlay.unavailable_body")}
          </p>
        ) : null}

        {forecast !== null && farm !== null ? (
          <>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-muted-foreground">
              <span>
                {t("s18.overlay.model")}:{" "}
                <span className="font-mono">
                  {available
                    ? predictions.map((point) => point.model).join(" / ") || "—"
                    : "—"}
                </span>
              </span>
              <span>
                {t("s18.overlay.model_version")}:{" "}
                <span className="font-mono">{farm.model_version ?? "—"}</span>
              </span>
              <span>
                {t("s18.overlay.generated_at")}:{" "}
                {formatDateTime(farm.forecast_timestamp, lang)}
              </span>
              <span>
                {t("s18.overlay.input_freshness")}:{" "}
                {ageSeconds !== null
                  ? t("s18.overlay.input_age", { age: formatNumber(ageSeconds, 0) })
                  : t("s18.overlay.input_unknown")}
              </span>
              <span>
                {t("s18.overlay.provenance")}: {sourceLabel(provenanceText, t)}
              </span>
              {provenance ? (
                <ForecastProvenanceBadge
                  provenance={{
                    badge: provenance.badge,
                    requires_simulated_badge:
                      provenance.trained_on_simulated || provenance.includes_simulated,
                  }}
                />
              ) : null}
              {simulated ? (
                <span
                  data-testid="overlay-simulated-badge"
                  className="rounded-md border border-status-warning-border bg-status-warning-bg px-1.5 py-0.5 text-[10px] font-semibold text-status-warning-ink"
                >
                  {t("s18.overlay.simulated_badge")}
                </span>
              ) : hardware ? (
                <span
                  data-testid="overlay-hardware-badge"
                  className="rounded-md border border-status-healthy-border bg-status-healthy-bg px-1.5 py-0.5 text-[10px] font-semibold text-status-healthy-ink"
                >
                  {t("s18.overlay.hardware_badge")}
                </span>
              ) : null}
            </div>

            {!available ? (
              <div
                role="status"
                data-testid="forecast-overlay-unavailable"
                className="rounded-md border border-status-warning-border bg-status-warning-bg px-2.5 py-2 text-[11px] text-status-warning-ink"
              >
                <p className="font-semibold">{t("s18.overlay.unavailable")}</p>
                <p>
                  {t("s18.overlay.unavailable_body")}{" "}
                  {farm.status_reason ? `(${farm.status_reason})` : ""}
                </p>
                <p>{t("s18.overlay.no_forecast_segment")}</p>
              </div>
            ) : null}

            {exportError ? (
              <p role="alert" className="text-[11px] text-status-warning-ink">
                {t("s18.overlay.export_error", { message: exportError })}
              </p>
            ) : null}

            {hasChart ? (
              <>
                <ul className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px]">
                  <li className="flex items-center gap-1.5">
                    <span
                      aria-hidden="true"
                      className="inline-block h-0.5 w-5 rounded-full"
                      style={{ backgroundColor: OBSERVED_COLOR }}
                    />
                    {t("s18.overlay.legend_observed")}
                  </li>
                  <li className="flex items-center gap-1.5">
                    <span
                      aria-hidden="true"
                      className="inline-block h-0.5 w-5 rounded-full border-t-2 border-dashed"
                      style={{ borderColor: FORECAST_COLOR }}
                    />
                    {t("s18.overlay.legend_forecast")}
                  </li>
                  {available ? (
                    <li className="flex items-center gap-1.5">
                      <span
                        aria-hidden="true"
                        className="inline-block h-3 w-px"
                        style={{ backgroundColor: "var(--line-strong)" }}
                      />
                      {t("s18.overlay.legend_origin")}
                    </li>
                  ) : null}
                </ul>

                <div
                  data-testid="forecast-overlay-chart"
                  data-forecast-available={available ? "true" : "false"}
                  className="relative h-64 w-full rounded-md border border-line bg-surface-card sm:h-80"
                >
                  <svg
                    role="img"
                    aria-label={t("s18.overlay.chart_label", { farm: farmLabel })}
                    className="absolute inset-0 h-full w-full"
                    viewBox={`0 0 ${VIEW_WIDTH} ${VIEW_HEIGHT}`}
                    preserveAspectRatio="none"
                  >
                    {yTicks.map((value) => {
                      const y = yFor(value, domain.min, domain.max);
                      return (
                        <g key={`y-${value}`}>
                          <line
                            x1={PAD_LEFT}
                            x2={VIEW_WIDTH - PAD_RIGHT}
                            y1={y}
                            y2={y}
                            stroke="var(--line)"
                            strokeWidth={1}
                            vectorEffect="non-scaling-stroke"
                          />
                          <text
                            x={PAD_LEFT - 6}
                            y={y + 3}
                            textAnchor="end"
                            fontSize={10}
                            fill="var(--muted-foreground)"
                          >
                            {formatNumber(value, 1)}%
                          </text>
                        </g>
                      );
                    })}
                    {xTicks.map((ts) => {
                      const x = xFor(ts, domain.start, domain.end);
                      return (
                        <g key={`x-${ts}`}>
                          <line
                            x1={x}
                            x2={x}
                            y1={PAD_TOP}
                            y2={VIEW_HEIGHT - PAD_BOTTOM}
                            stroke="var(--line)"
                            strokeWidth={1}
                            vectorEffect="non-scaling-stroke"
                          />
                          <text
                            x={x}
                            y={VIEW_HEIGHT - 12}
                            textAnchor="middle"
                            fontSize={10}
                            fill="var(--muted-foreground)"
                          >
                            {formatClock(ts, lang)}
                          </text>
                        </g>
                      );
                    })}

                    {originTs !== null && available ? (
                      <line
                        data-testid="forecast-origin-line"
                        x1={xFor(originTs, domain.start, domain.end)}
                        x2={xFor(originTs, domain.start, domain.end)}
                        y1={PAD_TOP}
                        y2={VIEW_HEIGHT - PAD_BOTTOM}
                        stroke="var(--line-strong)"
                        strokeWidth={1}
                        strokeDasharray="2 3"
                        vectorEffect="non-scaling-stroke"
                      />
                    ) : null}

                    {observedSegments.map((segment, segmentIndex) => {
                      const d = segment
                        .map(
                          (point) =>
                            `${xFor(point.ts, domain.start, domain.end)},${yFor(
                              point.value as number,
                              domain.min,
                              domain.max,
                            )}`,
                        )
                        .join(" L ");
                      return (
                        <g key={`observed-${segmentIndex}`} data-series="observed">
                          <path
                            d={`M ${d}`}
                            fill="none"
                            stroke={OBSERVED_COLOR}
                            strokeWidth={2}
                            strokeLinejoin="round"
                            strokeLinecap="round"
                            vectorEffect="non-scaling-stroke"
                          />
                          {segment.length === 1 ? (
                            <circle
                              cx={xFor(segment[0].ts, domain.start, domain.end)}
                              cy={yFor(
                                segment[0].value as number,
                                domain.min,
                                domain.max,
                              )}
                              r={2.5}
                              fill={OBSERVED_COLOR}
                            />
                          ) : null}
                        </g>
                      );
                    })}

                    {available && originValue !== null && originTs !== null && predictions.length > 0 ? (
                      <g data-series="forecast">
                        <path
                          data-testid="forecast-path"
                          d={`M ${xFor(originTs, domain.start, domain.end)},${yFor(
                            originValue,
                            domain.min,
                            domain.max,
                          )} L ${predictions
                            .map(
                              (point) =>
                                `${xFor(point.ts, domain.start, domain.end)},${yFor(
                                  point.value,
                                  domain.min,
                                  domain.max,
                                )}`,
                            )
                            .join(" L ")}`}
                          fill="none"
                          stroke={FORECAST_COLOR}
                          strokeWidth={2.5}
                          strokeDasharray="8 5"
                          strokeLinejoin="round"
                          strokeLinecap="round"
                          vectorEffect="non-scaling-stroke"
                        />
                        <circle
                          cx={xFor(originTs, domain.start, domain.end)}
                          cy={yFor(originValue, domain.min, domain.max)}
                          r={4}
                          fill="var(--surface-card)"
                          stroke={FORECAST_COLOR}
                          strokeWidth={2}
                        >
                          <title>
                            {t("s18.overlay.forecast_origin_value", {
                              value: formatNumber(originValue, 1),
                            })}
                          </title>
                        </circle>
                        {predictions.map((point) => (
                          <circle
                            key={point.horizonMinutes}
                            data-testid={`forecast-point-${point.horizonMinutes}`}
                            data-forecast-horizon={point.horizonMinutes}
                            data-target-timestamp={point.ts}
                            cx={xFor(point.ts, domain.start, domain.end)}
                            cy={yFor(point.value, domain.min, domain.max)}
                            r={4.5}
                            fill={FORECAST_COLOR}
                            stroke="var(--surface-card)"
                            strokeWidth={1.5}
                          >
                            <title>
                              {t("s18.overlay.point_tooltip", {
                                label: t(
                                  point.horizonMinutes === 30
                                    ? "s18.overlay.target_30"
                                    : "s18.overlay.target_60",
                                ),
                                value: formatNumber(point.value, 1),
                                time: formatDateTime(point.ts, lang),
                              })}
                            </title>
                          </circle>
                        ))}
                      </g>
                    ) : null}
                  </svg>
                </div>

                <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted-foreground">
                  <span>{t("s18.overlay.axis_time")}</span>
                  <span>{t("s18.overlay.axis_moisture")}</span>
                  {available && originValue !== null ? (
                    <span>
                      {t("s18.overlay.origin")}: {formatNumber(originValue, 1)}%
                    </span>
                  ) : null}
                </div>
              </>
            ) : (
              <p className="text-xs text-muted-foreground">
                {t("s18.overlay.no_history")}
              </p>
            )}
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}
