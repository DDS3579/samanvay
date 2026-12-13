"use client";

import { CircleCheck, CircleDashed, CircleSlash } from "lucide-react";

import { useT } from "@/i18n";
import type { TranslationKey } from "@/i18n";
import type { EntityView } from "@/lib/entities";
import { STALE_AFTER_SECONDS } from "@/lib/status";
import { cn } from "@/lib/utils";

export type PreconditionStatus = "pass" | "fail" | "unknown";

export interface PreconditionRow {
  key: TranslationKey;
  status: PreconditionStatus;
  detailKey: TranslationKey;
  detailVars?: Record<string, string | number>;
}

const STATUS_CLASS: Record<PreconditionStatus, string> = {
  pass: "text-status-healthy-ink",
  fail: "text-status-critical-ink",
  unknown: "text-status-neutral-ink",
};

const STATUS_ICON = {
  pass: CircleCheck,
  fail: CircleSlash,
  unknown: CircleDashed,
} as const;

const STATUS_KEY: Record<PreconditionStatus, TranslationKey> = {
  pass: "control.pump.pre.pass",
  fail: "control.pump.pre.fail",
  unknown: "control.pump.pre.unknown",
};

/** Safety preconditions for one node. Every row is real or Unknown. */
export function preconditionsFor(
  entity: EntityView | null,
  mode: string | null,
  now: number,
): PreconditionRow[] {
  const rows: PreconditionRow[] = [];

  if (!entity) {
    rows.push({
      key: "control.pump.pre.online",
      status: "unknown",
      detailKey: "readiness.detail.node_missing",
    });
    rows.push({
      key: "control.pump.pre.freshness",
      status: "unknown",
      detailKey: "control.pump.pre.no_reading",
    });
  } else {
    const age = entity.newest?.received_at ?? null;
    const ageSeconds = age === null ? null : Math.max(0, Math.round(now - age));

    if (ageSeconds === null) {
      rows.push({
        key: "control.pump.pre.freshness",
        status: "fail",
        detailKey: "control.pump.pre.no_reading",
      });
    } else if (ageSeconds >= STALE_AFTER_SECONDS) {
      rows.push({
        key: "control.pump.pre.freshness",
        status: "fail",
        detailKey: "control.pump.pre.stale",
        detailVars: { age: ageSeconds },
      });
    } else {
      rows.push({
        key: "control.pump.pre.freshness",
        status: "pass",
        detailKey: "control.pump.pre.fresh",
        detailVars: { age: ageSeconds },
      });
    }

    rows.push(
      entity.connectionState === "online"
        ? {
            key: "control.pump.pre.online",
            status: "pass",
            detailKey: "control.pump.pre.online_ok",
          }
        : {
            key: "control.pump.pre.online",
            status: entity.connectionState === "offline" ? "fail" : "unknown",
            detailKey: "control.pump.pre.online_off",
            detailVars: { state: entity.connectionState },
          },
    );
  }

  if (mode === null) {
    rows.push({
      key: "control.pump.pre.mode",
      status: "unknown",
      detailKey: "control.pump.pre.mode_unknown",
    });
  } else if (mode === "observe") {
    rows.push({
      key: "control.pump.pre.mode",
      status: "fail",
      detailKey: "control.pump.pre.mode_observe",
    });
  } else {
    rows.push({
      key: "control.pump.pre.mode",
      status: "pass",
      detailKey: "control.pump.pre.mode_ok",
      detailVars: { mode },
    });
  }

  rows.push({
    key: "control.pump.pre.kill_switch",
    status: "unknown",
    detailKey: "control.pump.pre.kill_switch_unknown",
  });

  return rows;
}

export function SafetyPreconditions({ rows }: { rows: PreconditionRow[] }) {
  const { t } = useT();

  return (
    <div className="flex flex-col gap-1.5">
      <p className="text-xs font-medium text-muted-foreground">
        {t("control.pump.preconditions")}
      </p>
      <ul className="flex flex-col gap-1">
        {rows.map((row) => {
          const Icon = STATUS_ICON[row.status];
          return (
            <li
              key={row.key}
              data-precondition={row.status}
              className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-xs"
            >
              <Icon aria-hidden="true" className={cn("size-3.5 shrink-0", STATUS_CLASS[row.status])} />
              <span className="font-medium">{t(row.key)}</span>
              <span className={cn("text-[11px]", STATUS_CLASS[row.status])}>
                {t(STATUS_KEY[row.status])}
              </span>
              <span className="w-full text-[11px] text-muted-foreground sm:w-auto">
                {t(row.detailKey, row.detailVars)}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
