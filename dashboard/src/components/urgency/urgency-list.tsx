"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useT, type TranslationKey } from "@/i18n";
import { consumerLabelKey, packFor } from "@/lib/pack";
import { bandLabelKey, formatScore, urgencyReasonKey } from "@/lib/urgency";
import type { UrgencyNodeRecord } from "@/lib/types";
import { useWorldStore } from "@/store/useWorldStore";
import { selectUrgencyNodes, selectUrgencyPhase, useUrgencyStore } from "@/store/useUrgencyStore";

const BAND_CLASS: Record<string, string> = {
  low: "text-status-healthy-ink",
  moderate: "text-ink-secondary",
  high: "text-status-warning-ink",
  critical: "text-status-critical-ink",
};

function stateLabel(node: UrgencyNodeRecord): TranslationKey {
  if (node.status === "reserved") {
    return "urgency.reserved";
  }
  return node.status === "scored" ? "urgency.scored" : "urgency.insufficient";
}

/**
 * Urgency for every farm slot on the Farms page. Reserved slots and
 * insufficient-data farms are listed, never replaced by a zero.
 */
export function UrgencyList() {
  const { t } = useT();
  const nodes = useUrgencyStore(selectUrgencyNodes);
  const phase = useUrgencyStore(selectUrgencyPhase);
  const error = useUrgencyStore((state) => state.error);
  const activePack = useWorldStore((state) => state.snapshot?.active_pack ?? null);
  const pack = packFor(activePack);

  return (
    <Card data-slot="urgency-list">
      <CardHeader>
        <CardTitle className="text-sm">{t("urgency.title")}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {phase === "error" && nodes.length === 0 ? (
          <p className="text-xs text-status-warning-ink">{t("urgency.error")}</p>
        ) : phase === "idle" || phase === "loading" ? (
          <Skeleton className="h-24 w-full" />
        ) : nodes.length === 0 ? (
          <p className="text-xs text-muted-foreground">{t("urgency.empty")}</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {nodes.map((node) => {
              const label = consumerLabelKey(pack, node.node_id);
              return (
                <li
                  key={node.node_id}
                  data-urgency-status={node.status}
                  className="flex flex-col gap-1 rounded-md border border-line bg-surface-muted/40 p-2"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold">
                      {label ? t(label) : node.node_id}
                    </span>
                    <span className="font-mono text-[10px] text-muted-foreground">
                      {node.node_id}
                    </span>
                    {node.status === "scored" ? (
                      <span className="ml-auto flex items-center gap-2">
                        <span className="text-sm font-semibold tabular-nums">
                          {formatScore(node.score)}
                        </span>
                        <span className={`text-[11px] font-medium ${BAND_CLASS[node.band ?? ""] ?? ""}`}>
                          {t(bandLabelKey(node.band))}
                        </span>
                      </span>
                    ) : (
                      <span className="ml-auto text-[11px] text-muted-foreground">
                        {t(stateLabel(node))}
                      </span>
                    )}
                  </div>

                  {node.status === "scored" ? (
                    <p className="text-[11px] text-muted-foreground">{t("urgency.scale")}</p>
                  ) : node.status === "reserved" ? (
                    <p className="text-[11px] text-muted-foreground">{t("urgency.reserved_note")}</p>
                  ) : (
                    <p className="text-[11px] text-muted-foreground">
                      {t("urgency.reasons")}:{" "}
                      {node.reasons.map((reason) => t(urgencyReasonKey(reason))).join(", ")}
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        {error && nodes.length > 0 ? (
          <p className="text-[11px] text-status-warning-ink">{t("urgency.error_stale")}</p>
        ) : null}
        <p className="text-[11px] leading-relaxed text-muted-foreground">{t("urgency.advisory_note")}</p>
      </CardContent>
    </Card>
  );
}
