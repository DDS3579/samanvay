"use client";

import { AnalyticsView } from "@/components/analytics/analytics-view";
import { ForecastPanel } from "@/components/analytics/forecast-panel";
import { ForecastProvenancePanel } from "@/components/analytics/forecast-provenance-badge";
import { ConnectionBanner } from "@/components/overview/connection-banner";
import { WeatherCard } from "@/components/weather/weather-card";
import { LoadingState } from "@/components/ui/loading-state";
import { useT } from "@/i18n";
import { selectSnapshot, useWorldStore } from "@/store/useWorldStore";

export default function AnalyticsPage() {
  const { t } = useT();
  const snapshot = useWorldStore(selectSnapshot);

  return (
    <section className="mx-auto flex w-full max-w-6xl flex-col gap-3">
      <h1 className="text-lg font-semibold tracking-tight">{t("analytics.title")}</h1>
      <p className="text-xs text-muted-foreground">{t("analytics.description")}</p>

      <ConnectionBanner />

      <WeatherCard />

      <ForecastPanel />

      <ForecastProvenancePanel />

      {snapshot === null ? <LoadingState rows={4} /> : <AnalyticsView />}
    </section>
  );
}
