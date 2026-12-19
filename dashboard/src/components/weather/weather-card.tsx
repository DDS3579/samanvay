"use client";

import { useEffect, useState } from "react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT, type Translate } from "@/i18n";
import type {
  WeatherData,
  WeatherHourly,
  WeatherInsight,
  WeatherIntelligenceData,
} from "@/lib/types";
import {
  selectWeather,
  selectWeatherError,
  selectWeatherInsights,
  selectWeatherPhase,
  useWeatherStore,
} from "@/store/useWeatherStore";

function formatClock(local: string | null | undefined): string {
  if (!local) {
    return "—";
  }
  const match = /T(\d{2}:\d{2})/.exec(local);
  if (match) {
    return match[1];
  }
  return local;
}

function formatDateTime(epochSec: number | null | undefined): string {
  if (epochSec == null) {
    return "—";
  }
  return new Date(epochSec * 1000).toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatAge(seconds: number | null | undefined): string {
  if (seconds == null) {
    return "—";
  }
  if (seconds < 60) {
    return `${Math.round(seconds)} s`;
  }
  return `${Math.round(seconds / 60)} min`;
}

function statusNotice(status: string, t: Translate): { text: string; tone: string } {
  switch (status) {
    case "LIVE":
      return {
        text: t("weather.notice.live"),
        tone: "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
      };
    case "CACHED":
      return {
        text: t("weather.notice.cached"),
        tone: "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300",
      };
    case "STALE":
      return {
        text: t("weather.notice.stale"),
        tone: "border-amber-600/50 bg-amber-600/10 text-amber-900 dark:text-amber-200",
      };
    case "ERROR":
      return {
        text: t("weather.notice.error"),
        tone: "border-destructive/40 bg-destructive/10 text-destructive",
      };
    default:
      return {
        text: t("weather.notice.unavailable"),
        tone: "border-muted-foreground/30 bg-muted/40 text-muted-foreground",
      };
  }
}

function rainFeatureText(weather: WeatherData, t: Translate): string {
  const feature = weather.derived_rain_feature;
  if (!feature.available || feature.value == null) {
    return t("weather.rain_unavailable", {
      reason: feature.reason ?? weather.error_reason ?? "UNAVAILABLE",
    });
  }
  return t("weather.rain_6h_value", {
    value: feature.value.toFixed(0),
    unit: feature.unit,
  });
}

function formatValue(value: number | null | undefined, digits = 1): string {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return "—";
  }
  return value.toFixed(digits);
}

function outlookLabel(outlook: string | undefined, t: Translate): string {
  switch (outlook) {
    case "forecast":
      return t("weather.intelligence.outlook.forecast");
    case "unlikely":
      return t("weather.intelligence.outlook.unlikely");
    default:
      return t("weather.intelligence.outlook.unavailable");
  }
}

function trendLabel(direction: string | undefined, t: Translate): string {
  switch (direction) {
    case "rising":
      return t("weather.intelligence.trend.rising");
    case "dropping":
      return t("weather.intelligence.trend.dropping");
    case "stable":
      return t("weather.intelligence.trend.stable");
    default:
      return t("weather.intelligence.trend.unavailable");
  }
}

function insightTypeLabel(type: string, t: Translate): string {
  switch (type) {
    case "rainfall_opportunity":
      return t("weather.insight_type.rainfall_opportunity");
    case "rainfall_window_approaching":
      return t("weather.insight_type.rainfall_window_approaching");
    case "low_rainfall_outlook":
      return t("weather.insight_type.low_rainfall_outlook");
    case "heat_conditions":
      return t("weather.insight_type.heat_conditions");
    case "temperature_rise":
      return t("weather.insight_type.temperature_rise");
    case "temperature_drop":
      return t("weather.insight_type.temperature_drop");
    case "rain_probability_increasing":
      return t("weather.insight_type.rain_probability_increasing");
    case "rain_probability_decreasing":
      return t("weather.insight_type.rain_probability_decreasing");
    default:
      return type;
  }
}

function severityTone(severity: string | undefined): string {
  if (severity === "high") {
    return "border-red-500/40 bg-red-500/10 text-red-700 dark:text-red-300";
  }
  if (severity === "medium") {
    return "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300";
  }
  return "border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300";
}

function evidenceText(insight: WeatherInsight): string {
  const entries = Object.entries(insight.evidence ?? {})
    .filter(([, value]) => value !== null && value !== undefined && typeof value !== "object")
    .slice(0, 4);
  if (entries.length === 0) {
    return "—";
  }
  return entries
    .map(([key, value]) => {
      const unit = insight.units?.[key];
      const rendered = typeof value === "number" ? value.toFixed(2).replace(/\.00$/, "") : String(value);
      return `${key}: ${rendered}${unit && unit !== "%" && unit !== "°C" ? ` ${unit}` : unit ? ` ${unit}` : ""}`;
    })
    .join(" · ");
}

