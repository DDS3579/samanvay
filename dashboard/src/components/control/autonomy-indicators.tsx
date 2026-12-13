"use client";

import { Bot, CircleDashed, Eye } from "lucide-react";

import { useT, type TranslationKey } from "@/i18n";
import { CAPABILITIES } from "@/lib/control";
import { cn } from "@/lib/utils";
import { useWorldStore } from "@/store/useWorldStore";

type Tone = "brand" | "warning" | "neutral";

const TONE_CLASS: Record<Tone, string> = {
  brand: "border-brand/30 bg-brand-soft text-foreground",
  warning: "border-status-warning-border bg-status-warning-bg text-status-warning-ink",
  neutral: "border-status-neutral-border bg-status-neutral-bg text-status-neutral-ink",
};

const KNOWN_MODES: Record<string, { key: TranslationKey; tone: Tone }> = {
  auto: { key: "mode.auto", tone: "warning" },
  manual: { key: "mode.manual", tone: "brand" },
  observe: { key: "mode.observe", tone: "neutral" },
};

/**
 * Operating mode from the backend. AUTO is shown only when /api/state or
 * /api/health reports it. The backend has no mode-change endpoint, so the chip
 * is display only and the panel says so.
 */
export function OperatingModeIndicator({ compact = false }: { compact?: boolean }) {
  const { t } = useT();
  const mode = useWorldStore(
    (state) => state.snapshot?.mode ?? state.health?.mode ?? null,
  );

  const known = mode ? KNOWN_MODES[mode] : undefined;
  const label = known ? t(known.key) : t("mode.unknown");
  const tone = known ? known.tone : "neutral";
  const Icon = mode === null ? CircleDashed : mode === "auto" ? Bot : Eye;

  return (
    <span
      data-mode={mode ?? "unknown"}
      data-tone={tone}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md border font-medium",
        compact ? "px-1.5 py-1 text-[11px]" : "px-2.5 py-1 text-sm",
        TONE_CLASS[tone],
      )}
    >
      <Icon aria-hidden="true" className={compact ? "size-3.5" : "size-4"} />
      {compact ? (
        <span className="sr-only">{t("control.autonomy.mode")}: </span>
      ) : (
        <span className="text-muted-foreground">{t("control.autonomy.mode")}: </span>
      )}
      <span>{label}</span>
    </span>
  );
}

/**
 * Recommendation authority. The backend exposes no field for it, so this is
 * always Unknown. It never guesses AUTOMATIC.
 */
export function AuthorityIndicator({ compact = false }: { compact?: boolean }) {
  const { t } = useT();
  const capability = CAPABILITIES.recommendationAuthority;

  return (
    <span
      data-authority="unknown"
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md border font-medium",
        compact ? "px-1.5 py-1 text-[11px]" : "px-2.5 py-1 text-sm",
        TONE_CLASS.neutral,
      )}
    >
      <CircleDashed aria-hidden="true" className={compact ? "size-3.5" : "size-4"} />
      {!compact ? (
        <span className="text-muted-foreground">{t("control.autonomy.authority")}: </span>
      ) : null}
      <span>{t("authority.unknown")}</span>
      <span className="sr-only">{t(capability.reasonKey)}</span>
    </span>
  );
}

export function AutonomyPanel() {
  const { t } = useT();

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <OperatingModeIndicator />
        <AuthorityIndicator />
      </div>

      <dl className="grid gap-2 text-xs text-muted-foreground sm:grid-cols-2">
        <div>
          <dt className="font-medium text-foreground">{t("control.autonomy.mode")}</dt>
          <dd>{t("control.autonomy.mode_note")}</dd>
        </div>
        <div>
          <dt className="font-medium text-foreground">{t("control.autonomy.authority")}</dt>
          <dd>{t(CAPABILITIES.recommendationAuthority.reasonKey)}</dd>
        </div>
      </dl>
    </div>
  );
}
