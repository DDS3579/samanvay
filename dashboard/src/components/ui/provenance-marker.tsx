"use client";

import { useT } from "@/i18n";
import { telemetryProvenance, type Provenance } from "@/lib/provenance";
import { cn } from "@/lib/utils";

const LABEL_KEYS = {
  real: "provenance.real",
  simulated: "provenance.simulated",
  estimated: "provenance.estimated",
  raw: "provenance.raw",
  unknown: "provenance.unknown",
} as const;

const MARK_CLASS: Record<Provenance, string> = {
  real: "bg-status-healthy",
  simulated: "bg-brand",
  estimated: "bg-status-warning",
  raw: "bg-status-neutral",
  unknown: "bg-status-neutral",
};

interface ProvenanceMarkerProps {
  /**
   * Resolved provenance. Defaults to configuration-derived telemetry
   * provenance, so a telemetry value is never labelled by guesswork.
   */
  provenance?: Provenance;
  className?: string;
}

export function ProvenanceMarker({ provenance, className }: ProvenanceMarkerProps) {
  const { t } = useT();
  const resolved = provenance ?? telemetryProvenance();

  return (
    <span
      data-provenance={resolved}
      className={cn(
        "inline-flex items-center gap-1 text-[11px] leading-tight text-muted-foreground",
        className,
      )}
    >
      <span aria-hidden="true" className={cn("size-1.5 rounded-full", MARK_CLASS[resolved])} />
      <span>{t(LABEL_KEYS[resolved])}</span>
    </span>
  );
}
