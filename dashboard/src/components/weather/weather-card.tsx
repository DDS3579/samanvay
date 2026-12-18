"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT, type Translate } from "@/i18n";
import type { WeatherData, WeatherHourly } from "@/lib/types";
import {
  selectWeather,
  selectWeatherError,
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
