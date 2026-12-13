"use client";

import { useMemo, useRef, useState } from "react";

import { useT } from "@/i18n";
import { formatDateTime, formatNumber } from "@/lib/format";
import { nearestIndex, segmentPoints, yDomain } from "@/lib/series";
import type { AnalyticsEvent, SeriesGroup, SeriesPoint } from "@/lib/types";
import { cn } from "@/lib/utils";

const VIEW_WIDTH = 1000;
const VIEW_HEIGHT = 300;
const PADDING_LEFT = 0;
const PADDING_RIGHT = 0;
const PADDING_TOP = 8;
const PADDING_BOTTOM = 8;

const SERIES_STROKE = [
  "var(--brand)",
  "var(--status-warning)",
  "var(--status-critical)",
  "var(--status-healthy)",
];

interface HoverEntry {
  group: SeriesGroup;
  point: SeriesPoint;
}

function pointX(ts: number, start: number, end: number): number {
  const span = Math.max(1, end - start);
  return PADDING_LEFT + ((ts - start) / span) * (VIEW_WIDTH - PADDING_LEFT - PADDING_RIGHT);
}

function pointY(value: number, min: number, max: number): number {
  const span = Math.max(1e-9, max - min);
  return (
    PADDING_TOP + (1 - (value - min) / span) * (VIEW_HEIGHT - PADDING_TOP - PADDING_BOTTOM)
  );
}

/**
 * Accessible SVG line chart.
 *
 * Lines are split at every recorded gap, so a missing interval never becomes a
 * continuous line. Individual samples can be inspected with the pointer or the
 * arrow keys. Event markers are real persisted events only.
 */
