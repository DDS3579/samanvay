"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Freshness } from "@/components/ui/freshness";
import { MetricDisplay } from "@/components/ui/metric-display";
import { ProvenanceMarker } from "@/components/ui/provenance-marker";
import { StatusBadge } from "@/components/ui/status-badge";
import { useEntity } from "@/hooks/use-entities";
import { useT } from "@/i18n";
import { telemetryProvenance } from "@/lib/provenance";
import { useWorldStore } from "@/store/useWorldStore";

/**
 * Resource overview. The calibrated level does not exist yet (no calibration
 * endpoint, every measurement is `calibrated: false`), so the raw distance is
 * shown only as secondary technical information and is never converted to a
 * fill percentage.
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

  const resourceLabel = t(pack.resourceLabelKey);
  const distance = resource?.metrics.find((metric) => metric.metric === "dist_cm") ?? null;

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
            {t("home.resource.raw_distance")}
          </p>
          {distance && distance.value !== null ? (
            <MetricDisplay
              label={t("metric.dist_cm")}
              value={distance.value}
              unit={distance.unit}
              timestampSec={distance.received_at}
              provenance="raw"
              mono
              precision={1}
              className="mt-1"
            />
          ) : (
            <p className="mt-1 text-sm text-muted-foreground">{t("metric.no_value")}</p>
          )}
          <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
            {t("home.resource.raw_note")}
          </p>
          <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground">
            {t("home.resource.no_calibrated_level")}
          </p>
        </div>

        <p className="text-xs text-muted-foreground">{t("home.resource.alerts_unavailable")}</p>
      </CardContent>
    </Card>
  );
}
