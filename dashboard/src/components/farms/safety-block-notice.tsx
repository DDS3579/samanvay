"use client";

import { ShieldAlert } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT } from "@/i18n";
import { consumerLabelKey, packFor } from "@/lib/pack";
import { plainBlockedReason } from "@/lib/safety";
import type { SafetyEvaluation } from "@/lib/types";
import { selectSafetyEvaluations, useSafetyStore } from "@/store/useSafetyStore";
import { useWorldStore } from "@/store/useWorldStore";

/** Latest BLOCK per farm, as a short plain-language reason. No rule codes here. */
export function latestBlocksByNode(
  evaluations: SafetyEvaluation[],
): SafetyEvaluation[] {
  const seen = new Set<string>();
  const latest: SafetyEvaluation[] = [];
  const sorted = [...evaluations].sort(
    (left, right) =>
      right.evaluated_at - left.evaluated_at ||
      right.evaluation_id.localeCompare(left.evaluation_id),
  );
  for (const evaluation of sorted) {
    if (evaluation.outcome !== "BLOCK" || seen.has(evaluation.node_id)) {
      continue;
    }
    seen.add(evaluation.node_id);
    latest.push(evaluation);
  }
  return latest;
}

/**
 * Farms-page notice for currently blocked commands. It shows plain language
 * only; internal rule codes stay in the Control audit view.
 */
export function SafetyBlockNotice() {
  const { t } = useT();
  const evaluations = useSafetyStore(selectSafetyEvaluations);
  const pack = packFor(useWorldStore((state) => state.snapshot?.active_pack ?? null));
  const blocks = latestBlocksByNode(evaluations);
  if (blocks.length === 0) {
    return null;
  }
  return (
    <Card data-slot="safety-block-notice">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-sm">
          <ShieldAlert aria-hidden="true" className="size-4 text-status-warning-ink" />
          {t("safety.recent")}
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        <ul className="flex flex-col gap-2">
          {blocks.map((evaluation) => {
            const key = consumerLabelKey(pack, evaluation.node_id);
            const node = key ? t(key) : evaluation.node_id;
            return (
              <li
                key={evaluation.evaluation_id}
                className="rounded-md border border-status-warning-border bg-status-warning-bg px-2.5 py-2 text-[11px] leading-relaxed text-status-warning-ink"
                data-blocked-node={evaluation.node_id}
              >
                <p className="font-semibold">
                  {t("safety.farm_blocked_title", { node })}
                </p>
                <p>{t(plainBlockedReason(evaluation))}</p>
              </li>
            );
          })}
        </ul>
        <p className="text-[10px] text-muted-foreground">
          {t("safety.farm_blocked_note")}
        </p>
      </CardContent>
    </Card>
  );
}
