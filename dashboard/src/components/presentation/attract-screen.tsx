"use client";

import { useMemo } from "react";
import { CircleUserRound, Database } from "lucide-react";

import { useT } from "@/i18n";
import { packFor, schematicPositions } from "@/lib/pack";
import { useWorldStore } from "@/store/useWorldStore";
import { usePresentationStore } from "@/store/usePresentationStore";
import { cn } from "@/lib/utils";

/**
 * Attract screen. The schematic is decorative: it shows structure only, never
 * a value, status or statistic.
 */
export function AttractScreen() {
  const { t } = useT();
  const begin = usePresentationStore((state) => state.begin);
  const activePack = useWorldStore((state) => state.snapshot?.active_pack ?? null);
  const snapshot = useWorldStore((state) => state.snapshot);

  const pack = useMemo(() => packFor(activePack), [activePack]);
  const resourceLabel = t(pack.resourceLabelKey);
  const consumerLabel = t(pack.consumerLabelKey);

  const consumerIds = useMemo(() => {
    if (snapshot) {
      return snapshot.farms.filter((farm) => farm.deployment_status === "active").map((farm) => farm.node_id);
    }
    return ["farm_a", "farm_b"];
  }, [snapshot]);

  const positions = useMemo(
    () => schematicPositions("resource", consumerIds, pack),
    [consumerIds, pack],
  );

  return (
    <div className="flex flex-col items-center gap-8 text-center">
      <div className="flex flex-col items-center gap-3">
        <span aria-hidden="true" className="size-3 rounded-full bg-brand" />
        <p className="text-4xl font-semibold tracking-tight sm:text-5xl">{t("app.name")}</p>
        <p className="max-w-xl text-base leading-relaxed text-ink-secondary sm:text-lg">
          {t("presentation.attract.tagline")}
        </p>
      </div>

      <div
        role="img"
        aria-label={t("presentation.attract.schematic_aria", {
          resource: resourceLabel,
          consumer: consumerLabel,
        })}
        className="relative h-48 w-full max-w-2xl overflow-hidden rounded-md border border-line bg-surface-card sm:h-56"
      >
        <svg aria-hidden="true" className="absolute inset-0 h-full w-full" viewBox="0 0 100 100" preserveAspectRatio="none">
          {consumerIds.map((id) => {
            const from = positions.resource;
            const to = positions[id];
            if (!from || !to) {
              return null;
            }
            return (
              <line
                key={id}
                x1={from.x}
                y1={from.y}
                x2={to.x}
                y2={to.y}
                stroke="var(--line-strong)"
                strokeWidth={0.5}
                vectorEffect="non-scaling-stroke"
              />
            );
          })}
        </svg>

        <Node
          x={positions.resource?.x ?? 20}
          y={positions.resource?.y ?? 50}
          label={resourceLabel}
          icon={<Database aria-hidden="true" className="size-4" />}
          emphasis
        />
        {consumerIds.map((id) => {
          const position = positions[id];
          if (!position) {
            return null;
          }
          const key = pack.consumerLabelKeys[id];
          return (
            <Node
              key={id}
              x={position.x}
              y={position.y}
              label={key ? t(key) : id}
              icon={<CircleUserRound aria-hidden="true" className="size-4" />}
            />
          );
        })}
      </div>

      <button
        type="button"
        onClick={begin}
        className="rounded-md bg-brand px-6 py-3 text-sm font-semibold text-brand-foreground shadow-sm hover:bg-brand-hover focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
      >
        {t("presentation.attract.begin")}
      </button>
    </div>
  );
}

function Node({
  x,
  y,
  label,
  icon,
  emphasis = false,
}: {
  x: number;
  y: number;
  label: string;
  icon: React.ReactNode;
  emphasis?: boolean;
}) {
  return (
    <span
      style={{ left: `${x}%`, top: `${y}%` }}
      className={cn(
        "absolute flex -translate-x-1/2 -translate-y-1/2 items-center gap-1.5 rounded-md border bg-surface-card px-2.5 py-1.5 text-xs font-medium shadow-sm",
        emphasis ? "border-brand/40 text-foreground" : "border-line text-ink-secondary",
      )}
    >
      {icon}
      {label}
    </span>
  );
}
