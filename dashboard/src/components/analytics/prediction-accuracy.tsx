"use client";

import { useEffect, useMemo, useState } from "react";
import { Download, Target } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT } from "@/i18n";
import { downloadForecastExport, fetchForecastEvaluation } from "@/lib/api";
import { formatDateTime, formatNumber } from "@/lib/format";
import type {
  ForecastEvaluationGroup,
  ForecastEvaluationResponse,
  ForecastOfflineValidation,
  ForecastSnapshot,
} from "@/lib/types";

const VIEW_WIDTH = 560;
const VIEW_HEIGHT = 420;
const PAD_LEFT = 58;
const PAD_RIGHT = 20;
const PAD_TOP = 20;
const PAD_BOTTOM = 52;

const GROUP_COLORS = [
  "var(--brand)",
  "var(--status-warning)",
  "var(--status-critical)",
  "var(--status-healthy)",
];

function sourceLabel(source: string, t: ReturnType<typeof useT>["t"]): string {
  const normalized = source.toLowerCase();
  if (normalized.includes("sim")) {
    return t("s18.accuracy.simulator");
  }
  if (normalized.includes("hardware") || normalized.includes("real")) {
    return t("s18.accuracy.hardware");
  }
  return t("s18.accuracy.unknown");
}

function provenanceLabel(
  provenance: string,
  t: ReturnType<typeof useT>["t"],
): string {
  const normalized = provenance.toLowerCase();
  if (normalized.includes("sim")) {
    return t("s18.accuracy.synthetic");
  }
  if (normalized.includes("real") || normalized.includes("hardware")) {
    return t("s18.accuracy.hardware");
  }
  return t("s18.accuracy.unknown");
}

function groupKey(item: {
  farm_id: string;
  horizon_s: number;
  training_provenance: string;
  source: string;
  model_name: string;
  model_version: string | null;
}): string {
  return [
    item.farm_id,
    item.horizon_s,
    item.training_provenance,
    item.source,
    item.model_name,
    item.model_version ?? "",
  ].join("|");
}

function xFor(value: number, low: number, high: number): number {
  const span = Math.max(1e-9, high - low);
  return PAD_LEFT + ((value - low) / span) * (VIEW_WIDTH - PAD_LEFT - PAD_RIGHT);
}

function yFor(value: number, low: number, high: number): number {
  const span = Math.max(1e-9, high - low);
  return PAD_TOP + (1 - (value - low) / span) * (VIEW_HEIGHT - PAD_TOP - PAD_BOTTOM);
}

function formatMetric(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  return formatNumber(value, digits);
}

function formatInterval(
  start: number | null | undefined,
  end: number | null | undefined,
  lang: string,
): string {
  if (start === null || start === undefined || end === null || end === undefined) {
    return "—";
  }
  return `${formatDateTime(start, lang)} – ${formatDateTime(end, lang)}`;
}

