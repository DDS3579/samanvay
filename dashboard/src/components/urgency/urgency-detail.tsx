"use client";

import { useT } from "@/i18n";
import { formatClock, formatNumber } from "@/lib/format";
import {
  URGENCY_COMPONENTS,
  bandLabelKey,
  componentLabelKey,
  formatScore,
  urgencyReasonKey,
} from "@/lib/urgency";
import type { UrgencyNodeRecord } from "@/lib/types";

function Value({ value }: { value: number | null }) {
  if (value === null) {
    return <span className="text-muted-foreground">—</span>;
  }
  return <span className="tabular-nums">{formatNumber(value, 2)}</span>;
}

/**
 * Full component breakdown for one farm. Each unavailable value keeps its
 * reason; nothing is shown as zero.
 */
export function UrgencyDetail({ node }: { node: UrgencyNodeRecord }) {
  const { t, lang } = useT();
  const trend = node.trend;
  const moisture = node.moisture;

  return (
    <section className="flex flex-col gap-2" data-slot="urgency-detail">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        {t("urgency.title")}
      </h3>

      {node.status === "reserved" ? (
        <p className="text-xs text-muted-foreground">{t("urgency.reserved_note")}</p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xl font-semibold tabular-nums">{formatScore(node.score)}</span>
            <span className="rounded-md border border-line bg-surface-muted px-2 py-0.5 text-[11px] font-medium">
              {node.status === "scored" ? t(bandLabelKey(node.band)) : t("urgency.insufficient")}
            </span>
            <span className="text-[10px] text-muted-foreground">{t("urgency.scale")}</span>
          </div>

          {node.status !== "scored" ? (
            <ul className="flex list-disc flex-col gap-0.5 pl-4 text-[11px] text-muted-foreground">
              {node.reasons.map((reason) => (
                <li key={reason}>{t(urgencyReasonKey(reason))}</li>
              ))}
            </ul>
          ) : null}

          <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]">
            {URGENCY_COMPONENTS.map((key) => {
              const component = node.components[key];
              return (
                <div key={key} className="col-span-2 flex items-center justify-between gap-2 border-b border-line/60 py-0.5 last:border-0">
                  <dt className="text-muted-foreground">{t(componentLabelKey(key))}</dt>
                  <dd className="flex items-center gap-2">
                    {component && component.available ? (
                      <Value value={component.value} />
                    ) : (
                      <span className="text-muted-foreground">{t("urgency.component.unavailable")}</span>
                    )}
                    {component?.weight !== null && component?.weight !== undefined ? (
                      <span className="text-[10px] text-muted-foreground">
                        {t("urgency.weight", { weight: formatNumber(component.weight, 2) })}
                      </span>
                    ) : null}
                  </dd>
                </div>
              );
            })}
          </dl>

          <div className="flex flex-col gap-0.5 text-[11px] text-muted-foreground">
            <p>
              {t("urgency.moisture")}:{" "}
              {moisture?.value === null || moisture?.value === undefined ? (
                t("metric.no_value")
              ) : (
                <span className="tabular-nums text-ink-secondary">
                  {formatNumber(moisture.value, 1)} {moisture.unit}
                </span>
              )}
              {moisture ? ` · ${t("analytics.table_quality")}: ${moisture.quality}` : ""}
            </p>
            <p>
              {t("urgency.thresholds", {
                target: node.policy.target ?? "—",
                wilt: node.policy.wilt ?? "—",
                critical: node.policy.critical ?? "—",
              })}
            </p>
          </div>

          {trend ? (
            <div className="flex flex-col gap-0.5 text-[11px] text-muted-foreground">
              <p>{t("urgency.ttc.method", { method: trend.method })}</p>
              <p>
                {t("urgency.ttc.window", {
                  start:
                    trend.observation_start === null
                      ? "—"
                      : formatClock(trend.observation_start, lang),
                  end:
                    trend.observation_end === null
                      ? "—"
                      : formatClock(trend.observation_end, lang),
                })}
              </p>
              <p>{t("urgency.ttc.samples", { count: trend.sample_count })}</p>
              {trend.slope !== null ? (
                <p>
                  {t("urgency.ttc.slope", {
                    slope: formatNumber(trend.slope, 2),
                    unit: trend.slope_unit,
                  })}
                </p>
              ) : null}
              {trend.ttc_hours !== null ? (
                <p>{t("urgency.ttc.estimate", { hours: formatNumber(trend.ttc_hours, 1) })}</p>
              ) : (
                <p>
                  {trend.ttc_reason === "already_critical"
                    ? t("urgency.ttc.already_critical")
                    : trend.ttc_reason === "TTC_NOT_PROJECTED"
                      ? t("urgency.ttc.no_decline")
                      : t("urgency.ttc.unavailable")}
                </p>
              )}
            </div>
          ) : (
            <p className="text-[11px] text-muted-foreground">{t("urgency.ttc.unavailable")}</p>
          )}

          <div className="flex flex-col gap-0.5 text-[11px] text-muted-foreground">
            <p className="font-medium text-ink-secondary">{t("urgency.watering")}</p>
            {node.watering ? (
              <p>
                {formatClock(node.watering.completed_at, lang)} ·{" "}
                {t("urgency.hours_since", {
                  hours: formatNumber(node.watering.hours_since, 1),
                })}
              </p>
            ) : (
              <p>{t("urgency.watering.none")}</p>
            )}
          </div>

          <div className="flex flex-col gap-0.5 text-[11px] text-muted-foreground">
            <p className="font-medium text-ink-secondary">{t("urgency.rain.title")}</p>
            <p>
              {node.rain.applied
                ? t("urgency.rain.applied", {
                    probability: node.rain.probability_pct ?? "—",
                    margin: node.rain.discount?.margin_pct ?? "—",
                  })
                : node.rain.available
                  ? t("urgency.rain.not_applied", {
                      probability: node.rain.probability_pct ?? "—",
                    })
                  : t("urgency.rain.unavailable")}
            </p>
          </div>
        </>
      )}

      <p className="text-[10px] leading-relaxed text-muted-foreground">{t("urgency.method_note")}</p>
      <p className="text-[10px] text-muted-foreground">
        {t("urgency.provenance", { source: node.provenance })}
      </p>
    </section>
  );
}
