"use client";

import { useEffect, useMemo, useState } from "react";

import { MoistureForecastSection } from "@/components/analytics/forecast-overlay";
import { PredictionAccuracySection } from "@/components/analytics/prediction-accuracy";
import { SeriesChart } from "@/components/analytics/series-chart";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { LoadingState } from "@/components/ui/loading-state";
import { ProvenanceMarker } from "@/components/ui/provenance-marker";
import { useT } from "@/i18n";
import { fetchAnalyticsEvents, fetchSeries } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { packFor } from "@/lib/pack";
import { seriesProvenance } from "@/lib/provenance";
import {
  FARM_METRICS,
  RANGES,
  RESERVOIR_METRICS,
  formatPointValue,
  rangeFor,
  seriesKind,
  totalGapCount,
  type RangeId,
} from "@/lib/series";
import type {
  AnalyticsEvent,
  SeriesGroup,
  SeriesResponse,
} from "@/lib/types";
import { selectSnapshot, useWorldStore } from "@/store/useWorldStore";
import { cn } from "@/lib/utils";

type Phase = "loading" | "ready" | "error";

interface SeriesResult {
  key: string;
  phase: Phase;
  data: SeriesResponse | null;
  events: AnalyticsEvent[];
  error: string | null;
}

const RANGE_KEYS: Record<RangeId, "analytics.range.15m" | "analytics.range.1h" | "analytics.range.6h" | "analytics.range.24h"> = {
  "15m": "analytics.range.15m",
  "1h": "analytics.range.1h",
  "6h": "analytics.range.6h",
  "24h": "analytics.range.24h",
};

const METRIC_KEYS: Record<string, "analytics.metric.soil_raw" | "analytics.metric.soil_temp_c" | "analytics.metric.air_temp_c" | "analytics.metric.humidity_pct" | "analytics.metric.dist_cm"> = {
  soil_raw: "analytics.metric.soil_raw",
  soil_temp_c: "analytics.metric.soil_temp_c",
  air_temp_c: "analytics.metric.air_temp_c",
  humidity_pct: "analytics.metric.humidity_pct",
  dist_cm: "analytics.metric.dist_cm",
};

function groupLegend(t: ReturnType<typeof useT>["t"], group: SeriesGroup): string {
  const kind = seriesKind(group);
  if (kind === "calibrated") {
    return `${t("analytics.calibrated_legend")} (${group.unit})`;
  }
  if (kind === "raw") {
    return `${t("analytics.raw_legend")} (${group.unit})`;
  }
  return `${t("analytics.measured_legend")} (${group.unit})`;
}

