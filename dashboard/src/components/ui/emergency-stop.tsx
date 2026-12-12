"use client";

import { Power } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useT } from "@/i18n";
import { useUiStore } from "@/store/useUiStore";

/**
 * Emergency stop. Disabled until the backend kill-switch endpoint exists and is
 * verified (target S-15). Never shown as actionable in Presentation View.
 */
export function EmergencyStop() {
  const { t } = useT();
  const view = useUiStore((state) => state.view);

  if (view === "presentation") {
    return null;
  }

  const reasonId = "emergency-stop-reason";

  return (
    <div className="flex items-center">
      <Tooltip>
        <TooltipTrigger asChild>
          <span className="inline-flex">
            <Button
              type="button"
              variant="destructive"
              size="sm"
              disabled
              aria-disabled="true"
              aria-describedby={reasonId}
              className="gap-1.5"
            >
              <Power aria-hidden="true" className="size-4" />
              <span className="sr-only">{t("emergency.title")}: </span>
              <span>{t("emergency.disabled")}</span>
            </Button>
          </span>
        </TooltipTrigger>
        <TooltipContent className="max-w-xs">{t("emergency.reason")}</TooltipContent>
      </Tooltip>
      <p id={reasonId} className="sr-only">
        {t("emergency.title")}. {t("emergency.reason")}
      </p>
    </div>
  );
}
