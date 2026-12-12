"use client";

import { Info, OctagonExclamationPoint, TriangleExclamationPoint } from "lucide-react";

import { useT } from "@/i18n";
import { formatClock } from "@/lib/format";
import { cn } from "@/lib/utils";

export type AlertSeverity = "critical" | "warning" | "info";

type IconComponent = typeof Info;

const TONES: Record<AlertSeverity, { icon: IconComponent; className: string; mark: string }> = {
  critical: {
    icon: OctagonExclamationPoint,
    className: "border-status-critical-border bg-status-critical-bg text-status-critical-ink",
    mark: "text-status-critical",
  },
  warning: {
    icon: TriangleExclamationPoint,
    className: "border-status-warning-border bg-status-warning-bg text-status-warning-ink",
    mark: "text-status-warning",
  },
  info: {
    icon: Info,
    className: "border-line bg-surface-muted text-foreground",
    mark: "text-muted-foreground",
  },
};

const SEVERITY_KEYS = {
  critical: "alert.severity.critical",
  warning: "alert.severity.warning",
  info: "alert.severity.info",
} as const;

interface AlertProps {
  severity: AlertSeverity;
  title: string;
  description: string;
  /** Node or resource this alert is about, in its original form (for example farm_a). */
  nodeId?: string | null;
  raisedAtSec?: number | null;
  updatedAtSec?: number | null;
  nextStep?: string | null;
  /** Where the alert came from. No source means Unknown. */
  source?: string | null;
  /** Optional link slot, for example a detail link. */
  children?: React.ReactNode;
  className?: string;
}

/**
 * Non-modal alert. Display only: there is no acknowledge button because the
 * backend has no acknowledgement endpoint. Only backend-acknowledged state may
 * be shown once that endpoint exists.
 */
export function Alert({
  severity,
  title,
  description,
  nodeId,
  raisedAtSec,
  updatedAtSec,
  nextStep,
  source,
  children,
  className,
}: AlertProps) {
  const { t, lang } = useT();
  const tone = TONES[severity];
  const Icon = tone.icon;

  return (
    <div
      role="group"
      aria-label={t(SEVERITY_KEYS[severity])}
      data-severity={severity}
      className={cn("rounded-md border p-3 text-sm", tone.className, className)}
    >
      <div className="flex items-start gap-2">
        <Icon aria-hidden="true" className={cn("mt-0.5 size-4 shrink-0", tone.mark)} />
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <p className="font-semibold">{title}</p>
          <p className="text-[13px] leading-relaxed">{description}</p>

          <dl className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-[11px] opacity-90">
            {nodeId ? (
              <div className="flex items-center gap-1">
                <dt className="font-medium">{t("alert.affected_node")}:</dt>
                <dd className="font-mono">{nodeId}</dd>
              </div>
            ) : null}
            {raisedAtSec ? (
              <div className="flex items-center gap-1">
                <dt className="font-medium">{t("alert.raised")}:</dt>
                <dd className="tabular-nums">{formatClock(raisedAtSec, lang)}</dd>
              </div>
            ) : null}
            {updatedAtSec ? (
              <div className="flex items-center gap-1">
                <dt className="font-medium">{t("alert.updated")}:</dt>
                <dd className="tabular-nums">{formatClock(updatedAtSec, lang)}</dd>
              </div>
            ) : null}
            <div className="flex items-center gap-1">
              <dt className="font-medium">{t("provenance.label")}:</dt>
              <dd>{source ?? t("alert.source_unknown")}</dd>
            </div>
          </dl>

          {nextStep ? (
            <p className="mt-1 text-[13px]">
              <span className="font-medium">{t("alert.next_step")}: </span>
              {nextStep}
            </p>
          ) : null}

          {children ? <div className="mt-1">{children}</div> : null}
        </div>
      </div>
    </div>
  );
}
