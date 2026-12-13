"use client";

import Link from "next/link";
import {
  ArrowUpRight,
  CircleCheck,
  CircleDashed,
  CircleSlash,
  TriangleExclamationPoint,
} from "lucide-react";

import { Freshness } from "@/components/ui/freshness";
import { usePreflight } from "@/hooks/use-preflight";
import { useT } from "@/i18n";
import { READINESS_STATUS_KEYS, type ReadinessItem, type ReadinessStatus } from "@/lib/readiness";
import { cn } from "@/lib/utils";

const STATUS_STYLE: Record<ReadinessStatus, { icon: typeof CircleCheck; className: string }> = {
  ready: {
    icon: CircleCheck,
    className: "border-status-healthy-border bg-status-healthy-bg text-status-healthy-ink",
  },
  warning: {
    icon: TriangleExclamationPoint,
    className: "border-status-warning-border bg-status-warning-bg text-status-warning-ink",
  },
  not_ready: {
    icon: CircleSlash,
    className: "border-status-critical-border bg-status-critical-bg text-status-critical-ink",
  },
  unknown: {
    icon: CircleDashed,
    className: "border-status-neutral-border bg-status-neutral-bg text-status-neutral-ink",
  },
};

const OVERALL_STYLE = {
  ready: STATUS_STYLE.ready.className,
  ready_with_warnings: STATUS_STYLE.warning.className,
  not_ready: STATUS_STYLE.not_ready.className,
  unknown: STATUS_STYLE.unknown.className,
} as const;

const OVERALL_ICON = {
  ready: CircleCheck,
  ready_with_warnings: TriangleExclamationPoint,
  not_ready: CircleSlash,
  unknown: CircleDashed,
} as const;

/**
 * One-glance readiness grid. Every row comes from computeReadiness, which
 * never marks the system Ready on API health alone.
 */
export function PreflightPanel() {
  const { t } = useT();
  const { report, checkedAt } = usePreflight();
  const OverallIcon = OVERALL_ICON[report.overall];

  return (
    <div className="flex flex-col gap-3" data-slot="preflight">
      <div
        data-overall={report.overall}
        role="status"
        aria-live="polite"
        className={cn(
          "flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md border px-3 py-2 text-sm font-semibold",
          OVERALL_STYLE[report.overall],
        )}
      >
        <OverallIcon aria-hidden="true" className="size-4 shrink-0" />
        <span>{t("control.preflight.overall")}: </span>
        <span>{t(report.overallKey)}</span>
        <span className="ml-auto inline-flex items-center gap-1 text-[11px] font-normal">
          <span>{t("control.preflight.checked")}</span>
          {checkedAt === null ? (
            <span className="text-muted-foreground">{t("control.preflight.not_checked")}</span>
          ) : (
            <Freshness timestampSec={checkedAt} staleAfterSec={60} />
          )}
        </span>
      </div>

      <ul className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
        {report.items.map((item) => (
          <ReadinessCard key={item.id} item={item} />
        ))}
      </ul>
    </div>
  );
}

function ReadinessCard({ item }: { item: ReadinessItem }) {
  const { t } = useT();
  const style = STATUS_STYLE[item.status];
  const Icon = style.icon;

  return (
    <li
      data-readiness={item.id}
      data-status={item.status}
      className="flex flex-col gap-1.5 rounded-md border border-line bg-surface-card p-3"
    >
      <div className="flex items-start gap-2">
        <Icon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <p className="text-sm font-semibold leading-tight">{t(item.labelKey)}</p>
          <span
            className={cn(
              "inline-flex w-fit items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] font-medium",
              style.className,
            )}
          >
            {t(READINESS_STATUS_KEYS[item.status])}
          </span>
        </div>
      </div>

      <p className="text-[11px] leading-relaxed text-muted-foreground">
        {t(item.descriptionKey)}
      </p>
      <p className="text-[11px] leading-relaxed">{t(item.detailKey, item.detailVars)}</p>
      <p className="text-[11px] leading-relaxed text-muted-foreground">
        {t("control.preflight.check_hint", { text: t(item.checkKey) })}
      </p>

      {item.href ? (
        <Link
          href={item.href}
          className="mt-auto inline-flex w-fit items-center gap-1 text-[11px] font-medium text-brand hover:underline"
        >
          {t("control.preflight.open")}
          <ArrowUpRight aria-hidden="true" className="size-3" />
        </Link>
      ) : null}
    </li>
  );
}
