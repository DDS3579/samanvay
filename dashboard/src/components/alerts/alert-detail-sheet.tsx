"use client";

import { useState } from "react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { StatusBadge } from "@/components/ui/status-badge";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { useT } from "@/i18n";
import { ALERT_STATUS_KEYS, alertTypeKey } from "@/lib/alerts";
import { acknowledgeAlert } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { AlertRecord } from "@/lib/types";
import { useAlertsStore } from "@/store/useAlertsStore";
import { cn } from "@/lib/utils";

function evidenceValue(value: unknown): string {
  if (value === null || value === undefined) {
    return "—";
  }
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  return JSON.stringify(value);
}

/**
 * Alert detail with an acknowledgement action.
 *
 * Acknowledgement is sent to the backend and only the returned record is
 * shown. It never resolves the alert; only the alert engine can do that.
 */
export function AlertDetailSheet({
  alert,
  onClose,
}: {
  alert: AlertRecord | null;
  onClose: () => void;
}) {
  if (!alert) {
    return null;
  }
  // Keyed by ID so a drawer for a different alert never keeps stale pending or
  // error state. This is a remount, not an effect that sets state.
  return <AlertDetailContent key={alert.id} alert={alert} onClose={onClose} />;
}

function AlertDetailContent({
  alert,
  onClose,
}: {
  alert: AlertRecord;
  onClose: () => void;
}) {
  const { t, lang } = useT();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const applyAlert = useAlertsStore((state) => state.applyAlert);
  const stored = useAlertsStore((state) =>
    state.alerts.find((entry) => entry.id === alert.id),
  );

  // The store copy wins, so an acknowledgement updates the open drawer at once.
  const shown = stored ?? alert;
  const isResolved = shown.status === "resolved";
  const isAcknowledged = shown.status === "acknowledged";
  const evidence = Object.entries(shown.evidence ?? {}).sort(([left], [right]) =>
    left.localeCompare(right),
  );

  const acknowledge = async () => {
    setPending(true);
    setError(null);
    try {
      const updated = await acknowledgeAlert(alert.id);
      applyAlert(updated);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("alerts.ack_error"));
    } finally {
      setPending(false);
    }
  };

  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent side="right" className="w-full max-w-md">
        <SheetHeader>
          <SheetTitle>{t("alerts.detail_title")}</SheetTitle>
          <SheetDescription className="font-mono text-[11px]">{shown.id}</SheetDescription>
        </SheetHeader>

        <ScrollArea className="h-[calc(100dvh-8rem)] px-4 pb-6">
          <div className="flex flex-col gap-4 pt-2">
            <div className="flex flex-wrap items-center gap-2">
              <span
                data-severity={shown.severity}
                className={cn(
                  "inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-medium",
                  shown.severity === "critical"
                    ? "border-status-critical-border bg-status-critical-bg text-status-critical-ink"
                    : shown.severity === "warning"
                      ? "border-status-warning-border bg-status-warning-bg text-status-warning-ink"
                      : "border-line bg-surface-muted text-foreground",
                )}
              >
                {t(`alert.severity.${shown.severity}`)}
              </span>
              <StatusBadge status={isResolved ? "healthy" : isAcknowledged ? "attention" : "critical"} />
              <span className="text-[11px] text-muted-foreground">
                {t(alertTypeKey(shown.type))}
              </span>
            </div>

            <Alert
              severity={shown.severity}
              title={shown.title}
              description={shown.description}
              nodeId={shown.node_id}
              raisedAtSec={shown.created_at}
              updatedAtSec={shown.last_observed_at}
              nextStep={shown.suggested_action}
              source={shown.source}
            />

            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-xs">
              <dt className="text-muted-foreground">{t("alerts.status")}</dt>
              <dd>{t(ALERT_STATUS_KEYS[shown.status])}</dd>
              {shown.metric ? (
                <>
                  <dt className="text-muted-foreground">{t("analytics.metric")}</dt>
                  <dd className="font-mono">{shown.metric}</dd>
                </>
              ) : null}
              <dt className="text-muted-foreground">{t("alerts.started")}</dt>
              <dd className="tabular-nums">{formatDateTime(shown.created_at, lang)}</dd>
              <dt className="text-muted-foreground">{t("alerts.last_observed")}</dt>
              <dd className="tabular-nums">{formatDateTime(shown.last_observed_at, lang)}</dd>
              {shown.acknowledged_at ? (
                <>
                  <dt className="text-muted-foreground">{t("alerts.acknowledged")}</dt>
                  <dd className="tabular-nums">
                    {formatDateTime(shown.acknowledged_at, lang)}
                    {shown.acknowledged_by ? ` · ${shown.acknowledged_by}` : ""}
                  </dd>
                </>
              ) : null}
              {shown.resolved_at ? (
                <>
                  <dt className="text-muted-foreground">{t("alerts.resolved")}</dt>
                  <dd className="tabular-nums">{formatDateTime(shown.resolved_at, lang)}</dd>
                </>
              ) : null}
              <dt className="text-muted-foreground">{t("alerts.source")}</dt>
              <dd className="font-mono text-[11px]">{shown.source}</dd>
            </dl>

            <section className="flex flex-col gap-1.5">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                {t("alerts.evidence")}
              </h3>
              {evidence.length === 0 ? (
                <p className="text-xs text-muted-foreground">{t("alerts.evidence_empty")}</p>
              ) : (
                <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[11px]">
                  {evidence.map(([key, value]) => (
                    <div key={key} className="contents">
                      <dt className="font-mono text-muted-foreground">{key}</dt>
                      <dd className="break-words font-mono">{evidenceValue(value)}</dd>
                    </div>
                  ))}
                </dl>
              )}
            </section>

            {isResolved ? (
              <p className="text-xs text-muted-foreground">{t("alerts.resolved_note")}</p>
            ) : isAcknowledged ? (
              <p className="text-xs text-muted-foreground">{t("alerts.acknowledged_note")}</p>
            ) : (
              <Button type="button" onClick={acknowledge} disabled={pending} className="self-start">
                {pending ? t("alerts.acknowledging") : t("alerts.acknowledge")}
              </Button>
            )}

            {error ? <p className="text-xs text-status-critical-ink">{error}</p> : null}

            <Button type="button" variant="outline" size="sm" onClick={onClose} className="self-start">
              {t("common.close")}
            </Button>
          </div>
        </ScrollArea>
      </SheetContent>
    </Sheet>
  );
}
