"use client";

import { useMemo, useState } from "react";
import { Bell } from "lucide-react";

import { AlertsSheet } from "@/components/alerts/alerts-sheet";
import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";
import { alertCounts, selectAlerts, useAlertsStore } from "@/store/useAlertsStore";

export function NotificationButton() {
  const { t } = useT();
  const alerts = useAlertsStore(selectAlerts);
  const [open, setOpen] = useState(false);
  const counts = useMemo(() => alertCounts(alerts), [alerts]);

  return (
    <>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className="relative size-9"
        onClick={() => setOpen(true)}
        aria-label={
          counts.open > 0
            ? t("alerts.bell_open_count", { count: counts.open })
            : t("topbar.notifications")
        }
      >
        <Bell aria-hidden="true" className="size-4" />
        {counts.open > 0 ? (
          <span
            aria-hidden="true"
            className="absolute -right-0.5 -top-0.5 inline-flex min-w-4 items-center justify-center rounded-full bg-status-critical px-1 text-[10px] font-semibold leading-4 text-white"
          >
            {counts.open > 9 ? "9+" : counts.open}
          </span>
        ) : null}
        <span className="sr-only">{t("topbar.notifications")}</span>
      </Button>

      <AlertsSheet open={open} onOpenChange={setOpen} />
    </>
  );
}
