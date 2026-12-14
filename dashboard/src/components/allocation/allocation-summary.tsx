"use client";

import Link from "next/link";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT } from "@/i18n";
import {
  allocationStatusKey,
  formatLitres,
  sortedAllocationEntries,
} from "@/lib/allocation";
import { consumerLabelKey, packFor } from "@/lib/pack";
import { useWorldStore } from "@/store/useWorldStore";
import {
  allocatedConsumers,
  selectAllocationPlan,
  useAllocationStore,
} from "@/store/useAllocationStore";

/**
 * Compact Home summary of the allocation preview. It shows proposals only:
 * no pump command, no completion claim and no invented budget.
 */
export function AllocationSummary() {
  const { t } = useT();
  const plan = useAllocationStore(selectAllocationPlan);
  const phase = useAllocationStore((state) => state.phase);
  const error = useAllocationStore((state) => state.error);
  const activePack = useWorldStore((state) => state.snapshot?.active_pack ?? null);
  const pack = packFor(activePack);

  const available = plan?.budget?.available_l ?? null;
  const granted = plan ? allocatedConsumers(plan) : [];
  const labelFor = (nodeId: string) => {
    const key = consumerLabelKey(pack, nodeId);
    return key ? t(key) : nodeId;
  };
  const ranked = plan ? sortedAllocationEntries(plan.consumers).filter((item) => item.allocated) : [];

  return (
    <Card data-slot="allocation-summary">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <span>{t("allocation.home.title")}</span>
          <span className="rounded-md border border-line bg-surface-muted px-2 py-0.5 text-[10px] font-semibold tracking-wide text-status-warning-ink">
            {t("allocation.badge")}
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {phase === "error" && plan === null ? (
          <p className="text-xs text-status-warning-ink">{t("allocation.error")}</p>
        ) : plan === null ? (
          <p className="text-sm text-muted-foreground">{t("allocation.loading")}</p>
        ) : (
          <>
            {available === null ? (
              <>
                <p className="text-sm font-medium text-foreground">
                  {t("allocation.volume_unavailable")}
                </p>
                <p className="text-[11px] leading-relaxed text-muted-foreground">
                  {t("allocation.volume_unavailable_body")}
                </p>
              </>
            ) : (
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
                <dt className="text-muted-foreground">{t("allocation.available")}</dt>
                <dd className="tabular-nums">{formatLitres(available)} L</dd>
                <dt className="text-muted-foreground">{t("allocation.allocated")}</dt>
                <dd className="tabular-nums">{formatLitres(plan.summary?.total_allocated_l)} L</dd>
                <dt className="text-muted-foreground">{t("allocation.remaining")}</dt>
                <dd className="tabular-nums">{formatLitres(plan.summary?.unallocated_l)} L</dd>
              </dl>
            )}

            <p className="text-[11px] text-muted-foreground">
              {plan.status === "PREVIEW"
                ? t("allocation.home.summary", {
                    allocated: formatLitres(plan.summary?.total_allocated_l),
                    available: formatLitres(available),
                  })
                : t(allocationStatusKey(plan.status))}
            </p>

            {granted.length > 0 ? (
              <p className="text-[11px] text-ink-secondary">
                {t("allocation.home.highest", {
                  farm: labelFor(granted[0].node_id),
                })}
              </p>
            ) : (
              <p className="text-[11px] text-muted-foreground">{t("allocation.home.none")}</p>
            )}

            {ranked.length > 1 ? (
              <p className="text-[11px] text-muted-foreground">
                {t("allocation.home.others", { count: ranked.length - 1 })}
              </p>
            ) : null}

            <Link
              href="/farms"
              className="text-xs font-medium text-brand underline-offset-4 hover:underline"
            >
              {t("allocation.home.view")}
            </Link>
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
