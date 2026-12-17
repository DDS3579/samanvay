"use client";

import { useState } from "react";
import { Power } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";
import { useControlStore } from "@/store/useControlStore";
import { useUiStore } from "@/store/useUiStore";

/**
 * Software emergency stop (S-15). It latches the backend kill switch and
 * requests OFF for simulated pumps. It is not a physical power disconnect.
 */
export function EmergencyStop() {
  const { t } = useT();
  const view = useUiStore((state) => state.view);
  const status = useControlStore((state) => state.status);
  const busy = useControlStore((state) => state.busy);
  const activate = useControlStore((state) => state.activate);
  const [confirming, setConfirming] = useState(false);

  if (view === "presentation") {
    return null;
  }

  const active = status?.kill_switch.active === true;

  if (active) {
    return (
      <Button
        type="button"
        variant="destructive"
        size="sm"
        disabled
        aria-label={t("emergency.active")}
        className="gap-1.5"
      >
        <Power aria-hidden="true" className="size-4" />
        <span>{t("emergency.active")}</span>
      </Button>
    );
  }

  if (confirming) {
    return (
      <div className="flex items-center gap-1">
        <Button
          type="button"
          variant="destructive"
          size="sm"
          disabled={busy !== null}
          onClick={() => {
            void activate("Operator activated the software kill switch");
            setConfirming(false);
          }}
          className="gap-1.5"
        >
          <Power aria-hidden="true" className="size-4" />
          <span>{t("emergency.confirm")}</span>
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => setConfirming(false)}
        >
          {t("common.close")}
        </Button>
      </div>
    );
  }

  return (
    <Button
      type="button"
      variant="destructive"
      size="sm"
      onClick={() => setConfirming(true)}
      className="gap-1.5"
    >
      <Power aria-hidden="true" className="size-4" />
      <span>{t("emergency.activate")}</span>
    </Button>
  );
}
