"use client";

import { CircleDashed } from "lucide-react";

import { useT } from "@/i18n";
import { useWorldStore } from "@/store/useWorldStore";

/**
 * Decision step.
 *
 * The backend has no decision content: `intelligence.decision` reports
 * `available: false` and no decision record exists in state or on the stream.
 * Nothing is invented to fill the frame.
 */
export function DecisionStep() {
  const { t } = useT();
  const decision = useWorldStore((state) => state.snapshot?.intelligence.decision ?? null);

  const available = decision?.available === true;

  return (
    <div className="flex flex-col gap-6">
      <h2 className="text-2xl font-semibold tracking-tight">{t("presentation.decision.title")}</h2>

      <div
        data-decision-state={available ? "available" : "waiting"}
        className="rounded-md border border-dashed border-line bg-surface-muted/50 p-4"
      >
        <p className="flex items-center gap-2 text-sm font-semibold">
          <CircleDashed aria-hidden="true" className="size-4 text-status-neutral-ink" />
          {t("presentation.decision.waiting_title")}
        </p>
        <p className="mt-1 text-sm leading-relaxed text-muted-foreground">
          {available
            ? t("presentation.decision.no_renderer")
            : t("presentation.decision.waiting_body")}
        </p>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        {(
          [
            "presentation.decision.q1",
            "presentation.decision.q2",
            "presentation.decision.q3",
            "presentation.decision.q4",
          ] as const
        ).map((key) => (
          <div key={key} className="rounded-md border border-line bg-surface-card p-3">
            <p className="text-sm font-semibold">{t(key)}</p>
            <p className="mt-1 text-xs text-muted-foreground">
              {t("presentation.decision.not_available")}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}
