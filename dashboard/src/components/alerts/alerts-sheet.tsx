"use client";

import { useMemo, useState } from "react";

import { AlertDetailSheet } from "@/components/alerts/alert-detail-sheet";
import { AlertList } from "@/components/alerts/alert-list";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { useT } from "@/i18n";
import type { AlertRecord } from "@/lib/types";
import { openAlerts, useAlertsStore } from "@/store/useAlertsStore";

/** All open alerts in a sheet, with the detail view on top. */
export function AlertsSheet({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { t } = useT();
  const alerts = useAlertsStore((state) => state.alerts);
  const [selected, setSelected] = useState<AlertRecord | null>(null);

  const current = useMemo(() => openAlerts(alerts), [alerts]);

  return (
    <>
      <Sheet
        open={open}
        onOpenChange={(next) => {
          if (!next) {
            setSelected(null);
          }
          onOpenChange(next);
        }}
      >
        <SheetContent side="right" className="w-full max-w-md">
          <SheetHeader>
            <SheetTitle>{t("alerts.title")}</SheetTitle>
            <SheetDescription>
              {t("alerts.sheet_description", { count: current.length })}
            </SheetDescription>
          </SheetHeader>
          <ScrollArea className="h-[calc(100dvh-6rem)] px-4 pb-6">
            <AlertList alerts={current} onSelect={setSelected} />
          </ScrollArea>
        </SheetContent>
      </Sheet>

      <AlertDetailSheet alert={selected} onClose={() => setSelected(null)} />
    </>
  );
}