function GroupMetrics({
  group,
  lang,
  t,
}: {
  group: ForecastEvaluationGroup;
  lang: string;
  t: ReturnType<typeof useT>["t"];
}) {
  const r2Undefined = group.r2 === null || group.r2 === undefined;
  const unavailable = group.status !== "valid" || group.sample_count === 0;
  return (
    <li
      data-testid="evaluation-group"
      data-model={group.model_name}
      data-provenance={group.training_provenance}
      data-source={group.source}
      className="flex flex-col gap-2 rounded-md border border-line bg-surface-muted/40 p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs font-semibold">
          {t("s18.accuracy.group_label", {
            model: group.model_name,
            version: group.model_version ?? "—",
            provenance: provenanceLabel(group.training_provenance, t),
            source: sourceLabel(group.source, t),
          })}
        </span>
        <span className="rounded-md border border-line bg-surface-card px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
          {unavailable
            ? t("s18.accuracy.status_unavailable")
            : group.sample_count < 2
              ? t("s18.accuracy.status_insufficient")
              : t("s18.accuracy.status_available")}
        </span>
      </div>
      {unavailable ? (
        <p className="text-[11px] text-muted-foreground">
          {t("s18.accuracy.empty_body")}
        </p>
      ) : (
        <dl className="grid grid-cols-2 gap-2 text-[11px] sm:grid-cols-4">
          <div>
            <dt className="text-muted-foreground">
              {t("s18.accuracy.mae")} ({t("s18.accuracy.mae_unit")})
            </dt>
            <dd className="font-semibold tabular-nums" data-testid="metric-mae">
              {formatMetric(group.mae)}%
            </dd>
          </div>
          <div>
            <dt className="text-muted-foreground">{t("s18.accuracy.r2")}</dt>
            <dd className="font-semibold tabular-nums" data-testid="metric-r2">
              {r2Undefined ? t("s18.accuracy.r2_undefined") : formatMetric(group.r2)}
            </dd>
          </div>
          <div>
            <dt className="text-muted-foreground">{t("s18.accuracy.samples")}</dt>
            <dd className="font-semibold tabular-nums" data-testid="metric-samples">
              {group.sample_count}
            </dd>
          </div>
          <div>
            <dt className="text-muted-foreground">{t("s18.accuracy.horizon_label")}</dt>
            <dd className="font-semibold tabular-nums">
              {formatNumber(group.horizon_minutes, 0)} min
            </dd>
          </div>
          <div className="col-span-2">
            <dt className="text-muted-foreground">{t("s18.accuracy.date_range")}</dt>
            <dd className="tabular-nums">
              {formatInterval(group.interval_start, group.interval_end, lang)}
            </dd>
          </div>
          <div>
            <dt className="text-muted-foreground">{t("s18.accuracy.model")}</dt>
            <dd className="font-mono">
              {group.model_name} / {group.model_version ?? "—"}
            </dd>
          </div>
          <div>
            <dt className="text-muted-foreground">{t("s18.accuracy.provenance")}</dt>
            <dd>{provenanceLabel(group.training_provenance, t)}</dd>
          </div>
          <div>
            <dt className="text-muted-foreground">{t("s18.accuracy.source")}</dt>
            <dd>{sourceLabel(group.source, t)}</dd>
          </div>
        </dl>
      )}
      {r2Undefined && !unavailable ? (
        <p className="text-[10px] text-muted-foreground">
          {t("s18.accuracy.r2_undefined_note")}
        </p>
      ) : null}
    </li>
  );
}

