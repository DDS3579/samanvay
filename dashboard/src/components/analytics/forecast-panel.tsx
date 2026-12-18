"use client";

import { useEffect, useState } from "react";
import { CloudSun, Droplets, Timer } from "lucide-react";

import { ForecastProvenanceBadge } from "@/components/analytics/forecast-provenance-badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT, type TranslationKey } from "@/i18n";
import { fetchForecast } from "@/lib/api";
import { formatDateTime, formatNumber } from "@/lib/format";
import type { ForecastFarm, ForecastResponse } from "@/lib/types";

const STATUS_KEYS: Record<string, TranslationKey> = {
  valid: "forecast.status.valid",
  out_of_range: "forecast.status.out_of_range",
  insufficient_data: "forecast.status.insufficient_data",
  stale_input: "forecast.status.stale_input",
  invalid_input: "forecast.status.invalid_input",
  model_unavailable: "forecast.status.model_unavailable",
  reserved: "forecast.status.reserved",
  unavailable: "forecast.status.unavailable",
};

function statusLabel(t: ReturnType<typeof useT>["t"], status: string): string {
  const key = STATUS_KEYS[status];
  return key ? t(key) : status;
}

function moistureValue(value: number | null, unit: string): string {
  if (value === null) {
    return "—";
  }
  return `${formatNumber(value, 1)}${unit}`;
}

function modelLabel(value: string): string {
  return value && value !== "none" ? value : "none";
}

function FarmForecastCard({
  farm,
  lang,
  t,
}: {
  farm: ForecastFarm;
  lang: string;
  t: ReturnType<typeof useT>["t"];
}) {
  const available = farm.predicted_moisture_30m !== null || farm.predicted_moisture_60m !== null;
  const ttc =
    farm.ttc_hours === null ? t("forecast.ttc_unavailable") : `${formatNumber(farm.ttc_hours, 1)} h`;

  return (
    <li
      data-testid={`forecast-farm-${farm.farm_id}`}
      className="flex flex-col gap-2 rounded-md border border-line bg-surface-muted/40 p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold">{farm.farm_id}</span>
          <span
            data-forecast-status={farm.status}
            className="rounded-md border border-line bg-surface-card px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-muted-foreground"
          >
            {statusLabel(t, farm.status)}
          </span>
        </div>
        <ForecastProvenanceBadge
          provenance={{
            badge: farm.training_provenance.badge,
            requires_simulated_badge:
              farm.training_provenance.trained_on_simulated ||
              farm.training_provenance.includes_simulated,
          }}
        />
      </div>

      {available ? (
        <dl className="grid grid-cols-2 gap-2 text-[11px] sm:grid-cols-4">
          <div>
            <dt className="text-muted-foreground">{t("forecast.current")}</dt>
            <dd className="font-semibold tabular-nums">
              {moistureValue(farm.current_moisture, farm.moisture_unit)}
            </dd>
          </div>
          <div>
            <dt className="text-muted-foreground">{t("forecast.predicted_30m")}</dt>
            <dd className="font-semibold tabular-nums">
              {moistureValue(farm.predicted_moisture_30m, farm.moisture_unit)}
            </dd>
          </div>
          <div>
            <dt className="text-muted-foreground">{t("forecast.predicted_60m")}</dt>
            <dd className="font-semibold tabular-nums">
              {moistureValue(farm.predicted_moisture_60m, farm.moisture_unit)}
            </dd>
          </div>
          <div>
            <dt className="flex items-center gap-1 text-muted-foreground">
              <Timer aria-hidden="true" className="size-3" />
              {t("forecast.ttc")}
            </dt>
            <dd className="font-semibold tabular-nums" data-forecast-ttc={farm.ttc_status}>
              {ttc}
            </dd>
          </div>
        </dl>
      ) : (
        <p className="text-xs text-muted-foreground" role="status">
          {t("forecast.unavailable_body")}
        </p>
      )}

      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[10px] text-muted-foreground">
        <span>
          {t("forecast.model")}:{" "}
          <span className="font-mono">
            {modelLabel(farm.selected_model.moisture_30m)} /{" "}
            {modelLabel(farm.selected_model.moisture_60m)}
          </span>
        </span>
        <span>
          {t("forecast.generated_at")}: {formatDateTime(farm.forecast_timestamp, lang)}
        </span>
        <span>
          {t("forecast.trained_at")}:{" "}
          {farm.model_training_timestamp === null
            ? t("forecast.never_trained")
            : formatDateTime(farm.model_training_timestamp, lang)}
        </span>
        {farm.clipping_warning ? (
          <span className="text-status-warning-ink">{t("forecast.clipped_warning")}</span>
        ) : null}
      </div>
    </li>
  );
}

export function ForecastPanel() {
  const { t, lang } = useT();
  const [forecast, setForecast] = useState<ForecastResponse | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetchForecast(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setForecast(data);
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
    <Card data-slot="forecast-panel">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2 text-sm">
          <CloudSun aria-hidden="true" className="size-4" />
          {t("forecast.title")}
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {forecast === null && !error ? (
          <p className="text-xs text-muted-foreground">{t("forecast.loading")}</p>
        ) : null}
        {error ? (
          <p role="alert" className="text-xs text-status-warning-ink">
            {t("forecast.error")}
          </p>
        ) : null}
        {forecast !== null ? (
          <>
            <p className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
              <Droplets aria-hidden="true" className="size-3.5" />
              {t("forecast.description")}
            </p>
            {forecast.farms.length === 0 ? (
              <p className="text-xs text-muted-foreground">{t("forecast.no_farms")}</p>
            ) : (
              <ul className="flex flex-col gap-2">
                {forecast.farms.map((farm) => (
                  <FarmForecastCard key={farm.farm_id} farm={farm} lang={lang} t={t} />
                ))}
              </ul>
            )}
            <p className="text-[10px] text-muted-foreground">
              {t("forecast.bounds_note", {
                min: forecast.prediction_bounds.min ?? 0,
                max: forecast.prediction_bounds.max ?? 100,
                horizon: forecast.ttc_horizon_h,
              })}
            </p>
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}
