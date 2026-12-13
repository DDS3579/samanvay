/** Small formatting helpers. No telemetry value is invented here. */

const LOCALES: Record<string, string> = { en: "en", ne: "ne" };

export function localeFor(lang: string): string {
  return LOCALES[lang] ?? "en";
}

/** Accepts epoch seconds or milliseconds and returns whole seconds. */
export function toEpochSeconds(value: number): number {
  if (!Number.isFinite(value)) {
    return 0;
  }
  return value > 1e12 ? Math.round(value / 1000) : Math.round(value);
}

export function secondsAgo(nowSeconds: number, thenSeconds: number): number {
  return Math.max(0, Math.round(nowSeconds - thenSeconds));
}

/** "12 seconds ago", "3 minutes ago". Localised by the platform. */
export function formatRelativeSeconds(seconds: number, lang: string): string {
  const formatter = new Intl.RelativeTimeFormat(localeFor(lang), {
    numeric: "auto",
    style: "long",
  });
  const safe = Math.max(0, Math.round(seconds));

  if (safe < 60) {
    return formatter.format(-safe, "second");
  }
  if (safe < 3600) {
    return formatter.format(-Math.round(safe / 60), "minute");
  }
  if (safe < 86400) {
    return formatter.format(-Math.round(safe / 3600), "hour");
  }
  return formatter.format(-Math.round(safe / 86400), "day");
}

/** Date and clock time in the user's local timezone. */
export function formatDateTime(seconds: number, lang: string): string {
  return new Intl.DateTimeFormat(localeFor(lang), {
    dateStyle: "short",
    timeStyle: "medium",
  }).format(new Date(seconds * 1000));
}

/** Short clock time for "Raised" / "Updated" labels. */
export function formatClock(seconds: number, lang: string): string {
  return new Intl.DateTimeFormat(localeFor(lang), {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(new Date(seconds * 1000));
}

/** Fixed-point number with a guard for missing values. */
export function formatNumber(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "";
  }
  return value.toFixed(digits);
}
