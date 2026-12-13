"use client";

import { useMemo, useState } from "react";
import { CircleUserRound, Cog, Database } from "lucide-react";

import { EntityDetailSheet } from "@/components/farms/entity-detail-sheet";
import { useEntities } from "@/hooks/use-entities";
import { useT } from "@/i18n";
import { findEntity, type EntityView } from "@/lib/entities";
import { consumerLabelKey, schematicPositions } from "@/lib/pack";
import { selectActiveOperations, useWorldStore } from "@/store/useWorldStore";
import { cn } from "@/lib/utils";

const ICONS = {
  resource: Database,
  consumer: CircleUserRound,
  actuator: Cog,
} as const;

function nodeButtonId(id: string) {
  return `map-node-${id}`;
}

export function ResourceMap() {
  const { t } = useT();
  const { pack, entities } = useEntities();
  const activeOperations = useWorldStore(selectActiveOperations);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const consumers = entities.filter((entity) => entity.kind === "consumer");
  const resource = entities.find((entity) => entity.kind === "resource") ?? null;

  const positions = useMemo(
    () => schematicPositions(resource?.id ?? "resource", consumers.map((entity) => entity.id), pack),
    [resource?.id, consumers, pack],
  );

  const selected = findEntity(entities, selectedId);

  const closeSheet = () => {
    const previous = selectedId;
    setSelectedId(null);
    if (previous) {
      // Explicit focus return; Radix also restores focus, this makes it certain.
      setTimeout(() => {
        document.getElementById(nodeButtonId(previous))?.focus();
      }, 0);
    }
  };

  const labelFor = (entity: EntityView) => {
    if (entity.kind === "resource") {
      return t(pack.resourceLabelKey);
    }
    const key = consumerLabelKey(pack, entity.id);
    return key ? t(key) : entity.id;
  };
  const actuatorAssignments =
    pack.actuators
      .map(({ id, consumerId }) => {
        const key = consumerLabelKey(pack, consumerId);
        const consumer = key ? t(key) : consumerId;
        return `${id} → ${consumer}`;
      })
      .join(", ") || t("map.none_configured");

  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-muted-foreground">{t("map.hint")}</p>
      <p className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
        <ICONS.actuator aria-hidden="true" className="size-3.5 shrink-0" />
        <span>
          {t("map.pack_details", {
            actuator: t(pack.actuatorLabelKey),
            assignments: actuatorAssignments,
            unit: t(pack.unitKey),
          })}
        </span>
      </p>

      <div
        data-slot="resource-map"
        className="relative w-full overflow-hidden rounded-md border border-line bg-surface-card"
      >
        <div className="relative aspect-[4/3] w-full sm:aspect-[16/9]">
          <svg
            aria-hidden="true"
            className="absolute inset-0 h-full w-full"
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
          >
            {resource
              ? consumers.filter((consumer) => !consumer.isReserved).map((consumer) => {
                  const from = positions[resource.id];
                  const to = positions[consumer.id];
                  if (!from || !to) {
                    return null;
                  }
                  const active = Boolean(activeOperations[consumer.id]);
                  return (
                    <line
                      key={`link-${consumer.id}`}
                      x1={from.x}
                      y1={from.y}
                      x2={to.x}
                      y2={to.y}
                      stroke={active ? "var(--brand)" : "var(--line-strong)"}
                      strokeWidth={active ? 0.9 : 0.5}
                      strokeDasharray={consumer.isReserved ? "2 2" : undefined}
                      vectorEffect="non-scaling-stroke"
                    />
                  );
                })
              : null}
          </svg>

          {[...(resource ? [resource] : []), ...consumers].map((entity) => {
            const position = positions[entity.id];
            if (!position) {
              return null;
            }
            const Icon = ICONS[entity.kind];
            const label = labelFor(entity);
            const active = Boolean(activeOperations[entity.id]);
            const reserved = entity.isReserved;
            const actuator = pack.actuators.find(
              (candidate) => candidate.consumerId === entity.id,
            );
            const accessibleName = reserved
              ? `${label} ${t("map.reserved")} ${t(`status.${entity.status}`)}`
              : actuator
                ? `${label} ${t(`status.${entity.status}`)} ${t(pack.actuatorLabelKey)} ${actuator.id}`
                : `${label} ${t(`status.${entity.status}`)}`;

            return (
              <button
                key={entity.id}
                id={nodeButtonId(entity.id)}
                type="button"
              data-reserved={reserved ? "true" : "false"}
              aria-disabled={reserved ? "true" : undefined}
                onClick={() => setSelectedId(entity.id)}
                aria-haspopup="dialog"
                aria-label={accessibleName}
                style={{ left: `${position.x}%`, top: `${position.y}%` }}
                className={cn(
                  "absolute flex max-w-[9.5rem] -translate-x-1/2 -translate-y-1/2 flex-col items-start gap-0.5 rounded-md border bg-surface-card px-2 py-1.5 text-left shadow-sm transition-colors duration-150 hover:bg-surface-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[color:var(--ring)]",
                  reserved
                    ? "border-status-neutral-border opacity-70"
                    : "border-line",
                )}
              >
                <span className="flex items-center gap-1.5">
                  <Icon aria-hidden="true" className="size-3.5 shrink-0 text-ink-secondary" />
                  <span className="truncate text-xs font-semibold">{label}</span>
                </span>
                {" "}

                {reserved ? (
                  <span className="text-[10px] leading-tight text-status-neutral-ink">
                    {t("map.reserved")}
                  </span>
                ) : (
                  <span className="flex items-center gap-1 text-[10px] leading-tight text-muted-foreground">
                    <span
                      aria-hidden="true"
                      className={cn(
                        "size-1.5 rounded-full",
                        entity.status === "healthy"
                          ? "bg-status-healthy"
                          : entity.status === "offline" || entity.status === "critical"
                            ? "bg-status-critical"
                            : entity.status === "stale" || entity.status === "attention"
                              ? "bg-status-warning"
                              : "bg-status-neutral",
                      )}
                    />
                    {" "}
                    {t(`status.${entity.status}`)}
                  </span>
                )}

                {actuator && !reserved ? (
                  <span className="flex items-center gap-1 text-[10px] leading-tight text-muted-foreground">
                    <ICONS.actuator aria-hidden="true" className="size-3 shrink-0" />
                    {" "}
                    {t(pack.actuatorLabelKey)}
                    {" "}
                    <span className="font-mono">{actuator.id}</span>
                  </span>
                ) : null}

                {active && !reserved ? (
                  <span className="flex items-center gap-1 text-[10px] font-medium text-brand">
                    <span
                      aria-hidden="true"
                      className="size-1.5 rounded-full bg-brand motion-safe:animate-pulse"
                    />
                    {t("map.active")}
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>
      </div>

      <EntityDetailSheet entity={selected} onClose={closeSheet} />
    </div>
  );
}