function WeatherIntelligencePanel({ intelligence, insights, t }: { intelligence: WeatherIntelligenceData; insights: WeatherInsight[]; t: Translate }) {
  const rainfall = intelligence.rainfall;
  const temperature = intelligence.temperature;
  const windowState = rainfall?.rainfall_window;
  const source = intelligence.source ?? "—";
  const freshness = intelligence.freshness ?? {};
  const freshnessLabel = String(freshness.data_state ?? freshness.status ?? "—");
  return (
    <section
      aria-label={t("weather.intelligence.title")}
      data-testid="weather-intelligence"
      className="space-y-2 rounded-md border border-line p-2"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-semibold">{t("weather.intelligence.title")}</h3>
        <div className="flex flex-wrap items-center gap-1">
          {intelligence.simulated ? (
            <span className="rounded border border-amber-500/40 bg-amber-500/10 px-1.5 py-0.5 text-[10px] font-medium uppercase">
              {t("weather.intelligence.simulated")}
            </span>
          ) : null}
          <span className="rounded border border-line px-1.5 py-0.5 text-[10px] uppercase">
            {freshnessLabel}
          </span>
        </div>
      </div>
      {intelligence.provider_issue ? (
        <p
          role="status"
          data-testid="weather-provider-issue"
          className="rounded border border-amber-600/50 bg-amber-600/10 p-2 text-amber-900 dark:text-amber-200"
        >
          <span className="font-medium">{t("weather.provider_issue.title")}: </span>
          {intelligence.provider_issue.summary} ({intelligence.provider_issue.reason})
        </p>
      ) : null}
      {!intelligence.available ? (
        <p className="text-muted-foreground" data-testid="weather-intelligence-unavailable">
          {t("weather.intelligence.unavailable")} {intelligence.reason ?? intelligence.provider_issue?.reason ?? ""}
        </p>
      ) : (
        <>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <div className="text-muted-foreground">{t("weather.intelligence.rain_outlook")}</div>
              <div className="font-medium" data-testid="weather-rain-outlook">
                {outlookLabel(rainfall?.outlook, t)}
              </div>
            </div>
            <div>
              <div className="text-muted-foreground">{t("weather.intelligence.max_probability_6h")}</div>
              <div className="font-medium" data-testid="weather-max-probability-6h">
                {rainfall?.max_probability_6h_pct != null
                  ? `${formatValue(rainfall.max_probability_6h_pct, 0)} %`
                  : t("weather.not_available")}
              </div>
            </div>
            <div>
              <div className="text-muted-foreground">{t("weather.intelligence.expected_mm_6h")}</div>
              <div className="font-medium">
                {rainfall?.expected_precipitation_6h_mm != null
                  ? `${formatValue(rainfall.expected_precipitation_6h_mm, 1)} mm`
                  : t("weather.not_available")}
              </div>
            </div>
            <div>
              <div className="text-muted-foreground">{t("weather.intelligence.expected_mm_12h")}</div>
              <div className="font-medium">
                {rainfall?.expected_precipitation_12h_mm != null
                  ? `${formatValue(rainfall.expected_precipitation_12h_mm, 1)} mm`
                  : t("weather.not_available")}
              </div>
            </div>
            <div>
              <div className="text-muted-foreground">{t("weather.intelligence.expected_mm_24h")}</div>
              <div className="font-medium">
                {rainfall?.expected_precipitation_24h_mm != null
                  ? `${formatValue(rainfall.expected_precipitation_24h_mm, 1)} mm`
                  : t("weather.not_available")}
              </div>
            </div>
            <div>
              <div className="text-muted-foreground">{t("weather.intelligence.temperature_trend")}</div>
              <div className="font-medium" data-testid="weather-temperature-trend">
                {trendLabel(temperature?.trend_direction, t)}
                {temperature?.trend_6h_c != null ? ` (${temperature.trend_6h_c > 0 ? "+" : ""}${formatValue(temperature.trend_6h_c, 1)} °C)` : ""}
              </div>
              <div className="text-muted-foreground">
                {t("weather.intelligence.current_expected", {
                  current: formatValue(temperature?.current_c, 1),
                  expected: formatValue(temperature?.expected_6h_c, 1),
                })}
              </div>
            </div>
            <div>
              <div className="text-muted-foreground">{t("weather.intelligence.next_window")}</div>
              <div className="font-medium" data-testid="weather-next-window">
                {windowState?.available && windowState.start_iso
                  ? `${windowState.start_iso} → ${windowState.end_iso ?? "—"} UTC`
                  : t("weather.intelligence.no_window")}
              </div>
            </div>
            <div>
              <div className="text-muted-foreground">{t("weather.intelligence.source")}</div>
              <div className="font-medium break-words" data-testid="weather-intelligence-source">
                {source}
              </div>
              <div className="text-muted-foreground">
                {t("weather.intelligence.last_update", {
                  time: formatDateTime(typeof freshness.forecast_created_at === "number" ? freshness.forecast_created_at : null),
                })}
              </div>
            </div>
          </div>
          <p className="text-[11px] text-muted-foreground">{t("weather.intelligence.note")}</p>
          <div>
            <div className="mb-1 text-muted-foreground">
              {t("weather.intelligence.active_insights")} ({insights.length})
            </div>
            {insights.length === 0 ? (
              <p className="text-muted-foreground" data-testid="weather-no-insights">
                {t("weather.intelligence.no_insights")}
              </p>
            ) : (
              <ul className="space-y-1.5">
                {insights.map((insight) => (
                  <li
                    key={insight.id}
                    data-testid={`weather-insight-${insight.id}`}
                    className="rounded border border-line p-2"
                  >
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className={`rounded border px-1.5 py-0.5 text-[10px] font-medium uppercase ${severityTone(insight.severity)}`}>
                        {insight.severity}
                      </span>
                      <span className="font-medium">{insightTypeLabel(insight.type, t)}</span>
                      <span className="text-muted-foreground">
                        {String(insight.freshness?.data_state ?? insight.provenance ?? "—")}
                        {insight.simulated ? ` · ${t("weather.intelligence.simulated")}` : ""}
                      </span>
                    </div>
                    <p className="mt-1">{insight.summary}</p>
                    <p className="mt-1 text-[11px] text-muted-foreground break-words">
                      {evidenceText(insight)}
                    </p>
                    <p className="text-[11px] text-muted-foreground">
                      {t("weather.intelligence.insight_meta", {
                        location: String(insight.location?.name ?? "—"),
                        source: insight.source,
                        until: formatDateTime(insight.valid_until),
                      })}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </>
      )}
    </section>
  );
}

function sumPrecipitation(periods: WeatherHourly[]): number | null {
  if (periods.length === 0) {
    return null;
  }
  if (periods.some((period) => typeof period.precipitation_mm !== "number")) {
    return null;
  }
  return periods.reduce((total, period) => total + (period.precipitation_mm ?? 0), 0);
}

/**
 * S-19 weather card. Shows Open-Meteo hourly data, the six-hour maximum rain
 * probability feature, cache state and explicit stale/unavailable notices.
 */
export function WeatherCard() {
  const { t } = useT();
  const weather = useWeatherStore(selectWeather);
  const phase = useWeatherStore(selectWeatherPhase);
  const error = useWeatherStore(selectWeatherError);
  const insights = useWeatherStore(selectWeatherInsights);
  const pruneExpiredInsights = useWeatherStore((state) => state.pruneExpiredInsights);
  const [, setClockTick] = useState(0);

  useEffect(() => {
    const timer = window.setInterval(() => {
      pruneExpiredInsights();
      setClockTick((value) => value + 1);
    }, 30_000);
    return () => window.clearInterval(timer);
  }, [pruneExpiredInsights]);

  if (weather === null && phase === "loading") {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="text-sm">{t("weather.title")}</CardTitle>
        </CardHeader>
        <CardContent className="text-xs text-muted-foreground">
          {t("weather.loading")}
        </CardContent>
      </Card>
    );
  }

  if (weather === null) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="text-sm">{t("weather.title")}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-xs">
          <p className="rounded border border-muted-foreground/30 bg-muted/40 p-2 text-muted-foreground">
            {t("weather.notice.unavailable")}
          </p>
          {error ? (
            <p className="text-destructive">{t("weather.error")}</p>
          ) : null}
          <p className="text-muted-foreground">{t("weather.attribution")}</p>
        </CardContent>
      </Card>
    );
  }

  const notice = statusNotice(weather.status, t);
  const feature = weather.derived_rain_feature;
  const current = weather.current ?? weather.hourly[0] ?? null;
  const periods = feature.available ? feature.periods : [];
  const expectedMm = sumPrecipitation(periods);

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2">
        <CardTitle className="text-sm">{t("weather.title")}</CardTitle>
        <span className="rounded border px-2 py-0.5 text-[11px] font-medium">
          {weather.status}
        </span>
      </CardHeader>
      <CardContent className="space-y-3 text-xs">
        <p className={`rounded border p-2 ${notice.tone}`}>{notice.text}</p>
        {weather.status === "CACHED" && weather.error_reason ? (
          <p className="text-muted-foreground">
            {t("weather.cached_reason", { reason: weather.error_reason })}
          </p>
        ) : null}
        {weather.status === "STALE" && weather.error_reason ? (
          <p className="text-muted-foreground">
            {t("weather.stale_reason", { reason: weather.error_reason })}
          </p>
        ) : null}

        {weather.weather_intelligence ? (
          <WeatherIntelligencePanel
            intelligence={weather.weather_intelligence}
            insights={insights}
            t={t}
          />
        ) : null}

        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <div className="text-muted-foreground">{t("weather.location")}</div>
            <div className="font-medium">{weather.location.name}</div>
            <div className="text-muted-foreground">{weather.timezone}</div>
          </div>
          <div>
            <div className="text-muted-foreground">{t("weather.coords")}</div>
            <div className="font-medium">
              {weather.coordinates.latitude.toFixed(4)},{" "}
              {weather.coordinates.longitude.toFixed(4)}
            </div>
          </div>
          <div>
            <div className="text-muted-foreground">{t("weather.nearest")}</div>
            <div className="font-medium">
              {current && current.temperature_c != null
                ? t("weather.temperature", { value: current.temperature_c.toFixed(1) })
                : t("weather.no_forecast")}
            </div>
            {current ? (
              <div className="text-muted-foreground">
                {t("weather.at_time", { time: formatClock(current.time_local) })}
              </div>
            ) : null}
          </div>
          <div>
            <div className="text-muted-foreground">{t("weather.rain_6h")}</div>
            <div className="font-medium">{rainFeatureText(weather, t)}</div>
            <div className="text-muted-foreground">{t("weather.rain_6h_note")}</div>
          </div>
        </div>

        <div className="grid gap-2 sm:grid-cols-2">
          <div>
            <span className="text-muted-foreground">{t("weather.expected_mm")}: </span>
            <span className="font-medium">
              {expectedMm != null
                ? `${expectedMm.toFixed(1)} mm`
                : t("weather.expected_mm_unknown")}
            </span>
          </div>
          <div>
            <span className="text-muted-foreground">{t("weather.feature_method")}: </span>
            <span>{feature.method}</span>
          </div>
        </div>

        {periods.length > 0 ? (
          <div>
            <div className="mb-1 text-muted-foreground">{t("weather.upcoming")}</div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[360px] text-left">
                <thead className="text-muted-foreground">
                  <tr>
                    <th className="py-1 pr-3 font-medium">{t("weather.time")}</th>
                    <th className="py-1 pr-3 font-medium">{t("weather.prob")}</th>
                    <th className="py-1 pr-3 font-medium">{t("weather.mm")}</th>
                    <th className="py-1 font-medium">{t("weather.temperature_short")}</th>
                  </tr>
                </thead>
                <tbody>
                  {periods.map((period) => (
                    <tr key={period.timestamp} className="border-t border-border/50">
                      <td className="py-1 pr-3">{formatClock(period.time_local)}</td>
                      <td className="py-1 pr-3">
                        {period.precipitation_probability_pct != null
                          ? `${period.precipitation_probability_pct.toFixed(0)}%`
                          : "—"}
                      </td>
                      <td className="py-1 pr-3">
                        {period.precipitation_mm != null
                          ? `${period.precipitation_mm.toFixed(1)} mm`
                          : "—"}
                      </td>
                      <td className="py-1">
                        {period.temperature_c != null
                          ? `${period.temperature_c.toFixed(1)} °C`
                          : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : weather.hourly.length > 0 ? (
          <div>
            <div className="mb-1 text-muted-foreground">{t("weather.upcoming")}</div>
            <ul className="grid gap-1 sm:grid-cols-2">
              {weather.hourly.slice(0, 6).map((period) => (
                <li key={period.timestamp} className="flex justify-between gap-2">
                  <span>{formatClock(period.time_local)}</span>
                  <span>
                    {period.precipitation_probability_pct != null
                      ? `${period.precipitation_probability_pct.toFixed(0)}%`
                      : t("weather.not_available")}
                    {period.precipitation_mm != null
                      ? ` · ${period.precipitation_mm.toFixed(1)} mm`
                      : ""}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <p className="text-muted-foreground">{t("weather.no_forecast")}</p>
        )}

        <div className="flex flex-wrap gap-x-4 gap-y-1 text-muted-foreground">
          <span>
            {t("weather.last_update", {
              time: formatDateTime(weather.last_successful_fetch),
            })}
          </span>
          <span>{t("weather.cache_age", { age: formatAge(weather.cache_age_s) })}</span>
          <span>
            {t("weather.provider_status", {
              provider: weather.provider,
              status: weather.status,
            })}
          </span>
        </div>
        <p className="text-muted-foreground">{weather.attribution || t("weather.attribution")}</p>
      </CardContent>
    </Card>
  );
}
