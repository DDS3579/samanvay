"use client";

import { useT } from "@/i18n";
import { useUiStore, VIEWS, type View } from "@/store/useUiStore";
import { cn } from "@/lib/utils";

const VIEW_KEYS = {
  presentation: "view.presentation",
  operator: "view.operator",
  engineer: "view.engineer",
} as const;

export function ViewSwitcher({ className }: { className?: string }) {
  const { t } = useT();
  const view = useUiStore((state) => state.view);
  const setView = useUiStore((state) => state.setView);

  return (
    <div
      role="group"
      aria-label={t("view.label")}
      className={cn(
        "inline-flex items-center gap-0.5 rounded-md border border-line bg-surface-muted p-0.5",
        className,
      )}
    >
      {VIEWS.map((candidate: View) => {
        const active = candidate === view;
        return (
          <button
            key={candidate}
            type="button"
            aria-pressed={active}
            onClick={() => setView(candidate)}
            className={cn(
              "rounded-sm px-2 py-1 text-xs font-medium transition-colors duration-150",
              active
                ? "bg-surface-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {t(VIEW_KEYS[candidate])}
          </button>
        );
      })}
    </div>
  );
}
