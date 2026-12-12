"use client";

import {
  CircleCheck,
  CircleDashed,
  CircleSlash,
  Clock,
  OctagonExclamationPoint,
  TriangleExclamationPoint,
  WifiOff,
} from "lucide-react";

import { useT } from "@/i18n";
import { resolveStatus, type NodeStatusInput, type StatusKey } from "@/lib/status";
import { cn } from "@/lib/utils";

type IconComponent = typeof CircleCheck;

interface Tone {
  icon: IconComponent;
  className: string;
  markClassName: string;
}

/**
 * Status palette per tone. Each tone renders an icon AND a label, so the
 * state is never carried by colour alone.
 */
const TONES: Record<StatusKey, Tone> = {
  not_deployed: {
    icon: CircleSlash,
    className: "bg-status-neutral-bg text-status-neutral-ink border-status-neutral-border",
    markClassName: "text-status-neutral",
  },
  offline: {
    icon: WifiOff,
    className: "bg-status-critical-bg text-status-critical-ink border-status-critical-border",
    markClassName: "text-status-critical",
  },
  awaiting_data: {
    icon: CircleDashed,
    className: "bg-status-neutral-bg text-status-neutral-ink border-status-neutral-border",
    markClassName: "text-status-neutral",
  },
  stale: {
    icon: Clock,
    className: "bg-status-warning-bg text-status-warning-ink border-status-warning-border",
    markClassName: "text-status-warning",
  },
  critical: {
    icon: OctagonExclamationPoint,
    className: "bg-status-critical-bg text-status-critical-ink border-status-critical-border",
    markClassName: "text-status-critical",
  },
  attention: {
    icon: TriangleExclamationPoint,
    className: "bg-status-warning-bg text-status-warning-ink border-status-warning-border",
    markClassName: "text-status-warning",
  },
  healthy: {
    icon: CircleCheck,
    className: "bg-status-healthy-bg text-status-healthy-ink border-status-healthy-border",
    markClassName: "text-status-healthy",
  },
};

interface StatusBadgeProps {
  /** A descriptor. The badge applies the priority rules itself. */
  input?: NodeStatusInput;
  /** Or an already resolved status. */
  status?: StatusKey;
  className?: string;
  size?: "sm" | "md";
}

export function StatusBadge({ input, status, className, size = "sm" }: StatusBadgeProps) {
  const { t } = useT();
  const resolved: StatusKey = status ?? resolveStatus(input ?? {});
  const tone = TONES[resolved];
  const Icon = tone.icon;

  return (
    <span
      data-status={resolved}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md border font-medium",
        size === "sm" ? "px-2 py-0.5 text-xs" : "px-2.5 py-1 text-sm",
        tone.className,
        className,
      )}
    >
      <Icon aria-hidden="true" className={cn("shrink-0", size === "sm" ? "size-3.5" : "size-4")} />
      <span>{t(`status.${resolved}`)}</span>
    </span>
  );
}

export function StatusDot({ status, className }: { status: StatusKey; className?: string }) {
  const tone = TONES[status];
  return (
    <span
      aria-hidden="true"
      className={cn("inline-block size-2 rounded-full bg-current", tone.markClassName, className)}
    />
  );
}
