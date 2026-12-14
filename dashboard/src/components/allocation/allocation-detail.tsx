"use client";

import { useT } from "@/i18n";
import {
  allocationConstraintKey,
  allocationReasonKey,
  formatLitres,
  formatSeconds,
} from "@/lib/allocation";
import { useAllocationStore } from "@/store/useAllocationStore";

/**
 * One farm's allocation proposal. A missing grant stays "no allocation", and
 * the reason always says why.
 */
export function AllocationDetail({ nodeId }: { nodeId: string }) {
  const { t } = useT();
  const plan = useAllocationStore((state) => state.plan);
  const entry = plan?.consumers.find((item) => item.node_id === nodeId) ?? null;
  const constraint = entry ? allocationConstraintKey(entry.limiting_constraint) : null;

  return (
    <section className="flex flex-col gap-2" data-slot="allocation-detail">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          {t("allocation.title")}
        </h3>
        <span className="rounded border border-line bg-surface-muted px-1.5 py-0.5 text-[9px] font-semibold text-status-warning-ink">
          {t("allocation.badge")}
        </span>
      </div>

      {!plan || !entry ? (
        <p className="text-[11px] text-muted-foreground">{t("allocation.empty")}</p>
      ) : (
        <>
          <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]">
            <dt className="text-muted-foreground">{t("allocation.priority")}</dt>
            <dd className="tabular-nums">
              {entry.priority_rank === null ? t("allocation.not_ranked") : `#${entry.priority_rank}`}
            </dd>
            <dt className="text-muted-foreground">{t("allocation.urgency")}</dt>
            <dd className="tabular-nums">
              {entry.urgency_score === null ? t("allocation.no_value") : entry.urgency_score.toFixed(2)}
            </dd>
            <dt className="text-muted-foreground">{t("allocation.moisture")}</dt>
            <dd className="tabular-nums">
              {entry.current_moisture === null ? t("allocation.no_value") : `${entry.current_moisture.toFixed(1)} %`}
            </dd>
            <dt className="text-muted-foreground">{t("allocation.target")}</dt>
            <dd className="tabular-nums">
              {entry.target_moisture === null ? t("allocation.no_value") : `${entry.target_moisture.toFixed(1)} %`}
            </dd>
            <dt className="text-muted-foreground">{t("allocation.conversion")}</dt>
            <dd className="tabular-nums">
              {entry.pct_per_litre === null
                ? t("allocation.no_value")
                : `${entry.pct_per_litre.toFixed(2)} %/L`}
            </dd>
            <dt className="text-muted-foreground">{t("allocation.requested")}</dt>
            <dd className="tabular-nums">{formatLitres(entry.requested_litres)} L</dd>
            <dt className="text-muted-foreground">{t("allocation.grant")}</dt>
            <dd className="tabular-nums">{formatLitres(entry.allocated_litres)} L</dd>
            <dt className="text-muted-foreground">{t("allocation.runtime")}</dt>
            <dd className="tabular-nums">{formatSeconds(entry.proposed_runtime_s)} s</dd>
            <dt className="text-muted-foreground">{t("allocation.max_delivery")}</dt>
            <dd className="tabular-nums">{formatLitres(entry.max_delivery_l)} L</dd>
            <dt className="text-muted-foreground">{t("allocation.reason")}</dt>
            <dd>{t(allocationReasonKey(entry.reason))}</dd>
          </dl>

          {constraint ? (
            <p className="text-[11px] text-muted-foreground">
              {t("allocation.constraint")}: {t(constraint)}
            </p>
          ) : null}
          {entry.detail ? (
            <p className="text-[10px] leading-relaxed text-muted-foreground">{entry.detail}</p>
          ) : null}
        </>
      )}

      <p className="text-[10px] leading-relaxed text-muted-foreground">
        {t("allocation.execution_note")}
      </p>
    </section>
  );
}
