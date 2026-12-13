"use client";

import { CircleCheck, CircleDashed, CircleSlash } from "lucide-react";

import { Freshness } from "@/components/ui/freshness";
import { ProvenanceMarker } from "@/components/ui/provenance-marker";
import { useEntities } from "@/hooks/use-entities";
import { useT } from "@/i18n";
import { formatNumber } from "@/lib/format";
import { telemetryProvenance } from "@/lib/provenance";
import { STALE_AFTER_SECONDS } from "@/lib/status";
import type { EntityView } from "@/lib/entities";
import { cn } from "@/lib/utils";
import { useWorldStore } from "@/store/useWorldStore";

type RowTone = "ok" | "off" | "unknown";

const TONE_ICON = {
  ok: CircleCheck,
  off: CircleSlash,
  unknown: CircleDashed,
} as const;

const TONE_CLASS: Record<RowTone, string> = {
  ok: "text-status-healthy-ink",
  off: "text-status-critical-ink",
  unknown: "text-status-neutral-ink",
};

/**
 * Plain-language status. No technical terms, no invented value. A missing
 * signal is Unknown, never a zero and never "fine".
 */
export function StatusStep() {
  const { t } = useT();
  const health = useWorldStore((state) => state.health);
  const connection = useWorldStore((state) => state.connection);
  const { pack, entities } = useEntities();

  const consumers = entities.filter((entity) => entity.kind === "consumer" && !entity.isReserved);
  const resource = entities.find((entity) => entity.kind === "resource") ?? null;
  const provenance = telemetryProvenance();

  return (
    <div className="flex flex-col gap-6">
      <h2 className="text-2xl font-semibold tracking-tight">{t("presentation.status.title")}</h2>

      <div className="grid gap-2 sm:grid-cols-3">
        <PlainRow
          label={t("presentation.status.system")}
          tone={health === null ? "unknown" : health.status === "ok" ? "ok" : "off"}
          value={
            health === null
              ? t("presentation.status.unknown")
              : health.status === "ok"
                ? t("presentation.status.connected")
                : t("presentation.status.degraded")
          }
        />
        <PlainRow
          label={t("presentation.status.broker")}
          tone={health === null ? "unknown" : health.mqtt.connected ? "ok" : "off"}
          value={
            health === null
              ? t("presentation.status.unknown")
              : health.mqtt.connected
                ? t("presentation.status.connected")
                : t("presentation.status.not_connected")
          }
        />
        <PlainRow
          label={t("presentation.status.database")}
          tone={health === null ? "unknown" : health.database.connected ? "ok" : "off"}
          value={
            health === null
              ? t("presentation.status.unknown")
              : health.database.connected
                ? t("presentation.status.connected")
                : t("presentation.status.not_connected")
          }
        />
      </div>

      <div className="flex flex-col gap-2">
        <h3 className="text-sm font-semibold text-muted-foreground">
          {t("presentation.status.nodes", {
            consumer: t(pack.consumerLabelKey),
            resource: t(pack.resourceLabelKey),
          })}
        </h3>
        <ul className="flex flex-col gap-1.5">
          {resource ? <NodeRow entity={resource} label={t(pack.resourceLabelKey)} /> : null}
          {consumers.map((entity) => {
            const key = pack.consumerLabelKeys[entity.id];
            return (
              <NodeRow key={entity.id} entity={entity} label={key ? t(key) : entity.id} />
            );
          })}
          {consumers.length === 0 && !resource ? (
            <li className="text-sm text-muted-foreground">{t("presentation.status.unknown")}</li>
          ) : null}
        </ul>
      </div>

      <div className="flex flex-col gap-2">
        <h3 className="text-sm font-semibold text-muted-foreground">
          {t("presentation.status.values")}
        </h3>
        <ul className="flex flex-col gap-1.5">
          {[resource, ...consumers].filter((entity): entity is EntityView => entity !== null).map((entity) => {
            const newest = entity.newest;
            const consumerKey = pack.consumerLabelKeys[entity.id];
            const label = consumerKey
              ? t(consumerKey)
              : entity.kind === "resource"
                ? t(pack.resourceLabelKey)
                : entity.id;
            const metricKey = newest ? pack.metricKeys[newest.metric] : undefined;

            return (
              <li key={entity.id} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
                <span className="font-medium">{label}</span>
                {newest && newest.value !== null ? (
                  <>
                    <span className="tabular-nums">
                      {formatNumber(newest.value, 1)} {newest.unit}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {metricKey ? t(metricKey) : newest.metric}
                    </span>
                    <Freshness timestampSec={newest.received_at} />
                    <ProvenanceMarker provenance={provenance} />
                  </>
                ) : (
                  <span className="text-xs text-muted-foreground">
                    {t("presentation.status.awaiting_value")}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
        <p className="text-xs text-muted-foreground">{t("presentation.status.provenance_note")}</p>
      </div>

      <p className="text-sm text-muted-foreground">
        {t("presentation.status.resource_availability")}{" "}
        <span className="font-medium text-foreground">
          {t("presentation.status.not_calibrated")}
        </span>
      </p>

      {connection === "reconnecting" || connection === "error" ? (
        <p className="text-sm text-status-warning-ink">{t("presentation.status.reconnecting")}</p>
      ) : null}
    </div>
  );
}

function PlainRow({ label, value, tone }: { label: string; value: string; tone: RowTone }) {
  const Icon = TONE_ICON[tone];
  return (
    <div className="flex items-center gap-2 rounded-md border border-line bg-surface-card px-3 py-2">
      <Icon aria-hidden="true" className={cn("size-4 shrink-0", TONE_CLASS[tone])} />
      <div className="flex min-w-0 flex-col">
        <span className="text-xs text-muted-foreground">{label}</span>
        <span className="text-sm font-semibold">{value}</span>
      </div>
    </div>
  );
}

function NodeRow({ entity, label }: { entity: EntityView; label: string }) {
  const { t } = useT();

  let tone: RowTone = "unknown";
  let value = t("presentation.status.awaiting_value");

  if (entity.status === "offline") {
    tone = "off";
    value = t("presentation.status.not_reporting");
  } else if (entity.status === "healthy" || entity.status === "attention" || entity.status === "critical") {
    tone = "ok";
    value = t("presentation.status.reporting");
  } else if (entity.status === "stale") {
    tone = "unknown";
    value = t("presentation.status.old_data");
  } else if (entity.status === "awaiting_data") {
    tone = "unknown";
    value = t("presentation.status.awaiting_value");
  }

  const Icon = TONE_ICON[tone];

  return (
    <li className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-sm">
      <Icon aria-hidden="true" className={cn("size-4 shrink-0", TONE_CLASS[tone])} />
      <span className="font-medium">{label}</span>
      <span className={cn("text-xs", TONE_CLASS[tone])}>{value}</span>
      <Freshness
        timestampSec={entity.newest?.received_at ?? null}
        staleAfterSec={STALE_AFTER_SECONDS}
      />
    </li>
  );
}
