"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/i18n";
import {
  allocationConstraintKey,
  allocationReasonKey,
  formatLitres,
  formatSeconds,
  sortedAllocationEntries,
} from "@/lib/allocation";
import { consumerLabelKey, packFor } from "@/lib/pack";
import type { AllocationEntry } from "@/lib/types";
import { useWorldStore } from "@/store/useWorldStore";
import {
  selectAllocationPhase,
  selectAllocationPlan,
  useAllocationStore,
} from "@/store/useAllocationStore";

function EntryRow({ entry }: { entry: AllocationEntry }) {
  const { t } = useT();
  const activePack = useWorldStore((state) => state.snapshot?.active_pack ?? null);
  const pack = packFor(activePack);
  const label = consumerLabelKey(pack, entry.node_id);
  const constraint = allocationConstraintKey(entry.limiting_constraint);

  return (
    <li
      data-allocation-reason={entry.reason}
      className="flex flex-col gap-1 rounded-md border border-line bg-surface-muted/40 p-2"
    >
      <div className="flex flex-wrap items-center gap-2">
        {entry.priority_rank !== null ? (
          <span className="rounded border border-line px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
            #{entry.priority_rank}
          </span>
        ) : null}
        <span className="text-xs font-semibold">{label ? t(label) : entry.node_id}</span>
        <span className="font-mono text-[10px] text-muted-foreground">{entry.node_id}</span>
        <span className="ml-auto text-[11px] font-medium">
          {t(allocationReasonKey(entry.reason))}
        </span>
      </div>

      <div className="flex flex-wrap gap-x-4 gap-y-0.5 text-[11px] text-muted-foreground">
        <span>
          {t("allocation.urgency")}:{" "}
          <span className="tabular-nums">
            {entry.urgency_score === null ? t("allocation.no_value") : entry.urgency_score.toFixed(2)}
          </span>
        </span>
        <span>
          {t("allocation.requested")}:{" "}
          <span className="tabular-nums">{formatLitres(entry.requested_litres)} L</span>
        </span>
        <span>
          {t("allocation.grant")}:{" "}
          <span className="tabular-nums">{formatLitres(entry.allocated_litres)} L</span>
        </span>
        <span>
          {t("allocation.runtime")}:{" "}
          <span className="tabular-nums">{formatSeconds(entry.proposed_runtime_s)} s</span>
        </span>
      </div>

      {constraint ? (
        <p className="text-[10px] text-muted-foreground">
          {t("allocation.constraint")}: {t(constraint)}
        </p>
      ) : null}
    </li>
  );
}

/**
 * Allocation preview for the Farms page. Every farm gets a clear result,
 * including reserved slots and farms with insufficient data.
 */
export function AllocationList() {
  const { t } = useT();
  const plan = useAllocationStore(selectAllocationPlan);
  const phase = useAllocationStore(selectAllocationPhase);
  const error = useAllocationStore((state) => state.error);

  return (
    <Card data-slot="allocation-list">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <span>{t("allocation.title")}</span>
          <span className="rounded-md border border-line bg-surface-muted px-2 py-0.5 text-[10px] font-semibold tracking-wide text-status-warning-ink">
            {t("allocation.badge")}
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {phase === "error" && plan === null ? (
          <p className="text-xs text-status-warning-ink">{t("allocation.error")}</p>
        ) : plan === null || phase === "loading" ? (
          <Skeleton className="h-24 w-full" />
        ) : (
          <>
            <p className="text-[11px] text-muted-foreground">
              {t("allocation.status")}: {t("allocation.badge")}
            </p>
            {plan.budget ? (
              <div className="grid grid-cols-2 gap-x-4 gap-y-1 rounded-md border border-line bg-surface-muted/40 p-2 text-[11px]">
                <span className="text-muted-foreground">{t("allocation.volume")}</span>
                <span className="tabular-nums">{formatLitres(plan.budget.volume_l)} L</span>
                <span className="text-muted-foreground">{t("allocation.reserve")}</span>
                <span className="tabular-nums">{formatLitres(plan.budget.reserve_floor_l)} L</span>
                <span className="text-muted-foreground">{t("allocation.available")}</span>
                <span className="tabular-nums">{formatLitres(plan.budget.available_l)} L</span>
                <span className="text-muted-foreground">{t("allocation.allocated")}</span>
                <span className="tabular-nums">{formatLitres(plan.budget.allocated_l)} L</span>
                <span className="text-muted-foreground">{t("allocation.remaining")}</span>
                <span className="tabular-nums">{formatLitres(plan.budget.remaining_l)} L</span>
              </div>
            ) : null}

            {plan.budget?.available_l === null ? (
              <p className="text-[11px] leading-relaxed text-status-warning-ink">
                {t("allocation.volume_unavailable_body")}
              </p>
            ) : null}

            {plan.consumers.length === 0 ? (
              <p className="text-xs text-muted-foreground">{t("allocation.empty")}</p>
            ) : (
              <ul className="flex flex-col gap-2">
                {sortedAllocationEntries(plan.consumers).map((entry) => (
                  <EntryRow key={entry.node_id} entry={entry} />
                ))}
              </ul>
            )}
          </>
        )}

        {error && plan ? (
          <p className="text-[11px] text-status-warning-ink">{t("allocation.error_stale")}</p>
        ) : null}
        <p className="text-[11px] leading-relaxed text-muted-foreground">
          {t("allocation.execution_note")}
        </p>
      </CardContent>
    </Card>
  );
}
