"use client";

import Link from "next/link";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT } from "@/i18n";
import { consumerLabelKey } from "@/lib/pack";
import { bandLabelKey, formatScore, rankedUrgency } from "@/lib/urgency";
import { useWorldStore } from "@/store/useWorldStore";
import { selectUrgencyNodes, useUrgencyStore } from "@/store/useUrgencyStore";
import { packFor } from "@/lib/pack";

/**
 * Compact Home summary. It names the active farm with the highest valid score
 * and nothing else: no pump recommendation and no allocation.
 */
export function UrgencySummary() {
  const { t } = useT();
  const nodes = useUrgencyStore(selectUrgencyNodes);
  const activePack = useWorldStore((state) => state.snapshot?.active_pack ?? null);
  const pack = packFor(activePack);
  const ranked = rankedUrgency(nodes);
  const highest = ranked[0] ?? null;
  const label = highest ? consumerLabelKey(pack, highest.node_id) : null;

  return (
    <Card data-slot="urgency-summary">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <span>{t("urgency.home.title")}</span>
          {highest ? (
            <span className="text-[11px] font-normal text-muted-foreground">
              {t("urgency.generated", { time: new Date(highest.generated_at * 1000).toLocaleTimeString() })}
            </span>
          ) : null}
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {nodes.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("urgency.home.none")}</p>
        ) : highest ? (
          <>
            <p className="text-sm font-medium text-foreground">
              {t("urgency.home.highest", {
                farm: label ? t(label) : highest.node_id,
              })}
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-2xl font-semibold tabular-nums">
                {formatScore(highest.score)}
              </span>
              <span className="rounded-md border border-line bg-surface-muted px-2 py-0.5 text-xs font-medium">
                {t(bandLabelKey(highest.band))}
              </span>
              <span className="text-[11px] text-muted-foreground">{t("urgency.scale")}</span>
            </div>
            <p className="text-[11px] leading-relaxed text-muted-foreground">
              {t("urgency.home.others", { count: Math.max(ranked.length - 1, 0) })}
            </p>
            <Link href="/farms" className="text-xs font-medium text-brand underline-offset-4 hover:underline">
              {t("urgency.home.view")}
            </Link>
          </>
        ) : (
          <>
            <p className="text-sm font-medium text-foreground">{t("urgency.home.none")}</p>
            <p className="text-[11px] leading-relaxed text-muted-foreground">
              {t("urgency.home.none_body")}
            </p>
          </>
        )}
        <p className="text-[11px] leading-relaxed text-muted-foreground">{t("urgency.method_note")}</p>
        <p className="text-[11px] leading-relaxed text-muted-foreground">{t("urgency.advisory_note")}</p>
      </CardContent>
    </Card>
  );
}