export function AnalyticsView() {
  const { t, lang } = useT();
  const snapshot = useWorldStore(selectSnapshot);
  const pack = useMemo(() => packFor(snapshot?.active_pack), [snapshot?.active_pack]);

  const reservedIds = useMemo(
    () => new Set((snapshot?.farms ?? []).filter((farm) => farm.deployment_status === "reserved").map((farm) => farm.node_id)),
    [snapshot],
  );

  const nodes = useMemo(() => {
    const entries: { id: string; label: string; reserved: boolean; reservoir: boolean }[] = [];
    if (snapshot?.reservoir) {
      entries.push({
        id: snapshot.reservoir.node_id,
        label: t(pack.resourceLabelKey),
        reserved: false,
        reservoir: true,
      });
    }
    for (const farm of snapshot?.farms ?? []) {
      const key = pack.consumerLabelKeys[farm.node_id];
      entries.push({
        id: farm.node_id,
        label: key ? t(key) : farm.node_id,
        reserved: farm.deployment_status === "reserved",
        reservoir: false,
      });
    }
    return entries;
  }, [snapshot, pack, t]);

  const [nodeId, setNodeId] = useState<string>("");
  const [metric, setMetric] = useState<string>("");
  const [rangeId, setRangeId] = useState<RangeId>("1h");
  const [selectedEvent, setSelectedEvent] = useState<AnalyticsEvent | null>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const [result, setResult] = useState<SeriesResult | null>(null);

  const fallbackNode =
    nodes.find((node) => !node.reserved && !node.reservoir) ??
    nodes.find((node) => !node.reserved) ??
    nodes[0] ??
    null;
  const activeNode = nodeId
    ? (nodes.find((node) => node.id === nodeId) ?? fallbackNode)
    : fallbackNode;
  const resolvedNodeId = activeNode?.id ?? "";
  const metricOptions: string[] = activeNode
    ? activeNode.reservoir
      ? [...RESERVOIR_METRICS]
      : [...FARM_METRICS]
    : [];
  const resolvedMetric = metricOptions.includes(metric) ? metric : (metricOptions[0] ?? "");

  const requestKey = `${resolvedNodeId}|${resolvedMetric}|${rangeId}|${reloadToken}`;
  const phase: Phase = result?.key === requestKey ? result.phase : "loading";
  const data = result?.key === requestKey ? result.data : null;
  const events = result?.key === requestKey ? result.events : [];
  const error = result?.key === requestKey ? result.error : null;

  useEffect(() => {
    if (!resolvedNodeId || !resolvedMetric) {
      return;
    }

    const controller = new AbortController();
    const key = requestKey;
    const range = rangeFor(rangeId);
    const end = Math.floor(Date.now() / 1000);
    const start = end - range.seconds;

    const seriesPromise = fetchSeries(
      {
        nodeId: resolvedNodeId,
        metric: resolvedMetric,
        start,
        end,
        bucketSeconds: range.bucket,
        limit: 1200,
      },
      controller.signal,
    );
    const eventsPromise = fetchAnalyticsEvents(
      { nodeId: resolvedNodeId, start, end, limit: 100 },
      controller.signal,
    ).catch(() => null);

    Promise.all([seriesPromise, eventsPromise])
      .then(([series, eventResponse]) => {
        if (controller.signal.aborted) {
          return;
        }
        setResult({
          key,
          phase: "ready",
          data: series,
          events: eventResponse?.events ?? [],
          error: null,
        });
      })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        setResult({
          key,
          phase: "error",
          data: null,
          events: [],
          error: cause instanceof Error ? cause.message : null,
        });
      });

    return () => controller.abort();
  }, [requestKey, rangeId, resolvedNodeId, resolvedMetric, t]);

  const nodeLabel = activeNode?.label ?? resolvedNodeId;
  const metricLabel = METRIC_KEYS[resolvedMetric] ? t(METRIC_KEYS[resolvedMetric]) : resolvedMetric;
  const groups = data?.series ?? [];
  const start = data?.start ?? 0;
  const end = data?.end ?? 0;
  const bucketSeconds = data?.bucket_seconds ?? 0;

  const stale = data?.last_ts != null && data.end - data.last_ts > 60;

  const chartLabel = t("analytics.chart_label", { node: nodeLabel, metric: metricLabel });

  return (
    <div className="flex flex-col gap-3">
      <Card data-slot="analytics-controls">
        <CardHeader>
          <CardTitle className="text-sm">{t("analytics.controls_title")}</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
            <label className="flex flex-col gap-1 text-[11px] font-medium text-muted-foreground">
              {t("analytics.node")}
              <select
                value={resolvedNodeId}
                onChange={(event) => {
                  setNodeId(event.target.value);
                  setMetric("");
                  setSelectedEvent(null);
                }}
                className="h-8 rounded-md border border-line bg-surface-card px-2 text-xs text-foreground focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[color:var(--ring)]"
              >
                {nodes.map((node) => (
                  <option key={node.id} value={node.id}>
                    {node.label}
                    {node.reserved ? ` — ${t("map.reserved")}` : ""}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex flex-col gap-1 text-[11px] font-medium text-muted-foreground">
              {t("analytics.metric")}
              <select
                value={resolvedMetric}
                onChange={(event) => {
                  setMetric(event.target.value);
                  setSelectedEvent(null);
                }}
                className="h-8 rounded-md border border-line bg-surface-card px-2 text-xs text-foreground focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[color:var(--ring)]"
              >
                {metricOptions.map((option) => (
                  <option key={option} value={option}>
                    {METRIC_KEYS[option] ? t(METRIC_KEYS[option]) : option}
                  </option>
                ))}
              </select>
            </label>

            <div className="flex flex-col gap-1 text-[11px] font-medium text-muted-foreground sm:col-span-2">
              {t("analytics.range")}
              <div
                role="group"
                aria-label={t("analytics.range")}
                className="flex flex-wrap gap-1 rounded-md border border-line bg-surface-muted p-0.5"
              >
                {RANGES.map((range) => (
                  <Button
                    key={range.id}
                    type="button"
                    size="sm"
                    variant={range.id === rangeId ? "secondary" : "ghost"}
                    aria-pressed={range.id === rangeId}
                    onClick={() => {
                      setRangeId(range.id);
                      setSelectedEvent(null);
                    }}
                    className="flex-1"
                  >
                    {t(RANGE_KEYS[range.id])}
                  </Button>
                ))}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
            <ProvenanceMarker provenance={seriesProvenance(data?.provenance)} />
            <span aria-hidden="true">·</span>
            <span>
              {t("analytics.bucket_summary", {
                bucket: bucketSeconds > 0 ? `${bucketSeconds}s` : t("analytics.no_bucket"),
              })}
            </span>
            <span aria-hidden="true">·</span>
            <span>
              {t("analytics.samples_summary", { count: data?.sample_count ?? 0 })}
            </span>
            {data && data.invalid_count > 0 ? (
              <>
                <span aria-hidden="true">·</span>
                <span className="text-status-warning-ink">
                  {t("analytics.invalid_summary", { count: data.invalid_count })}
                </span>
              </>
            ) : null}
            {reservedIds.has(resolvedNodeId) ? (
              <span className="rounded-md border border-status-neutral-border bg-status-neutral-bg px-1.5 py-0.5 text-status-neutral-ink">
                {t("analytics.reserved_note")}
              </span>
            ) : null}
          </div>
        </CardContent>
      </Card>

      {activeNode && !activeNode.reservoir ? (
        <>
          <MoistureForecastSection
            farmId={resolvedNodeId}
            farmLabel={nodeLabel}
            groups={groups}
            seriesStart={start}
            seriesEnd={end}
          />
          <PredictionAccuracySection
            farmId={resolvedNodeId}
            farmLabel={nodeLabel}
          />
        </>
      ) : null}

      <Card data-slot="analytics-chart">
        <CardHeader>
          <CardTitle className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
            <span>{chartLabel}</span>
            {data ? (
              <span className="text-[11px] font-normal text-muted-foreground">
                {t("analytics.range_span", {
                  start: formatDateTime(data.start, lang),
                  end: formatDateTime(data.end, lang),
                })}
              </span>
            ) : null}
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          {phase === "loading" ? <LoadingState rows={4} /> : null}

          {phase === "error" ? (
            <div className="flex flex-col items-start gap-2">
              <Alert
                severity="warning"
                title={t("analytics.error_title")}
                description={error ?? t("analytics.error_body")}
                source={null}
              />
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => setReloadToken((token) => token + 1)}
              >
                {t("analytics.retry")}
              </Button>
            </div>
          ) : null}

          {phase === "ready" && data ? (
            data.sample_count === 0 ? (
              <EmptyState
                title={t("analytics.empty_title")}
                body={t("analytics.empty_body")}
                confirmedBy="GET /api/analytics/series"
              />
            ) : (
              <>
                {stale ? (
                  <p className="rounded-md border border-status-warning-border bg-status-warning-bg px-2.5 py-2 text-[11px] text-status-warning-ink">
                    {t("analytics.stale_note", {
                      time: formatDateTime(data.last_ts as number, lang),
                    })}
                  </p>
                ) : null}

                <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[11px]">
                  {groups.map((group, index) => (
                    <li
                      key={`${group.unit}-${group.calibrated}-${group.calibration_id ?? "raw"}-${index}`}
                      className="flex flex-wrap items-center gap-1.5"
                    >
                      <span
                        aria-hidden="true"
                        className={cn(
                          "inline-block h-0.5 w-4 rounded-full",
                          index === 0
                            ? "bg-brand"
                            : index === 1
                              ? "bg-status-warning"
                              : "bg-status-critical",
                        )}
                      />
                      <span className="font-medium">{groupLegend(t, group)}</span>
                      {group.calibrated ? (
                        <ProvenanceMarker provenance="estimated" />
                      ) : seriesKind(group) === "raw" ? (
                        <ProvenanceMarker provenance="raw" />
                      ) : null}
                      {group.calibration_version !== null ? (
                        <span className="text-muted-foreground">
                          {t("analytics.calibration_version", {
                            id: group.calibration_id ?? "—",
                            version: group.calibration_version,
                          })}
                        </span>
                      ) : null}
                      <span className="text-muted-foreground">
                        {t("analytics.group_points", {
                          points: group.point_count,
                          samples: group.sample_count,
                        })}
                      </span>
                    </li>
                  ))}
                </ul>

                <SeriesChart
                  groups={groups}
                  start={start}
                  end={end}
                  events={events}
                  selectedEventId={selectedEvent?.id ?? null}
                  onSelectEvent={setSelectedEvent}
                  label={chartLabel}
                />

                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
                  <span>{t("analytics.gap_summary", { count: totalGapCount(groups) })}</span>
                  {data.point_count > 0 ? (
                    <span>{t("analytics.point_summary", { count: data.point_count })}</span>
                  ) : null}
                  {bucketSeconds > 0 ? (
                    <span>{t("analytics.bucket_note", { bucket: bucketSeconds })}</span>
                  ) : (
                    <span>{t("analytics.sample_note")}</span>
                  )}
                </div>

                {groups.some((group) => group.calibrated) ? (
                  <p className="text-[11px] text-muted-foreground">
                    {t("analytics.estimated_note")}
                  </p>
                ) : null}

                <details className="rounded-md border border-line bg-surface-muted/40 p-2">
                  <summary className="cursor-pointer text-xs font-medium">
                    {t("analytics.table_toggle", { count: data.point_count })}
                  </summary>
                  <div className="mt-2 max-h-72 overflow-auto">
                    <table className="w-full text-left text-[11px]">
                      <caption className="sr-only">{t("analytics.table_caption")}</caption>
                      <thead className="sticky top-0 bg-surface-card">
                        <tr className="text-muted-foreground">
                          <th scope="col" className="px-2 py-1 font-medium">
                            {t("analytics.table_time")}
                          </th>
                          <th scope="col" className="px-2 py-1 font-medium">
                            {t("analytics.table_value")}
                          </th>
                          <th scope="col" className="px-2 py-1 font-medium">
                            {t("analytics.table_unit")}
                          </th>
                          <th scope="col" className="px-2 py-1 font-medium">
                            {t("analytics.table_quality")}
                          </th>
                          <th scope="col" className="px-2 py-1 font-medium">
                            {t("analytics.table_samples")}
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {groups.flatMap((group, groupIndex) =>
                          group.points.slice(-100).map((point) => (
                            <tr
                              key={`${groupIndex}-${point.ts}-${point.kind}`}
                              className="border-t border-line/60"
                            >
                              <td className="px-2 py-1 tabular-nums">
                                {formatClockSafe(point.ts, lang)}
                              </td>
                              <td className="px-2 py-1 tabular-nums">
                                {formatPointValue(point)}
                              </td>
                              <td className="px-2 py-1 font-mono">{group.unit}</td>
                              <td className="px-2 py-1">{point.quality}</td>
                              <td className="px-2 py-1 tabular-nums">{point.samples}</td>
                            </tr>
                          )),
                        )}
                      </tbody>
                    </table>
                  </div>
                </details>
              </>
            )
          ) : null}
        </CardContent>
      </Card>

      <Card data-slot="analytics-events">
        <CardHeader>
          <CardTitle className="text-sm">{t("analytics.events_title")}</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-2">
          {events.length === 0 ? (
            <p className="text-xs text-muted-foreground">{t("analytics.no_events")}</p>
          ) : (
            <>
              <ul className="flex flex-col gap-1.5 text-xs">
                {events.slice(-8).reverse().map((event) => (
                  <li key={event.id}>
                    <button
                      type="button"
                      onClick={() => setSelectedEvent(event)}
                      className="flex w-full flex-wrap items-baseline gap-x-2 rounded-md border border-line bg-surface-muted/40 px-2 py-1 text-left hover:bg-surface-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[color:var(--ring)]"
                    >
                      <span className="tabular-nums text-muted-foreground">
                        {formatDateTime(event.ts, lang)}
                      </span>
                      <span className="font-medium">{event.title}</span>
                      <span className="text-[10px] uppercase tracking-wide text-muted-foreground">
                        {event.kind}
                      </span>
                      <span className="font-mono text-[10px] text-muted-foreground">
                        {event.source}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
              {selectedEvent ? (
                <div className="rounded-md border border-line bg-surface-card p-2 text-xs">
                  <p className="font-semibold">{selectedEvent.title}</p>
                  <p className="text-muted-foreground">{selectedEvent.description}</p>
                  <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 text-[11px]">
                    <dt className="text-muted-foreground">{t("analytics.event_time")}</dt>
                    <dd className="tabular-nums">{formatDateTime(selectedEvent.ts, lang)}</dd>
                    <dt className="text-muted-foreground">{t("analytics.event_source")}</dt>
                    <dd className="font-mono">{selectedEvent.source}</dd>
                    <dt className="text-muted-foreground">{t("analytics.event_severity")}</dt>
                    <dd>{selectedEvent.severity}</dd>
                    {Object.entries(selectedEvent.details ?? {}).map(([key, value]) => (
                      <div key={key} className="contents">
                        <dt className="font-mono text-muted-foreground">{key}</dt>
                        <dd className="break-words font-mono">
                          {typeof value === "string" ? value : JSON.stringify(value)}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </div>
              ) : (
                <p className="text-[11px] text-muted-foreground">
                  {t("analytics.event_hint")}
                </p>
              )}
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function formatClockSafe(seconds: number, lang: string): string {
  return new Date(seconds * 1000).toLocaleTimeString(lang, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}
