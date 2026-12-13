"use client";

import { Hand } from "lucide-react";

import { useT } from "@/i18n";

/**
 * Try-it step.
 *
 * The backend exposes no safe, approved demonstration action, so this step has
 * no button. A button that cannot act would be a fake control.
 */
export function TryStep() {
  const { t } = useT();

  return (
    <div className="flex flex-col gap-6">
      <h2 className="text-2xl font-semibold tracking-tight">{t("presentation.try.title")}</h2>

      <div
        data-try-state="unavailable"
        className="rounded-md border border-dashed border-line bg-surface-muted/50 p-4"
      >
        <p className="flex items-center gap-2 text-sm font-semibold">
          <Hand aria-hidden="true" className="size-4 text-status-neutral-ink" />
          {t("presentation.try.unavailable_title")}
        </p>
        <p className="mt-1 text-sm leading-relaxed text-muted-foreground">
          {t("presentation.try.unavailable_body")}
        </p>
      </div>

      <p className="text-xs text-muted-foreground">{t("presentation.try.safety_note")}</p>
    </div>
  );
}