function OfflineValidationCard({
  items,
  lang,
  t,
}: {
  items: ForecastOfflineValidation[];
  lang: string;
  t: ReturnType<typeof useT>["t"];
}) {
  return (
    <div
      data-testid="offline-validation"
      className="flex flex-col gap-2 rounded-md border border-line bg-surface-muted/30 p-3"
    >
      <div>
        <h4 className="text-xs font-semibold">{t("s18.accuracy.offline_title")}</h4>
        <p className="text-[11px] text-muted-foreground">
          {t("s18.accuracy.offline_note")}
        </p>
      </div>
      {items.length === 0 ? (
        <p className="text-xs text-muted-foreground">
          {t("s18.accuracy.offline_unavailable")}
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {items.map((item) => {
            const synthetic =
              item.evaluation_source.toLowerCase().includes("synthetic") ||
              item.training_provenance.toLowerCase().includes("sim");
            const persistenceMae =
              item.persistence_baseline &&
              typeof item.persistence_baseline.mae === "number"
                ? item.persistence_baseline.mae
                : null;
            return (
              <li
                key={`${item.farm_id}-${item.horizon_s}-${item.model_name}`}
                className="flex flex-col gap-1.5 rounded-md border border-line bg-surface-card p-2 text-[11px]"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold">
                    {item.model_name} / {item.model_version ?? "—"}
                  </span>
                  <span className="text-muted-foreground">
                    {formatNumber(item.horizon_minutes, 0)} min
                  </span>
                  {synthetic ? (
                    <span
                      data-testid="offline-synthetic-badge"
                      className="rounded-md border border-status-warning-border bg-status-warning-bg px-1.5 py-0.5 text-[10px] font-semibold text-status-warning-ink"
                    >
                      {t("s18.accuracy.offline_synthetic")}
                    </span>
                  ) : null}
                </div>
                <dl className="grid grid-cols-2 gap-x-3 gap-y-1 sm:grid-cols-4">
                  <div>
                    <dt className="text-muted-foreground">
                      {t("s18.accuracy.offline_mae")}
                    </dt>
                    <dd className="font-semibold tabular-nums">
                      {formatMetric(item.mae)}%
                    </dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">
                      {t("s18.accuracy.offline_r2")}
                    </dt>
                    <dd className="font-semibold tabular-nums">
                      {item.r2 === null || item.r2 === undefined
                        ? t("s18.accuracy.r2_undefined")
                        : formatMetric(item.r2)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">
                      {t("s18.accuracy.offline_samples")}
                    </dt>
                    <dd className="font-semibold tabular-nums">{item.sample_count}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">
                      {t("s18.accuracy.offline_persistence")}
                    </dt>
                    <dd className="font-semibold tabular-nums">
                      {persistenceMae === null ? "—" : `${formatMetric(persistenceMae)}%`}
                    </dd>
                  </div>
                  <div className="col-span-2">
                    <dt className="text-muted-foreground">
                      {t("s18.accuracy.offline_interval")}
                    </dt>
                    <dd className="tabular-nums">
                      {formatInterval(item.interval_start, item.interval_end, lang)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">
                      {t("s18.accuracy.offline_provenance")}
                    </dt>
                    <dd>{provenanceLabel(item.training_provenance, t)}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">
                      {t("s18.accuracy.offline_source")}
                    </dt>
                    <dd className="font-mono">{item.evaluation_source}</dd>
                  </div>
                  <div className="col-span-2">
                    <dt className="text-muted-foreground">
                      {t("s18.accuracy.offline_trained")}
                    </dt>
                    <dd className="font-mono">{item.trained_at ?? "—"}</dd>
                  </div>
                </dl>
              </li>
            );
          })}
        </ul>
      )}
      <p className="text-[10px] text-muted-foreground">
        {t("s18.accuracy.offline_synthetic_note")}
      </p>
    </div>
  );
}

export function PredictionAccuracySection({
  farmId,
  farmLabel,
}: {
  farmId: string;
  farmLabel: string;
}) {
  const { t, lang } = useT();
  const [horizon, setHorizon] = useState<30 | 60>(30);
  const [exporting, setExporting] = useState<"accuracy" | "summary" | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const requestKey = `${farmId}:${horizon}:${reloadToken}`;
  const [requestResult, setRequestResult] = useState<{
    key: string;
    evaluation: ForecastEvaluationResponse | null;
    error: string | null;
  } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchForecastEvaluation(
      { farmId, horizonMinutes: horizon },
      controller.signal,
    )
      .then((data) => {
        if (!controller.signal.aborted) {
          setRequestResult({ key: requestKey, evaluation: data, error: null });
        }
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) {
          setRequestResult({
            key: requestKey,
            evaluation: null,
            error: cause instanceof Error ? cause.message : null,
          });
        }
      });
    return () => controller.abort();
  }, [farmId, horizon, reloadToken, requestKey]);

  const currentResult = requestResult?.key === requestKey ? requestResult : null;
  const evaluation = currentResult?.evaluation ?? null;
  const error = currentResult?.error ?? null;
  const phase = currentResult ? (error === null ? "ready" : "error") : "loading";

  const matches = useMemo(() => evaluation?.matches ?? [], [evaluation]);
  const groups = useMemo(() => evaluation?.groups ?? [], [evaluation]);
  const offline = useMemo(
    () =>
      (evaluation?.offline_validation ?? []).filter(
        (item) =>
          item.farm_id === farmId && item.horizon_s === horizon * 60,
      ),
    [evaluation, farmId, horizon],
  );

  const scatterGroups = useMemo(() => {
    const grouped = new Map<
      string,
      { key: string; meta: ForecastSnapshot; points: ForecastSnapshot[] }
    >();
    for (const match of matches) {
      if (
        match.actual_moisture === null ||
        match.actual_timestamp === null ||
        !Number.isFinite(match.predicted_moisture)
      ) {
        continue;
      }
      const key = groupKey(match);
      const existing = grouped.get(key);
      if (existing) {
        existing.points.push(match);
      } else {
        grouped.set(key, { key, meta: match, points: [match] });
      }
    }
    return [...grouped.values()].map((entry, index) => ({
      ...entry,
      color: GROUP_COLORS[index % GROUP_COLORS.length],
    }));
  }, [matches]);

  const hasMatches = matches.length > 0 && scatterGroups.length > 0;
  const scatterDomain = useMemo(() => {
    const values = matches.flatMap((match) =>
      match.actual_moisture !== null
        ? [match.actual_moisture, match.predicted_moisture]
        : [match.predicted_moisture],
    );
    if (values.length === 0) {
      return { low: 0, high: 100 };
    }
    let low = Math.max(0, Math.min(...values) - 5);
    let high = Math.min(100, Math.max(...values) + 5);
    if (high - low < 10) {
      low = Math.max(0, low - 5);
      high = Math.min(100, high + 5);
    }
    return { low, high };
  }, [matches]);
  const counts = evaluation?.counts ?? {};
  const contextModels = [
    ...new Set(
      groups.map(
        (group) => `${group.model_name} / ${group.model_version ?? "—"}`,
      ),
    ),
  ];
  const contextProvenance = [
    ...new Set(groups.map((group) => provenanceLabel(group.training_provenance, t))),
  ];
  const contextSources = [
    ...new Set(groups.map((group) => sourceLabel(group.source, t))),
  ];
  const intervalStart =
    groups.length > 0
      ? Math.min(
          ...groups
            .map((group) => group.interval_start)
            .filter((value): value is number => value !== null),
        )
      : null;
  const intervalEnd =
    groups.length > 0
      ? Math.max(
          ...groups
            .map((group) => group.interval_end)
            .filter((value): value is number => value !== null),
        )
      : null;

  const handleExport = async (kind: "accuracy" | "summary") => {
    if (!hasMatches) {
      return;
    }
    setExporting(kind);
    setExportError(null);
    try {
      await downloadForecastExport({
        kind,
        farmId,
        horizonMinutes: horizon,
      });
    } catch (cause) {
      setExportError(cause instanceof Error ? cause.message : "export failed");
    } finally {
      setExporting(null);
    }
  };

  const ticks = Array.from(
    { length: 5 },
    (_, index) =>
      scatterDomain.low + ((scatterDomain.high - scatterDomain.low) * index) / 4,
  );

  return (
    <>
      <Card data-slot="prediction-accuracy">
        <CardHeader>
          <CardTitle className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span className="flex items-center gap-2">
              <Target aria-hidden="true" className="size-4" />
              {t("s18.accuracy.title")}
            </span>
            <span className="flex flex-wrap items-center gap-2">
              <div
                role="group"
                aria-label={t("s18.accuracy.horizon")}
                className="flex gap-1 rounded-md border border-line bg-surface-muted p-0.5"
              >
                {([30, 60] as const).map((value) => (
                  <Button
                    key={value}
                    type="button"
                    size="sm"
                    variant={horizon === value ? "secondary" : "ghost"}
                    aria-pressed={horizon === value}
                    onClick={() => setHorizon(value)}
                  >
                    {t(
                      value === 30
                        ? "s18.accuracy.horizon_30"
                        : "s18.accuracy.horizon_60",
                    )}
                  </Button>
                ))}
              </div>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => handleExport("accuracy")}
                disabled={!hasMatches || exporting !== null}
                title={
                  hasMatches
                    ? t("s18.accuracy.export_accuracy")
                    : t("s18.accuracy.export_unavailable")
                }
              >
                <Download aria-hidden="true" className="size-3.5" />
                {exporting === "accuracy"
                  ? t("s18.accuracy.exporting")
                  : t("s18.accuracy.export_accuracy")}
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => handleExport("summary")}
                disabled={!hasMatches || exporting !== null}
                title={
                  hasMatches
                    ? t("s18.accuracy.export_summary")
                    : t("s18.accuracy.export_unavailable")
                }
              >
                <Download aria-hidden="true" className="size-3.5" />
                {exporting === "summary"
                  ? t("s18.accuracy.exporting")
                  : t("s18.accuracy.export_summary")}
              </Button>
            </span>
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <p className="text-[11px] text-muted-foreground">
            {t("s18.accuracy.description")}
          </p>

          {phase === "loading" ? (
            <p className="text-xs text-muted-foreground">{t("s18.accuracy.loading")}</p>
          ) : null}
          {phase === "error" ? (
            <div className="flex flex-col items-start gap-2">
              <p role="alert" className="text-xs text-status-warning-ink">
                {t("s18.accuracy.error")} {error ? `(${error})` : ""}
              </p>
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

          {phase === "ready" && evaluation ? (
            <>
              <div
                data-testid="operational-evaluation"
                className="flex flex-col gap-2 rounded-md border border-line bg-surface-muted/30 p-3"
              >
                <div>
                  <h4 className="text-xs font-semibold">
                    {t("s18.accuracy.operational_title")}
                  </h4>
                  <p className="text-[11px] text-muted-foreground">
                    {t("s18.accuracy.operational_note")}
                  </p>
                </div>

                <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted-foreground">
                  <span>
                    {t("s18.accuracy.snapshots")}: {counts.total ?? 0}
                  </span>
                  <span>
                    {t("s18.accuracy.matched")}: {counts.matched ?? 0}
                  </span>
                  <span>
                    {t("s18.accuracy.awaiting")}: {counts.awaiting_actual ?? 0}
                  </span>
                  <span>
                    {t("s18.accuracy.unmatched")}: {counts.unmatched ?? 0}
                  </span>
                </div>

                {!hasMatches ? (
                  <div
                    role="status"
                    data-testid="accuracy-empty"
                    className="rounded-md border border-status-warning-border bg-status-warning-bg px-2.5 py-2 text-[11px] text-status-warning-ink"
                  >
                    <p className="font-semibold">{t("s18.accuracy.empty_title")}</p>
                    <p>
                      {(counts.total ?? 0) > 0
                        ? t("s18.accuracy.empty_body")
                        : t("s18.accuracy.empty_none")}
                    </p>
                  </div>
                ) : (
                  <>
                    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[11px]">
                      {scatterGroups.map((entry) => (
                        <li key={entry.key} className="flex items-center gap-1.5">
                          <span
                            aria-hidden="true"
                            className="inline-block size-2.5 rounded-full"
                            style={{ backgroundColor: entry.color }}
                          />
                          {t("s18.accuracy.group_label", {
                            model: entry.meta.model_name,
                            version: entry.meta.model_version ?? "—",
                            provenance: provenanceLabel(
                              entry.meta.training_provenance,
                              t,
                            ),
                            source: sourceLabel(entry.meta.source, t),
                          })}
                        </li>
                      ))}
                    </ul>

                    <div
                      data-testid="accuracy-scatter"
                      className="relative mx-auto w-full max-w-2xl rounded-md border border-line bg-surface-card"
                    >
                      <svg
                        role="img"
                        aria-label={t("s18.accuracy.chart_label", {
                          farm: farmLabel,
                          horizon,
                        })}
                        className="h-auto w-full"
                        viewBox={`0 0 ${VIEW_WIDTH} ${VIEW_HEIGHT}`}
                      >
                        {ticks.map((tick) => (
                          <g key={`grid-${tick}`}>
                            <line
                              x1={xFor(tick, scatterDomain.low, scatterDomain.high)}
                              x2={xFor(tick, scatterDomain.low, scatterDomain.high)}
                              y1={PAD_TOP}
                              y2={VIEW_HEIGHT - PAD_BOTTOM}
                              stroke="var(--line)"
                              strokeWidth={1}
                            />
                            <line
                              x1={PAD_LEFT}
                              x2={VIEW_WIDTH - PAD_RIGHT}
                              y1={yFor(tick, scatterDomain.low, scatterDomain.high)}
                              y2={yFor(tick, scatterDomain.low, scatterDomain.high)}
                              stroke="var(--line)"
                              strokeWidth={1}
                            />
                            <text
                              x={xFor(tick, scatterDomain.low, scatterDomain.high)}
                              y={VIEW_HEIGHT - PAD_BOTTOM + 16}
                              textAnchor="middle"
                              fontSize={10}
                              fill="var(--muted-foreground)"
                            >
                              {formatNumber(tick, 1)}%
                            </text>
                            <text
                              x={PAD_LEFT - 8}
                              y={yFor(tick, scatterDomain.low, scatterDomain.high) + 3}
                              textAnchor="end"
                              fontSize={10}
                              fill="var(--muted-foreground)"
                            >
                              {formatNumber(tick, 1)}%
                            </text>
                          </g>
                        ))}
                        <line
                          data-testid="accuracy-diagonal"
                          x1={xFor(scatterDomain.low, scatterDomain.low, scatterDomain.high)}
                          y1={yFor(scatterDomain.low, scatterDomain.low, scatterDomain.high)}
                          x2={xFor(scatterDomain.high, scatterDomain.low, scatterDomain.high)}
                          y2={yFor(scatterDomain.high, scatterDomain.low, scatterDomain.high)}
                          stroke="var(--line-strong)"
                          strokeWidth={1.5}
                          strokeDasharray="6 4"
                        />
                        <text
                          x={xFor(
                            scatterDomain.low +
                              (scatterDomain.high - scatterDomain.low) * 0.68,
                            scatterDomain.low,
                            scatterDomain.high,
                          )}
                          y={yFor(
                            scatterDomain.low +
                              (scatterDomain.high - scatterDomain.low) * 0.8,
                            scatterDomain.low,
                            scatterDomain.high,
                          )}
                          fontSize={10}
                          fill="var(--muted-foreground)"
                        >
                          {t("s18.accuracy.diagonal")}
                        </text>
                        <text
                          x={(PAD_LEFT + VIEW_WIDTH - PAD_RIGHT) / 2}
                          y={VIEW_HEIGHT - 10}
                          textAnchor="middle"
                          fontSize={11}
                          fill="var(--foreground)"
                        >
                          {t("s18.accuracy.axis_actual")}
                        </text>
                        <text
                          x={14}
                          y={(PAD_TOP + VIEW_HEIGHT - PAD_BOTTOM) / 2}
                          textAnchor="middle"
                          fontSize={11}
                          fill="var(--foreground)"
                          transform={`rotate(-90 14 ${(PAD_TOP + VIEW_HEIGHT - PAD_BOTTOM) / 2})`}
                        >
                          {t("s18.accuracy.axis_predicted")}
                        </text>

                        {scatterGroups.map((entry) => (
                          <g
                            key={entry.key}
                            data-testid="accuracy-series"
                            data-model={entry.meta.model_name}
                            data-provenance={entry.meta.training_provenance}
                            data-source={entry.meta.source}
                          >
                            {entry.points.map((point) => (
                              <circle
                                key={point.id}
                                data-testid="accuracy-point"
                                data-actual={point.actual_moisture}
                                data-predicted={point.predicted_moisture}
                                cx={xFor(
                                  point.actual_moisture as number,
                                  scatterDomain.low,
                                  scatterDomain.high,
                                )}
                                cy={yFor(
                                  point.predicted_moisture,
                                  scatterDomain.low,
                                  scatterDomain.high,
                                )}
                                r={4}
                                fill={entry.color}
                                fillOpacity={0.8}
                                stroke="var(--surface-card)"
                                strokeWidth={1}
                              >
                                <title>
                                  {t("s18.accuracy.point_tooltip", {
                                    actual: formatNumber(point.actual_moisture, 2),
                                    predicted: formatNumber(point.predicted_moisture, 2),
                                    time: formatDateTime(
                                      point.target_timestamp ?? 0,
                                      lang,
                                    ),
                                  })}
                                </title>
                              </circle>
                            ))}
                          </g>
                        ))}
                      </svg>
                    </div>

                    <ul className="flex flex-col gap-2">
                      {groups.map((group) => (
                        <GroupMetrics
                          key={groupKey(group)}
                          group={group}
                          lang={lang}
                          t={t}
                        />
                      ))}
                    </ul>
                    <p className="text-[10px] text-muted-foreground">
                      {t("s18.accuracy.multiple_groups_note")}
                    </p>
                  </>
                )}
              </div>

              {exportError ? (
                <p role="alert" className="text-[11px] text-status-warning-ink">
                  {t("s18.accuracy.export_error", { message: exportError })}
                </p>
              ) : null}

              <OfflineValidationCard items={offline} lang={lang} t={t} />
              <p className="text-[10px] text-muted-foreground">
                {t("s18.accuracy.export_note")}
              </p>
            </>
          ) : null}
        </CardContent>
      </Card>

      <Card
        data-slot="forecast-evaluation-context"
        data-testid="forecast-evaluation-context"
      >
        <CardHeader>
          <CardTitle className="text-sm">{t("s18.accuracy.context_title")}</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-2">
          <dl className="grid grid-cols-1 gap-x-4 gap-y-2 text-[11px] sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <dt className="text-muted-foreground">
                {t("s18.accuracy.context_farm")}
              </dt>
              <dd className="font-semibold">
                {farmLabel} ({farmId})
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">
                {t("s18.accuracy.context_horizon")}
              </dt>
              <dd className="font-semibold">{horizon} min</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">
                {t("s18.accuracy.context_model")}
              </dt>
              <dd className="font-mono">
                {contextModels.length > 0
                  ? contextModels.join(", ")
                  : t("s18.accuracy.context_none")}
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">
                {t("s18.accuracy.context_samples")}
              </dt>
              <dd className="font-semibold tabular-nums">
                {evaluation ? (counts.matched ?? 0) : t("s18.accuracy.context_none")}
              </dd>
            </div>
            <div className="sm:col-span-2">
              <dt className="text-muted-foreground">
                {t("s18.accuracy.context_interval")}
              </dt>
              <dd className="tabular-nums">
                {formatInterval(intervalStart, intervalEnd, lang)}
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">
                {t("s18.accuracy.context_provenance")}
              </dt>
              <dd>
                {contextProvenance.length > 0
                  ? contextProvenance.join(", ")
                  : t("s18.accuracy.context_none")}
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">
                {t("s18.accuracy.context_source")}
              </dt>
              <dd>
                {contextSources.length > 0
                  ? contextSources.join(", ")
                  : t("s18.accuracy.context_none")}
              </dd>
            </div>
            <div className="sm:col-span-2">
              <dt className="text-muted-foreground">
                {t("s18.accuracy.context_updated")}
              </dt>
              <dd className="tabular-nums">
                {evaluation
                  ? formatDateTime(evaluation.generated_at, lang)
                  : t("s18.accuracy.context_none")}
              </dd>
            </div>
          </dl>
          <p className="text-[10px] text-muted-foreground">
            {t("s18.accuracy.context_note")}
          </p>
        </CardContent>
      </Card>
    </>
  );
}
