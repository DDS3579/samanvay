"use client";

import { memo, useMemo } from "react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { MetricDisplay } from "@/components/ui/metric-display";
import { StatusBadge } from "@/components/ui/status-badge";
import { useEntity } from "@/hooks/use-entities";
import { useT } from "@/i18n";
import type { EntityView } from "@/lib/entities";
import { consumerLabelKey, metricLabelKey, packFor, type PackProfile } from "@/lib/pack";
import { telemetryProvenance } from "@/lib/provenance";
import { useUiStore } from "@/store/useUiStore";
import { useWorldStore } from "@/store/useWorldStore";

function createConsumerSlotsSelector() {
  let previous: Array<{ node_id: string; deployment_status: string }> = [];
  return (state: ReturnType<typeof useWorldStore.getState>) => {
    const farms =
      state.snapshot?.farms.map(({ node_id, deployment_status }) => ({
        node_id,
        deployment_status,
      })) ?? [];
    if (
      farms.length === previous.length &&
      farms.every((farm, index) => {
        const prior = previous[index];
        return (
          prior !== undefined &&
          farm.node_id === prior.node_id &&
          farm.deployment_status === prior.deployment_status
        );
      })
    ) {
      return previous;
    }
    previous = farms;
    return previous;
  };
}

export const ConsumerCard = memo(function ConsumerCard({
  entity: fallbackEntity,
  entityId,
  pack,
}: {
  entity?: EntityView;
  entityId?: string;
  pack: PackProfile;
}) {
  const { t } = useT();
  const id = entityId ?? fallbackEntity?.id ?? null;
  const { entity: liveEntity } = useEntity(id);
  const entity = liveEntity ?? fallbackEntity;
  if (!entity) {
    return null;
  }

  const labelKey = consumerLabelKey(pack, entity.id);
  const label = labelKey ? t(labelKey) : entity.id;

  if (entity.isReserved) {
    return (
      <Card data-slot="consumer-card" data-reserved="true" className="opacity-80">
        <CardHeader>
          <CardTitle className="flex items-center justify-between gap-2">
            <span className="text-sm font-semibold text-ink-secondary">{label}</span>
            <span className="inline-flex items-center gap-1.5 rounded-md border border-status-neutral-border bg-status-neutral-bg px-2 py-0.5 text-xs font-medium text-status-neutral-ink">
              {t("home.consumers.reserved")}
            </span>
          </CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-xs leading-relaxed text-muted-foreground">
            {t("home.consumers.reserved_note")}
          </p>
        </CardContent>
      </Card>
    );
  }

  const primary = entity.metrics
    .filter((metric) => metric.value !== null && !metric.metric.endsWith("_raw"))
    .sort((left, right) => {
      const byTimestamp = (right.received_at ?? 0) - (left.received_at ?? 0);
      if (byTimestamp !== 0) {
        return byTimestamp;
      }
      if (left.metric === "soil_temp_c") {
        return -1;
      }
      if (right.metric === "soil_temp_c") {
        return 1;
      }
      return left.metric.localeCompare(right.metric);
    })[0] ?? null;
  const rawAdc = entity.metrics.find((metric) => metric.metric === "soil_raw") ?? null;
  const primaryLabelKey = primary ? metricLabelKey(pack, primary.metric) : null;

  return (
    <Card data-slot="consumer-card" data-reserved="false">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-sm font-semibold">{label}</span>
          <StatusBadge status={entity.status} />
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <p className="text-xs text-muted-foreground">
          {entity.hasValidReading ? t("home.consumers.reporting") : t("home.consumers.no_reading")}
        </p>

        {primary ? (
          <MetricDisplay
            label={primaryLabelKey ? t(primaryLabelKey) : t("metric.unknown")}
            value={primary.value}
            unit={primary.unit}
            timestampSec={primary.received_at}
            provenance={telemetryProvenance()}
          />
        ) : (
          <p className="text-sm text-muted-foreground">{t("metric.no_value")}</p>
        )}

        {rawAdc && rawAdc.value !== null ? (
          <div className="rounded-md border border-line bg-surface-muted/60 p-2">
            <MetricDisplay
              label={t("metric.soil_raw")}
              value={rawAdc.value}
              unit={rawAdc.unit}
              timestampSec={rawAdc.received_at}
              provenance="raw"
              mono
              precision={0}
            />
            <p className="mt-1 text-[11px] text-muted-foreground">
              {t("home.consumers.uncalibrated")}
            </p>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
});

export function ConsumerCards() {
  const { t } = useT();
  const slotsSelector = useMemo(() => createConsumerSlotsSelector(), []);
  const farms = useWorldStore(slotsSelector);
  const activePack = useWorldStore((state) => state.snapshot?.active_pack ?? null);
  const pack = packFor(activePack);
  const view = useUiStore((state) => state.view);

  const active = farms.filter((farm) => farm.deployment_status !== "reserved");
  const reserved = farms.filter((farm) => farm.deployment_status === "reserved");

  return (
    <section className="flex flex-col gap-2" aria-labelledby="consumer-slots-heading">
      <h2 id="consumer-slots-heading" className="text-sm font-semibold tracking-tight">
        {t("home.consumers.section", { consumer: t(pack.consumerLabelKey) })}
      </h2>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {active.map((farm) => (
          <ConsumerCard key={farm.node_id} entityId={farm.node_id} pack={pack} />
        ))}
        {view === "presentation"
          ? null
          : reserved.map((farm) => (
              <ConsumerCard key={farm.node_id} entityId={farm.node_id} pack={pack} />
            ))}
      </div>

      {view === "presentation" && reserved.length > 0 ? (
        <p className="text-[11px] text-muted-foreground">
          {t("home.consumers.presentation_note")}
        </p>
      ) : null}
    </section>
  );
}
