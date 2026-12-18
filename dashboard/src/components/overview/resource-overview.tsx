"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Freshness } from "@/components/ui/freshness";
import { MetricDisplay } from "@/components/ui/metric-display";
import { ProvenanceMarker } from "@/components/ui/provenance-marker";
import { StatusBadge } from "@/components/ui/status-badge";
import { useEntity } from "@/hooks/use-entities";
import { useT, type Translate, type TranslationKey } from "@/i18n";
import { telemetryProvenance } from "@/lib/provenance";
import type { ReservoirForecast } from "@/lib/types";
import {
  alertsForNode,
  openAlerts,
  selectAlertPhase,
  selectAlerts,
  useAlertsStore,
} from "@/store/useAlertsStore";
import {
  selectReservoirForecast,
  selectReservoirForecastPhase,
  useReservoirForecastStore,
} from "@/store/useReservoirForecastStore";
import { useWorldStore } from "@/store/useWorldStore";

function formatClock(epochSec: number | null | undefined): string {
  if (epochSec == null) {
    return "—";
  }
  return new Date(epochSec * 1000).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
}

function reasonKey(reason: string | null | undefined): TranslationKey {
  const code = (reason ?? "").toUpperCase();
  if (code === "NO_RESERVOIR_OBSERVATIONS") {
    return "home.reservoir_forecast.reason.no_observations";
  }
  if (code === "RESERVOIR_STALE") {
    return "home.reservoir_forecast.reason.stale";
  }
  if (code === "INSUFFICIENT_HISTORY") {
    return "home.reservoir_forecast.reason.insufficient";
  }
  if (code === "UNSTABLE_TREND") {
    return "home.reservoir_forecast.reason.unstable";
  }
  if (
    code === "RESERVOIR_UNCALIBRATED" ||
    code === "RESERVOIR_OUT_OF_RANGE" ||
    code === "RESERVOIR_INVALID_READING"
  ) {
    return "home.reservoir_forecast.reason.invalid";
  }
  if (
    code === "INVALID_RESERVE_FLOOR" ||
    code === "INVALID_HORIZON" ||
    code === "INVALID_WINDOW" ||
    code === "INVALID_DEPLETION_THRESHOLD" ||
    code === "RESERVOIR_CONFIGURATION_INVALID" ||
    code === "PACK_NOT_FOUND"
  ) {
    return "home.reservoir_forecast.reason.configuration";
  }
  if (code === "TELEMETRY_READ_FAILED") {
    return "home.reservoir_forecast.reason.read_failed";
  }
  return "home.reservoir_forecast.reason.other";
}

/**
 * Resource overview. Raw distance is shown only as secondary technical
 * information and is never converted to a fill percentage without calibration.
 * The S-20 reserve-floor forecast is read-only and never issues commands.
 */
export function ResourceOverview() {
  const { t } = useT();
  const resourceId = useWorldStore(
    (state) =>
      state.snapshot?.reservoir?.node_id ??
      state.snapshot?.deployment.reservoir_node_id ??
      null,
  );
  const { pack, entity: resource } = useEntity(resourceId);
  const alerts = useAlertsStore(selectAlerts);
  const alertPhase = useAlertsStore(selectAlertPhase);
  const forecast = useReservoirForecastStore(selectReservoirForecast);
  const forecastPhase = useReservoirForecastStore(selectReservoirForecastPhase);

  const resourceLabel = t(pack.resourceLabelKey);
  const distance = resource?.metrics.find((metric) => metric.metric === "dist_cm") ?? null;
  const calibrated = distance?.calibrated === true && distance.calibrated_value != null;
  const resourceAlerts = resourceId ? openAlerts(alertsForNode(alerts, resourceId)) : [];

  const condition = (() => {
    if (!resource) {
      return t("home.resource.no_reading", { resource: resourceLabel });
    }
    if (resource.status === "offline") {
      return t("home.resource.offline", { resource: resourceLabel });
    }
    if (resource.hasValidReading) {
      return t("home.resource.reporting", { resource: resourceLabel });
    }
    return t("home.resource.no_reading", { resource: resourceLabel });
  })();

  return (
    <Card data-slot="resource-overview">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          <span>{t("home.resource.section", { resource: resourceLabel })}</span>
          {resource ? <StatusBadge status={resource.status} /> : <StatusBadge status="awaiting_data" />}
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div className="flex flex-col gap-1">
          <p className="text-sm font-medium text-foreground">{condition}</p>
          {resource ? (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <Freshness timestampSec={resource.newest?.received_at ?? null} />
              <ProvenanceMarker provenance={telemetryProvenance()} />
            </div>
          ) : null}
        </div>

        <div className="rounded-md border border-line bg-surface-muted/60 p-3">
          <p className="text-xs font-medium text-muted-foreground">
            {calibrated ? t("home.resource.calibrated_level") : t("home.resource.raw_distance")}
          </p>
          {distance && distance.value !== null ? (
            <MetricDisplay
              label={calibrated ? t("home.resource.calibrated_level") : t("metric.dist_cm")}
              value={calibrated ? (distance.calibrated_value as number) : distance.value}
              unit={calibrated ? (distance.calibrated_unit ?? "%") : distance.unit}
              timestampSec={distance.received_at}
              provenance={calibrated ? "estimated" : "raw"}
              mono
              precision={1}
              className="mt-1"
            />
          ) : (
            <p className="mt-1 text-sm text-muted-foreground">{t("metric.no_value")}</p>
          )}
          {calibrated ? (
            <>
              <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                {t("home.resource.calibrated_note")}
              </p>
              <p className="mt-1 font-mono text-[10px] text-muted-foreground">
                {distance?.calibration_id ?? ""}
                {distance?.calibration_version != null
                  ? ` v${distance.calibration_version}`
                  : ""}
              </p>
            </>
          ) : (
            <>
              <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                {t("home.resource.raw_note")}
              </p>
              <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground">
                {t("home.resource.no_calibrated_level")}
              </p>
            </>
          )}
        </div>

        {forecast || forecastPhase !== "idle" ? (
          <ResourceForecastPanel
            forecast={forecast}
            phase={forecastPhase}
            t={t}
          />
        ) : null}

        <p className="text-xs text-muted-foreground">
          {alertPhase === "idle" || alertPhase === "loading"
            ? t("home.resource.alerts_loading")
            : alertPhase === "error"
              ? t("home.resource.alerts_error")
              : resourceAlerts.length > 0
                ? t("home.resource.open_alerts", { count: resourceAlerts.length })
                : t("home.resource.no_open_alerts")}
        </p>
      </CardContent>
    </Card>
  );
}

