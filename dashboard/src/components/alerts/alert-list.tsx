"use client";

import { useMemo } from "react";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { useT } from "@/i18n";
import { alertTypeKey } from "@/lib/alerts";
import { formatRelativeSeconds } from "@/lib/format";
import type { AlertRecord } from "@/lib/types";
import { useNowSecondsRounded } from "@/components/ui/freshness";
import { sortByPriority } from "@/store/useAlertsStore";

/** Compact list of open alerts. Selecting one opens the detail view. */
export function AlertList({
  alerts,
  onSelect,
  emptyBodyKey = "alerts.empty_body",
}: {
  alerts: AlertRecord[];
  onSelect: (alert: AlertRecord) => void;
  emptyBodyKey?: "alerts.empty_body" | "alerts.none_for_node";
}) {
  const { t, lang } = useT();
  const now = useNowSecondsRounded(5);
  const sorted = useMemo(() => sortByPriority(alerts), [alerts]);

  if (sorted.length === 0) {
    return (
      <EmptyState
        title={t("alerts.empty_title")}
        body={t(emptyBodyKey)}
        confirmedBy="GET /api/alerts"
      />
    );
  }

  return (
    <ul className="flex flex-col gap-2">
      {sorted.map((alert) => (
        <li key={alert.id}>
          <Button
            type="button"
            variant="ghost"
            className="h-auto w-full items-start justify-start gap-2 whitespace-normal border border-line bg-surface-muted/50 p-2 text-left"
            onClick={() => onSelect(alert)}
          >
            <span
              aria-hidden="true"
              data-severity={alert.severity}
              className="mt-1 size-2 shrink-0 rounded-full bg-status-neutral data-[severity=critical]:bg-status-critical data-[severity=warning]:bg-status-warning data-[severity=info]:bg-brand"
            />
            <span className="flex min-w-0 flex-1 flex-col gap-0.5">
              <span className="flex flex-wrap items-center gap-x-2 text-[11px] font-medium text-muted-foreground">
                <span>{t(`alert.severity.${alert.severity}`)}</span>
                <span aria-hidden="true">·</span>
                <span>{t(alertTypeKey(alert.type))}</span>
                {alert.status === "acknowledged" ? (
                  <>
                    <span aria-hidden="true">·</span>
                    <span>{t("alerts.status.acknowledged")}</span>
                  </>
                ) : null}
              </span>
              <span className="truncate text-sm font-medium text-foreground">{alert.title}</span>
              <span className="text-[11px] text-muted-foreground">
                {alert.node_id ? <span className="font-mono">{alert.node_id}</span> : null}
                {alert.node_id ? " · " : null}
                {formatRelativeSeconds(
                  Math.max(0, now - alert.last_observed_at),
                  lang,
                )}
              </span>
            </span>
          </Button>
        </li>
      ))}
    </ul>
  );
}
