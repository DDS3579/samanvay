"use client";

import { useT } from "@/i18n";
import { usePresentationStore } from "@/store/usePresentationStore";

/**
 * Quiet step navigation. The Attract screen keeps the only primary call to
 * action, so these controls stay low-key.
 */
export function StepNav() {
  const { t } = useT();
  const step = usePresentationStore((state) => state.step);
  const next = usePresentationStore((state) => state.next);
  const back = usePresentationStore((state) => state.back);
  const reset = usePresentationStore((state) => state.reset);

  const atStart = step === "attract";

  return (
    <nav
      aria-label={t("presentation.nav.landmark")}
      className="flex items-center justify-between gap-2 border-t border-line pt-3"
    >
      <button
        type="button"
        onClick={back}
        disabled={atStart}
        className="rounded-md px-3 py-1.5 text-sm font-medium text-muted-foreground hover:bg-surface-hover hover:text-foreground focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:opacity-40"
      >
        {t("presentation.nav.back")}
      </button>

      <div className="flex items-center gap-1">
        <button
          type="button"
          onClick={next}
          className="rounded-md px-3 py-1.5 text-sm font-medium text-ink-secondary hover:bg-surface-hover hover:text-foreground focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
        >
          {t("presentation.nav.next")}
        </button>
        <button
          type="button"
          onClick={reset}
          className="rounded-md px-3 py-1.5 text-sm font-medium text-muted-foreground hover:bg-surface-hover hover:text-foreground focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
        >
          {t("presentation.nav.restart")}
        </button>
      </div>
    </nav>
  );
}
