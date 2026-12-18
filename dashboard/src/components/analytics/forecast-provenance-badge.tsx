"use client";

import { useEffect, useState } from "react";
import { BrainCircuit, Database } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT, type TranslationKey } from "@/i18n";
import { fetchForecastProvenance } from "@/lib/api";
import type {
  ForecastProvenance,
  ForecastProvenanceBadgeName,
} from "@/lib/types";
import { cn } from "@/lib/utils";

const BADGE_KEYS: Record<ForecastProvenanceBadgeName, TranslationKey> = {
  trained_on_simulated: "forecast.provenance.trained_on_simulated",
  includes_simulated: "forecast.provenance.includes_simulated",
  trained_on_real: "forecast.provenance.trained_on_real",
  not_trained: "forecast.provenance.not_trained",
  unknown: "forecast.provenance.unknown",
};

const NOTICE_KEYS: Record<ForecastProvenanceBadgeName, TranslationKey> = {
  trained_on_simulated: "forecast.provenance.notice_trained_simulated",
  includes_simulated: "forecast.provenance.notice_includes_simulated",
  trained_on_real: "forecast.provenance.notice_trained_real",
  not_trained: "forecast.provenance.notice_not_trained",
  unknown: "forecast.provenance.notice_unknown",
};

const BADGE_CLASS: Record<ForecastProvenanceBadgeName, string> = {
  trained_on_simulated:
    "border-status-warning-border bg-status-warning-bg text-status-warning-ink",
  includes_simulated:
    "border-status-warning-border bg-status-warning-bg text-status-warning-ink",
  trained_on_real:
    "border-status-healthy-border bg-status-healthy-bg text-status-healthy-ink",
  not_trained: "border-line bg-surface-muted text-muted-foreground",
  unknown: "border-status-warning-border bg-status-warning-bg text-status-warning-ink",
};

export function badgeTranslationKey(badge: ForecastProvenanceBadgeName): TranslationKey {
  return BADGE_KEYS[badge] ?? "forecast.provenance.unknown";
}

export function ForecastProvenanceBadge({
  provenance,
  className,
}: {
  provenance: Pick<ForecastProvenance, "badge" | "requires_simulated_badge">;
  className?: string;
}) {
  const { t } = useT();
  return (
    <span
      data-forecast-provenance={provenance.badge}
      data-requires-simulated-badge={
        provenance.requires_simulated_badge ? "true" : "false"
      }
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-[11px] font-semibold",
        BADGE_CLASS[provenance.badge] ?? BADGE_CLASS.unknown,
        className,
      )}
    >
      <Database aria-hidden="true" className="size-3.5" />
      {t(badgeTranslationKey(provenance.badge))}
    </span>
  );
}

export function ForecastProvenancePanel() {
  const { t } = useT();
  const [provenance, setProvenance] = useState<ForecastProvenance | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetchForecastProvenance(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setProvenance(data);
          setError(false);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setError(true);
        }
      });
    return () => controller.abort();
  }, []);

  return (
    <Card data-slot="forecast-provenance">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2 text-sm">
          <BrainCircuit aria-hidden="true" className="size-4" />
          {t("forecast.provenance.title")}
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {provenance === null && !error ? (
          <p className="text-xs text-muted-foreground">
            {t("forecast.provenance.loading")}
          </p>
        ) : null}
        {error ? (
          <p role="alert" className="text-xs text-status-warning-ink">
            {t("forecast.provenance.error")}
          </p>
        ) : null}
        {provenance !== null ? (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <ForecastProvenanceBadge provenance={provenance} />
              {!provenance.forecaster_implemented ? (
                <span
                  data-testid="forecaster-not-implemented"
                  className="text-[11px] text-muted-foreground"
                >
                  {t("forecast.provenance.not_implemented")}
                </span>
              ) : null}
            </div>
            <p className="text-[11px] leading-relaxed text-muted-foreground">
              {t(NOTICE_KEYS[provenance.badge] ?? NOTICE_KEYS.unknown)}
            </p>
            <p className="text-[11px] text-muted-foreground">
              {t("forecast.provenance.synthetic_available", {
                datasets: provenance.synthetic_dataset_count,
                records: provenance.synthetic_record_count,
              })}
            </p>
            {provenance.unregistered_real_files.length > 0 ? (
              <p className="text-[11px] text-status-warning-ink">
                {t("forecast.provenance.real_on_disk", {
                  count: provenance.unregistered_real_files.length,
                })}
              </p>
            ) : null}
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}
