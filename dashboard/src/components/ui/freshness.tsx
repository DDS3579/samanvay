"use client";

import { useSyncExternalStore } from "react";

import { useT } from "@/i18n";
import { formatRelativeSeconds } from "@/lib/format";
import { STALE_AFTER_SECONDS } from "@/lib/status";
import { cn } from "@/lib/utils";

/**
 * One shared one-second ticker for every freshness label on the page.
 * Each label derives its text from a real timestamp, so the label keeps
 * counting across re-renders and page refreshes.
 */
let nowSeconds = typeof window === "undefined" ? 0 : Math.floor(Date.now() / 1000);
let timer: ReturnType<typeof setInterval> | null = null;
const listeners = new Set<() => void>();

function tick() {
  nowSeconds = Math.floor(Date.now() / 1000);
  for (const listener of listeners) {
    listener();
  }
}

function subscribe(listener: () => void) {
  listeners.add(listener);

  if (timer === null) {
    nowSeconds = Math.floor(Date.now() / 1000);
    timer = setInterval(tick, 1000);
  }

  listener();

  return () => {
    listeners.delete(listener);
    if (listeners.size === 0 && timer !== null) {
      clearInterval(timer);
      timer = null;
    }
  };
}

function getSnapshot() {
  return nowSeconds;
}

/** The server has no clock tick; labels render their missing/zero-age form. */
function getServerSnapshot() {
  return 0;
}

export function useNowSeconds(): number {
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
}

/**
 * The clock rounded to a step, for derived status. The value only changes once
 * per step, so subscribers do not re-render on every tick.
 */
export function useNowSecondsRounded(step = 5): number {
  const get = () => Math.floor(nowSeconds / step) * step;
  return useSyncExternalStore(subscribe, get, getServerSnapshot);
}

interface FreshnessProps {
  /** Timestamp of the reading, in epoch seconds. */
  timestampSec?: number | null;
  staleAfterSec?: number;
  className?: string;
}

export function Freshness({
  timestampSec,
  staleAfterSec = STALE_AFTER_SECONDS,
  className,
}: FreshnessProps) {
  const { t, lang } = useT();
  const now = useNowSeconds();

  if (timestampSec === null || timestampSec === undefined || !Number.isFinite(timestampSec)) {
    return (
      <span className={cn("text-xs text-muted-foreground", className)}>
        {t("freshness.missing")}
      </span>
    );
  }

  const age = Math.max(0, now - timestampSec);
  const relative = formatRelativeSeconds(age, lang);
  const stale = age >= staleAfterSec;

  return (
    <span
      data-stale={stale ? "true" : "false"}
      className={cn(
        "text-xs",
        stale ? "text-status-warning-ink" : "text-muted-foreground",
        className,
      )}
    >
      {stale ? t("freshness.stale", { time: relative }) : t("freshness.updated", { time: relative })}
    </span>
  );
}
