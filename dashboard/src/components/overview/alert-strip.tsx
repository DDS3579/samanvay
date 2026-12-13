"use client";

import { useMemo, useState } from "react";

import { AlertsSheet } from "@/components/alerts/alerts-sheet";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/i18n";
import { alertTypeKey } from "@/lib/alerts";
import { formatRelativeSeconds } from "@/lib/format";
import { useNowSecondsRounded } from "@/components/ui/freshness";
import type { AlertRecord } from "@/lib/types";
import {
  alertCounts,
  openAlerts,
  selectAlertError,
  selectAlertPhase,
  selectAlerts,
  sortByPriority,
  useAlertsStore,
} from "@/store/useAlertsStore";

function severityTone(alert: AlertRecord): "critical" | "warning" | "info" {
  return alert.severity;
}

/**
 * Home alert strip. It shows the highest open alert and opens the full list.
 * A loading or failed alert request never looks like an all-clear.
 */
export function AlertStrip() {
  const { t, lang } = useT();
  const alerts = useAlertsStore(selectAlerts);
  const phase = useAlertsStore(selectAlertPhase);
  const error = useAlertsStore(selectAlertError);
  const [sheetOpen, setSheetOpen] = useState(false);
  const now = useNowSecondsRounded(5);

  const current = useMemo(() => sortByPriority(openAlerts(alerts)), [alerts]);
  const counts = useMemo(() => alertCounts(alerts), [alerts]);
  const top = current[0] ?? null;

  return (
    <Card data-slot="alert-strip">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <span>{t("home.alerts.section")}</span>
          {phase === "ready" && counts.open > 0 ? (
            <span className="inline-flex items-center rounded-md border border-status-warning-border bg-status-warning-bg px-2 py-0.5 text-[11px] font-medium text-status-warning-ink">
              {t("alerts.open_count", { count: counts.open })}
            </span>
          ) : null}
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {phase === "idle" || phase === "loading" ? (
          <div className="flex flex-col gap-2" aria-busy="true">
            <p className="text-xs text-muted-foreground">{t("alerts.loading")}</p>
            <Skeleton className="h-16 w-full" />
          </div>
        ) : phase === "error" ? (
          <Alert
            severity="warning"
            title={t("alerts.error_title")}
            description={error ?? t("alerts.error_body")}
            source={null}
          />
        ) : top === null ? (
          <EmptyState
            title={t("alerts.empty_title")}
            body={t("alerts.empty_body")}
            confirmedBy="GET /api/alerts"
          />
        ) : (
          <>
            <Alert
              severity={severityTone(top)}
              title={top.title}
              description={top.description}
              nodeId={top.node_id}
              raisedAtSec={top.created_at}
              updatedAtSec={top.last_observed_at}
              nextStep={top.suggested_action}
              source={`${t(alertTypeKey(top.type))} · ${top.source}`}
            >
              <p className="text-[11px] opacity-90">
                {t("alerts.last_observed_relative", {
                  time: formatRelativeSeconds(
                    Math.max(0, now - top.last_observed_at),
                    lang,
                  ),
                })}
              </p>
            </Alert>

            <div className="flex flex-wrap items-center gap-2">
              <Button type="button" size="sm" variant="outline" onClick={() => setSheetOpen(true)}>
                {counts.open > 1
                  ? t("alerts.view_all_count", { count: counts.open })
                  : t("alerts.view_all")}
              </Button>
              {counts.critical > 0 ? (
                <span className="text-[11px] text-muted-foreground">
                  {t("alerts.critical_count", { count: counts.critical })}
                </span>
              ) : null}
            </div>
          </>
        )}

        {phase === "ready" && top !== null ? (
          <p className="text-[11px] text-muted-foreground">{t("alerts.source_note")}</p>
        ) : null}
      </CardContent>

      <AlertsSheet open={sheetOpen} onOpenChange={setSheetOpen} />
    </Card>
  );
}
