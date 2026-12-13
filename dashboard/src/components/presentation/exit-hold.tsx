"use client";

import { useEffect, useRef, useState } from "react";

import { useReducedMotion } from "@/hooks/use-reduced-motion";
import { useT } from "@/i18n";
import { useUiStore } from "@/store/useUiStore";
import { cn } from "@/lib/utils";

export const EXIT_HOLD_MS = 3000;
const TICK_MS = 50;

/**
 * Kiosk exit deterrent.
 *
 * This is NOT authentication and NOT security. It only stops a casual tap on a
 * kiosk screen from leaving the Presentation View. There is no PIN, no client
 * secret and no server-side credential.
 *
 * The visitor holds this small neutral area for 3 seconds. A keyboard user
 * tabs to it and holds Space or Enter. Releasing early cancels with no effect.
 * The physical emergency stop remains the real safeguard.
 */
export function ExitHold({ className }: { className?: string }) {
  const { t } = useT();
  const setView = useUiStore((state) => state.setView);
  const reducedMotion = useReducedMotion();

  const [progress, setProgress] = useState(0);
  const startRef = useRef<number | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const stop = () => {
    if (timerRef.current !== null) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    startRef.current = null;
    setProgress(0);
  };

  const start = () => {
    if (startRef.current !== null) {
      return;
    }
    startRef.current = Date.now();
    setProgress(0);

    timerRef.current = setInterval(() => {
      const startedAt = startRef.current;
      if (startedAt === null) {
        return;
      }
      const ratio = Math.min(1, (Date.now() - startedAt) / EXIT_HOLD_MS);
      setProgress(ratio);
      if (ratio >= 1) {
        stop();
        // The only side effect of the gesture: switch to the Operator View.
        setView("operator");
      }
    }, TICK_MS);
  };

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        clearInterval(timerRef.current);
      }
    };
  }, []);

  const holding = progress > 0;
  const ringRadius = 9;
  const ringLength = 2 * Math.PI * ringRadius;

  return (
    <div className={cn("flex flex-col items-end gap-1", className)}>
      <button
        type="button"
        aria-label={t("presentation.exit.aria")}
        aria-describedby="presentation-exit-note"
        data-holding={holding ? "true" : "false"}
        data-reduced-motion={reducedMotion ? "true" : "false"}
        onPointerDown={(event) => {
          event.preventDefault();
          start();
        }}
        onPointerUp={stop}
        onPointerLeave={stop}
        onPointerCancel={stop}
        onKeyDown={(event) => {
          if (event.key !== " " && event.key !== "Enter") {
            return;
          }
          event.preventDefault();
          if (!event.repeat) {
            start();
          }
        }}
        onKeyUp={(event) => {
          if (event.key === " " || event.key === "Enter") {
            stop();
          }
        }}
        onBlur={stop}
        onContextMenu={(event) => event.preventDefault()}
        className="flex size-9 touch-none items-center justify-center rounded-md border border-line bg-surface-muted/40 text-muted-foreground transition-colors hover:bg-surface-muted focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
      >
        <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4 -rotate-90">
          <circle cx="12" cy="12" r={ringRadius} fill="none" stroke="currentColor" strokeWidth="1.5" opacity="0.25" />
          <circle
            cx="12"
            cy="12"
            r={ringRadius}
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
            strokeDasharray={ringLength}
            strokeDashoffset={ringLength * (1 - progress)}
          />
        </svg>
      </button>
      <span aria-live="polite" className="sr-only">
        {holding ? t("presentation.exit.holding") : ""}
      </span>
      <p id="presentation-exit-note" className="sr-only">
        {t("presentation.exit.note")}
      </p>
    </div>
  );
}