function ResourceForecastPanel({
  forecast,
  phase,
  t,
}: {
  forecast: ReservoirForecast | null;
  phase: string;
  t: Translate;
}) {
  if (phase === "loading" && !forecast) {
    return (
      <div
        data-slot="reservoir-forecast"
        className="rounded-md border border-line p-3 text-xs text-muted-foreground"
      >
        {t("home.reservoir_forecast.loading")}
      </div>
    );
  }
  if (!forecast) {
    return (
      <div
        data-slot="reservoir-forecast"
        className="rounded-md border border-line p-3 text-xs text-muted-foreground"
      >
        <p className="font-medium text-foreground">
          {t("home.reservoir_forecast.unavailable")}
        </p>
        <p className="mt-1">{t("home.reservoir_forecast.error")}</p>
      </div>
    );
  }

  const rate = forecast.net_depletion_rate_pp_per_hour;
  const floor = forecast.reserve_floor_pct;
  const level = forecast.current_level_pct;
  const hours = forecast.time_to_floor_hours;
  const refill = forecast.expected_refill;
  const drought = forecast.drought ?? null;
  const droughtActive = Boolean(drought?.active || forecast.drought_mode_active);
  const droughtReason =
    drought?.activation_reason ?? forecast.drought_activation_reason ?? null;
  const droughtSource =
    drought?.activation_source ?? forecast.drought_activation_source ?? null;
  const effectiveFloor =
    drought?.effective_reserve_floor_l != null
      ? drought.effective_reserve_floor_l
      : null;
  const mappingVersion =
    typeof forecast.volume_mapping?.version === "string"
      ? forecast.volume_mapping.version
      : null;

  return (
    <section
      data-slot="reservoir-forecast"
      aria-label={t("home.reservoir_forecast.title")}
      className="flex flex-col gap-2 rounded-md border border-line bg-surface-muted/40 p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-semibold text-foreground">
          {t("home.reservoir_forecast.title")}
        </p>
        <span className="font-mono text-[10px] uppercase tracking-wide text-muted-foreground">
          {t("home.reservoir_forecast.status", { status: forecast.status })}
        </span>
      </div>

      <div className="flex flex-col gap-1 text-xs text-foreground">
        {level != null ? (
          <p>{t("home.reservoir_forecast.level", { level: level.toFixed(1) })}</p>
        ) : null}
        {floor != null ? (
          <p>{t("home.reservoir_forecast.floor", { floor: floor.toFixed(1) })}</p>
        ) : null}
        {rate != null ? (
          <p>{t("home.reservoir_forecast.rate", { rate: rate.toFixed(2) })}</p>
        ) : null}
        {forecast.litres_per_hour != null ? (
          <p>
            {t("home.reservoir_forecast.rate_litres", {
              rate: forecast.litres_per_hour.toFixed(2),
            })}
          </p>
        ) : null}
      </div>

      {forecast.available ? (
        <p className="text-sm font-medium text-foreground">
          {forecast.status === "valid" && hours != null
            ? t("home.reservoir_forecast.estimate", { hours: hours.toFixed(1) })
            : forecast.status === "beyond_horizon"
              ? t("home.reservoir_forecast.beyond", {
                  horizon: forecast.horizon_h.toFixed(0),
                })
              : forecast.status === "reserve_floor_reached"
                ? t("home.reservoir_forecast.reached")
                : t("home.reservoir_forecast.stable")}
        </p>
      ) : (
        <div className="text-xs text-muted-foreground">
          <p className="font-medium text-foreground">
            {t("home.reservoir_forecast.unavailable")}
          </p>
          <p>
            {t("home.reservoir_forecast.reason", {
              reason: t(reasonKey(forecast.reason), {
                reason: forecast.reason ?? forecast.status,
              }),
            })}
          </p>
        </div>
      )}

      {forecast.available &&
      forecast.status === "valid" &&
      forecast.crossing_timestamp != null ? (
        <p className="text-xs text-muted-foreground">
          {t("home.reservoir_forecast.crossing", {
            time: formatClock(forecast.crossing_timestamp),
          })}
        </p>
      ) : null}

      <p className="text-[11px] leading-relaxed text-muted-foreground">
        {t("home.reservoir_forecast.not_empty_note")}
      </p>
      <p className="text-[11px] leading-relaxed text-muted-foreground">
        {forecast.volume_basis === "litres" && mappingVersion
          ? t("home.reservoir_forecast.basis_litres", { version: mappingVersion })
          : t("home.reservoir_forecast.basis_percentage")}
      </p>

      <div className="flex flex-col gap-0.5 text-[11px] text-muted-foreground">
        {forecast.stale ? (
          <p>{t("home.reservoir_forecast.freshness_stale")}</p>
        ) : forecast.input_age_s != null ? (
          <p>
            {t("home.reservoir_forecast.freshness", {
              age: forecast.input_age_s.toFixed(0),
            })}
          </p>
        ) : (
          <p>{t("home.reservoir_forecast.freshness_missing")}</p>
        )}
        <p>{t("home.reservoir_forecast.confidence", { confidence: forecast.confidence })}</p>
        <p className="break-all">
          {t("home.reservoir_forecast.method", { method: forecast.method })}
        </p>
        <p>
          {t("home.reservoir_forecast.updated", {
            time: formatClock(forecast.last_update),
          })}
        </p>
      </div>

      <div className="text-[11px] text-muted-foreground">
        {refill?.available && refill.expected_refill_at != null ? (
          <p>
            {t("home.reservoir_forecast.refill_expected", {
              time: formatClock(refill.expected_refill_at),
              source: refill.source ?? "—",
            })}
          </p>
        ) : (
          <p>{t("home.reservoir_forecast.refill_unknown")}</p>
        )}
      </div>

      {droughtActive ? (
        <div
          data-slot="reservoir-drought-notice"
          className="flex flex-col gap-1 rounded-md border border-warning/50 bg-warning/10 p-2 text-[11px]"
        >
          <p className="text-xs font-semibold text-foreground">
            {t("home.reservoir_forecast.drought_active")}
          </p>
          {droughtReason ? (
            <p>
              {t("home.reservoir_forecast.drought_reason", {
                reason: droughtReason,
              })}
            </p>
          ) : null}
          {droughtSource ? (
            <p>
              {t("home.reservoir_forecast.drought_source", {
                source: droughtSource,
              })}
            </p>
          ) : null}
          <p>
            {forecast.status === "reserve_floor_reached" || hours == null
              ? forecast.status === "reserve_floor_reached"
                ? t("home.reservoir_forecast.drought_reached")
                : t("home.reservoir_forecast.rate", {
                    rate: (rate ?? 0).toFixed(2),
                  })
              : t("home.reservoir_forecast.drought_estimate", {
                  hours: hours.toFixed(1),
                })}
          </p>
          {refill?.available ? (
            <p>
              {t("home.reservoir_forecast.refill_expected", {
                time: formatClock(refill.expected_refill_at),
                source: refill.source ?? "—",
              })}
            </p>
          ) : (
            <p>{t("home.reservoir_forecast.drought_refill_unknown")}</p>
          )}
          {effectiveFloor != null ? (
            <p>
              {t("home.reservoir_forecast.drought_floor", {
                floor: effectiveFloor.toFixed(1),
              })}
            </p>
          ) : (
            <p>{t("home.reservoir_forecast.drought_floor_unavailable")}</p>
          )}
        </div>
      ) : null}
    </section>
  );
}
