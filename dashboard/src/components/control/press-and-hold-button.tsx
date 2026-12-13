"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Hand } from "lucide-react";

import { useReducedMotion } from "@/hooks/use-reduced-motion";
import { HOLD_MS } from "@/lib/control";
import { cn } from "@/lib/utils";

interface PressAndHoldButtonProps {
  /** Visible label, for example "Hold to start". */
  label: string;
  /** Visible label while the hold is running. */
  holdingLabel: string;
  /** Full announcement: "Hold to activate Farm A pump for 30 s". */
  ariaLabel: string;
  disabledReason?: string | null;
  disabled?: boolean;
  holdMs?: number;
  onComplete: () => void;
  className?: string;
}

const TICK_MS = 40;

/**
 * Custom press-and-hold control.
 *
 * A short press does nothing. The action fires only after the full hold time,
 * for both pointer and keyboard. Releasing early, leaving the button or
 * pressing Escape cancels. Under prefers-reduced-motion the animated fill is
 * replaced by a static progress ring; the hold time and behaviour do not change.
 */
export function PressAndHoldButton({
  label,
  holdingLabel,
  ariaLabel,
  disabledReason,
  disabled = false,
  holdMs = HOLD_MS,
  onComplete,
  className,
}: PressAndHoldButtonProps) {
  const reducedMotion = useReducedMotion();
  const [progress, setProgress] = useState(0);
  const startRef = useRef<number | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopTimer = useCallback(() => {
    if (timerRef.current !== null) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const cancel = useCallback(() => {
    stopTimer();
    startRef.current = null;
    setProgress(0);
  }, [stopTimer]);

  const start = useCallback(() => {
    if (disabled || startRef.current !== null) {
      return;
    }

    startRef.current = Date.now();
    setProgress(0);

    timerRef.current = setInterval(() => {
      const startedAt = startRef.current;
      if (startedAt === null) {
        return;
      }

      const ratio = Math.min(1, (Date.now() - startedAt) / holdMs);
      setProgress(ratio);

      if (ratio >= 1) {
        stopTimer();
        startRef.current = null;
        setProgress(0);
        onComplete();
      }
    }, TICK_MS);
  }, [disabled, holdMs, onComplete, stopTimer]);

  useEffect(() => cancel, [cancel]);

  const holding = progress > 0;
  const reasonId = disabledReason ? "press-and-hold-reason" : undefined;
  const ringRadius = 8;
  const ringLength = 2 * Math.PI * ringRadius;

  return (
    <div className="flex flex-col gap-1">
      <button
        type="button"
        disabled={disabled}
        aria-disabled={disabled ? "true" : undefined}
        aria-label={`${holding ? holdingLabel : label}. ${ariaLabel}`}
        aria-describedby={reasonId}
        data-holding={holding ? "true" : "false"}
        data-reduced-motion={reducedMotion ? "true" : "false"}
        onPointerDown={(event) => {
          event.preventDefault();
          start();
        }}
        onPointerUp={cancel}
        onPointerLeave={cancel}
        onPointerCancel={cancel}
        onKeyDown={(event) => {
          if (event.key !== " " && event.key !== "Enter") {
            return;
          }
          event.preventDefault();
          if (event.repeat) {
            return;
          }
          start();
        }}
        onKeyUp={(event) => {
          if (event.key === " " || event.key === "Enter") {
            cancel();
          }
        }}
        onBlur={cancel}
        onContextMenu={(event) => event.preventDefault()}
        className={cn(
          "relative flex h-12 w-full items-center justify-center overflow-hidden rounded-md border px-4 text-sm font-semibold",
          "border-status-healthy-border bg-status-healthy-bg text-status-healthy-ink",
          "focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
          "disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-disabled disabled:text-ink-disabled",
          "touch-none select-none",
          className,
        )}
      >
        {!reducedMotion ? (
          <span
            aria-hidden="true"
            data-testid="hold-fill"
            className="absolute inset-y-0 left-0 bg-status-healthy/30"
            style={{ width: `${Math.round(progress * 100)}%` }}
          />
        ) : null}

        <span className="relative flex items-center gap-2">
          {reducedMotion ? (
            <svg
              aria-hidden="true"
              data-testid="hold-ring"
              viewBox="0 0 20 20"
              className="size-5 -rotate-90"
            >
              <circle
                cx="10"
                cy="10"
                r={ringRadius}
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                opacity="0.25"
              />
              <circle
                cx="10"
                cy="10"
                r={ringRadius}
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeDasharray={ringLength}
                strokeDashoffset={ringLength * (1 - progress)}
              />
            </svg>
          ) : (
            <Hand aria-hidden="true" className="size-4" />
          )}
          <span>{holding ? holdingLabel : label}</span>
        </span>
      </button>

      <span aria-live="polite" className="sr-only">
        {holding ? holdingLabel : ""}
      </span>

      {disabledReason ? (
        <p id={reasonId} className="text-[11px] leading-relaxed text-muted-foreground">
          {disabledReason}
        </p>
      ) : null}
    </div>
  );
}