export function SeriesChart({
  groups,
  start,
  end,
  events,
  selectedEventId,
  onSelectEvent,
  label,
}: {
  groups: SeriesGroup[];
  start: number;
  end: number;
  events: AnalyticsEvent[];
  selectedEventId: string | null;
  onSelectEvent: (event: AnalyticsEvent) => void;
  label: string;
}) {
  const { t, lang } = useT();
  const containerRef = useRef<HTMLDivElement>(null);
  const [cursor, setCursor] = useState<{ ts: number; entries: HoverEntry[] } | null>(null);

  const domain = useMemo(() => yDomain(groups), [groups]);

  const allPoints = useMemo(
    () =>
      groups
        .flatMap((group) => group.points.map((point) => ({ group, point })))
        .filter((item) => item.point.value !== null)
        .sort((left, right) => left.point.ts - right.point.ts),
    [groups],
  );

  const paths = useMemo(
    () =>
      groups.map((group, index) => ({
        key: `${group.unit}-${group.calibrated}-${group.calibration_id ?? "raw"}-${index}`,
        color: SERIES_STROKE[index % SERIES_STROKE.length],
        dashed: !group.calibrated,
        segments: segmentPoints(group.points, group.gaps).map((segment) =>
          segment
            .filter((point) => point.value !== null)
            .map((point) => `${pointX(point.ts, start, end)},${pointY(point.value as number, domain.min, domain.max)}`)
            .join(" L "),
        ),
      })),
    [groups, start, end, domain],
  );

  const xTicks = useMemo(() => {
    const count = 4;
    return Array.from({ length: count + 1 }, (_, index) => start + ((end - start) * index) / count);
  }, [start, end]);

  const showCursor = (ts: number) => {
    if (allPoints.length === 0) {
      return;
    }
    const index = nearestIndex(
      allPoints.map((item) => item.point),
      ts,
    );
    const target = allPoints[index]?.point;
    if (!target) {
      return;
    }
    const entries = groups
      .map((group) => {
        const point = group.points[nearestIndex(group.points, target.ts)];
        return point && Math.abs(point.ts - target.ts) <= Math.max(60, (end - start) / 120)
          ? { group, point }
          : null;
      })
      .filter((entry): entry is HoverEntry => entry !== null);
    setCursor({ ts: target.ts, entries });
  };

  const onPointerMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const rect = containerRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) {
      return;
    }
    const ratio = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
    showCursor(start + ratio * (end - start));
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (allPoints.length === 0) {
      return;
    }
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      event.preventDefault();
      const currentTs = cursor?.ts ?? allPoints[allPoints.length - 1].point.ts;
      const index = nearestIndex(
        allPoints.map((item) => item.point),
        currentTs,
      );
      const next = Math.min(
        allPoints.length - 1,
        Math.max(0, index + (event.key === "ArrowRight" ? 1 : -1)),
      );
      showCursor(allPoints[next].point.ts);
    } else if (event.key === "Escape") {
      setCursor(null);
    }
  };

  const cursorLeft =
    cursor !== null ? ((cursor.ts - start) / Math.max(1, end - start)) * 100 : 0;
  const cursorLabel =
    cursor !== null
      ? cursor.entries.map(
          ({ group, point }) =>
            `${group.calibrated ? t("analytics.calibrated_legend") : group.unit} ${formatNumber(point.value, 1)} ${group.unit}`,
        )
      : "";

  const visibleEvents = events.slice(-40);

  return (
    <div className="flex flex-col gap-2">
      <div className="relative">
        <div className="flex gap-2">
          <div className="relative flex-1">
            <div
              ref={containerRef}
              role="group"
              aria-label={label}
              aria-describedby="series-chart-help"
              tabIndex={0}
              onPointerMove={onPointerMove}
              onPointerLeave={() => setCursor(null)}
              onKeyDown={onKeyDown}
              className="relative h-52 w-full rounded-md border border-line bg-surface-card focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[color:var(--ring)] sm:h-64"
            >
              <svg
                aria-hidden="true"
                className="absolute inset-0 h-full w-full"
                viewBox={`0 0 ${VIEW_WIDTH} ${VIEW_HEIGHT}`}
                preserveAspectRatio="none"
              >
                {[0, 0.25, 0.5, 0.75, 1].map((ratio) => (
                  <line
                    key={ratio}
                    x1={0}
                    x2={VIEW_WIDTH}
                    y1={PADDING_TOP + ratio * (VIEW_HEIGHT - PADDING_TOP - PADDING_BOTTOM)}
                    y2={PADDING_TOP + ratio * (VIEW_HEIGHT - PADDING_TOP - PADDING_BOTTOM)}
                    stroke="var(--line)"
                    strokeWidth={1}
                    vectorEffect="non-scaling-stroke"
                  />
                ))}

                {paths.map((path) => (
                  <g key={path.key}>
                    {path.segments.map((segment, index) => (
                      <path
                        key={index}
                        d={`M ${segment}`}
                        fill="none"
                        stroke={path.color}
                        strokeWidth={2}
                        strokeDasharray={path.dashed ? "5 4" : undefined}
                        strokeLinejoin="round"
                        strokeLinecap="round"
                        vectorEffect="non-scaling-stroke"
                      />
                    ))}
                  </g>
                ))}

                {cursor !== null ? (
                  <line
                    x1={pointX(cursor.ts, start, end)}
                    x2={pointX(cursor.ts, start, end)}
                    y1={0}
                    y2={VIEW_HEIGHT}
                    stroke="var(--line-strong)"
                    strokeWidth={1}
                    vectorEffect="non-scaling-stroke"
                  />
                ) : null}
              </svg>

              {visibleEvents.map((event) => {
                const left = ((event.ts - start) / Math.max(1, end - start)) * 100;
                if (left < 0 || left > 100) {
                  return null;
                }
                return (
                  <button
                    key={event.id}
                    type="button"
                    data-selected={selectedEventId === event.id ? "true" : "false"}
                    onClick={() => onSelectEvent(event)}
                    aria-label={t("analytics.marker_aria", {
                      time: formatDateTime(event.ts, lang),
                      title: event.title,
                    })}
                    title={event.title}
                    style={{ left: `${left}%` }}
                    className={cn(
                      "absolute top-1 z-10 flex size-5 -translate-x-1/2 items-center justify-center rounded-full border bg-surface-card text-[10px] font-semibold shadow-sm",
                      "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[color:var(--ring)]",
                      event.severity === "critical"
                        ? "border-status-critical-border text-status-critical-ink"
                        : event.severity === "warning"
                          ? "border-status-warning-border text-status-warning-ink"
                          : "border-line text-muted-foreground",
                      selectedEventId === event.id ? "ring-2 ring-[color:var(--ring)]" : "",
                    )}
                  >
                    {event.kind === "alert" || event.kind === "alert_resolved" ? "!" : "•"}
                  </button>
                );
              })}

              {cursor !== null ? (
                <div
                  role="status"
                  aria-live="polite"
                  className="pointer-events-none absolute top-8 z-20 min-w-40 -translate-x-1/2 rounded-md border border-line bg-surface-card p-2 text-[11px] shadow-md"
                  style={{ left: `${Math.min(88, Math.max(12, cursorLeft))}%` }}
                >
                  <p className="font-medium tabular-nums">{formatDateTime(cursor.ts, lang)}</p>
                  {cursor.entries.length === 0 ? (
                    <p className="text-muted-foreground">{t("analytics.no_value_at_time")}</p>
                  ) : (
                    <ul className="mt-1 flex flex-col gap-0.5">
                      {cursor.entries.map(({ group, point }, index) => (
                        <li key={`${group.unit}-${index}`} className="flex flex-wrap gap-x-1">
                          <span className="text-muted-foreground">
                            {group.calibrated ? t("analytics.calibrated_legend") : group.unit}
                          </span>
                          <span className="font-semibold tabular-nums">
                            {formatNumber(point.value, 1)} {group.unit}
                          </span>
                          <span className="text-muted-foreground">
                            · {t("analytics.tooltip_quality", { quality: point.quality })}
                          </span>
                          {point.kind === "bucket" ? (
                            <span className="text-muted-foreground">
                              · {t("analytics.tooltip_samples", { count: point.samples })}
                            </span>
                          ) : null}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ) : null}
            </div>

            <p id="series-chart-help" className="sr-only">
              {t("analytics.chart_help")}
            </p>

            <div className="mt-1 flex justify-between text-[10px] tabular-nums text-muted-foreground">
              {xTicks.map((tick) => (
                <span key={tick}>{new Date(tick * 1000).toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit" })}</span>
              ))}
            </div>
          </div>

          <div className="flex w-14 shrink-0 flex-col justify-between pb-5 text-right text-[10px] tabular-nums text-muted-foreground">
            <span>{formatNumber(domain.max, 1)}</span>
            <span>{formatNumber((domain.max + domain.min) / 2, 1)}</span>
            <span>{formatNumber(domain.min, 1)}</span>
          </div>
        </div>

        <p className="sr-only">{cursorLabel}</p>
      </div>
    </div>
  );
}
