"use client";

import { Freshness } from "@/components/ui/freshness";
import { ProvenanceMarker } from "@/components/ui/provenance-marker";
import { useT } from "@/i18n";
import { formatNumber } from "@/lib/format";
import type { Provenance } from "@/lib/provenance";
import { cn } from "@/lib/utils";

interface MetricDisplayProps {
  label: string;
  value: number | null | undefined;
  unit?: string;
  /** Timestamp of the value, in epoch seconds. */
  timestampSec?: number | null;
  provenance?: Provenance;
  precision?: number;
  /** True for technical readouts (IDs, raw ADC). Never for dashboard numbers. */
  mono?: boolean;
  className?: string;
}

export function MetricDisplay({
  label,
  value,
  unit,
  timestampSec,
  provenance,
  precision = 1,
  mono = false,
  className,
}: MetricDisplayProps) {
  const { t } = useT();
  const hasValue = value !== null && value !== undefined && Number.isFinite(value);

  return (
    <div className={cn("flex flex-col gap-1", className)}>
      <span className="text-xs font-medium text-muted-foreground">{label}</span>

      <span className="flex items-baseline gap-1">
        {hasValue ? (
          <>
            <span
              className={cn(
                "text-2xl font-semibold leading-none tabular-nums text-foreground",
                mono && "font-mono",
              )}
            >
              {formatNumber(value, precision)}
            </span>
            {unit ? (
              <span className="text-xs text-muted-foreground tabular-nums">{unit}</span>
            ) : null}
          </>
        ) : (
          <span className="text-sm font-medium text-muted-foreground">{t("metric.no_value")}</span>
        )}
      </span>

      <Freshness timestampSec={timestampSec} />
      <ProvenanceMarker provenance={provenance} />
    </div>
  );
}
