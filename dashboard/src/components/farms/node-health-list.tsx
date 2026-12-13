"use client";

import { useCallback, useEffect, useState } from "react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Freshness, useNowSecondsRounded } from "@/components/ui/freshness";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { useT } from "@/i18n";
import { alertTypeKey } from "@/lib/alerts";
import { fetchNodeStatus } from "@/lib/api";
import { formatClock, formatRelativeSeconds } from "@/lib/format";
import type { StatusKey } from "@/lib/status";
import type { NodeHealthRecord, NodeStatusResponse } from "@/lib/types";

const REFRESH_MS = 10_000;

function badgeStatus(node: NodeHealthRecord): StatusKey {
  if (node.health === "reserved") {
    return "not_deployed";
  }
  if (node.health === "unknown") {
    return "awaiting_data";
  }
  return node.health;
}

/**
 * Node health for the Farms page. It reads GET /api/nodes/status and shows one
 * badge per node, so connectivity, freshness and sensor quality never compete.
 * A failed request shows an error, never an all-clear.
 */
export function NodeHealthList() {
  const { t, lang } = useT();
  const now = useNowSecondsRounded(5);
  const [data, setData] = useState<NodeStatusResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (signal: AbortSignal) => {
    try {
      const response = await fetchNodeStatus(signal);
      if (!signal.aborted) {
        setData(response);
        setError(null);
      }
    } catch (cause) {
      if (!signal.aborted) {
        setError(cause instanceof Error ? cause.message : "Node status unavailable");
      }
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    // The first read is deferred out of the effect body so it cannot set state
    // synchronously during the render commit.
    const first = window.setTimeout(() => {
      void load(controller.signal);
    }, 0);
    const timer = window.setInterval(() => {
      void load(controller.signal);
    }, REFRESH_MS);
    return () => {
      controller.abort();
      window.clearTimeout(first);
      window.clearInterval(timer);
    };
  }, [load]);

  return (
    <Card data-slot="node-health">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <span>{t("health.title")}</span>
          {data ? (
            <span className="text-[11px] font-normal text-muted-foreground">
              {t("health.checked", { time: formatClock(data.checked_at, lang) })}
            </span>
          ) : null}
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {error && !data ? (
          <p className="text-xs text-status-warning-ink">{t("health.error")}</p>
        ) : data === null ? (
          <Skeleton className="h-24 w-full" />
        ) : data.nodes.length === 0 ? (
          <EmptyState
            title={t("health.empty_title")}
            body={t("health.empty_body")}
            confirmedBy="GET /api/nodes/status"
          />
        ) : (
          <ul className="flex flex-col gap-2">
            {data.nodes.map((node) => {
              const qualityEntries = Object.entries(node.metric_quality).filter(
                ([, count]) => count > 0,
              );
              const invalidTotal = qualityEntries.reduce((total, [, count]) => total + count, 0);
              return (
                <li
                  key={node.node_id}
                  data-health={node.health}
                  className="flex flex-col gap-1 rounded-md border border-line bg-surface-muted/40 p-2"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs font-semibold">{node.node_id}</span>
                    <span className="text-[11px] text-muted-foreground">
                      {t(
                        node.node_type === "farm"
                          ? "node_type.farm"
                          : node.node_type === "reservoir"
                            ? "node_type.reservoir"
                            : "node_type.unknown",
                      )}
                    </span>
                    <StatusBadge status={badgeStatus(node)} className="ml-auto" />
                  </div>

                  <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-muted-foreground">
                    <span>
                      {t("health.last_telemetry")}:{" "}
                      {node.last_telemetry_at === null ? (
                        t("health.never")
                      ) : (
                        <Freshness
                          timestampSec={node.last_telemetry_at}
                          staleAfterSec={node.freshness_threshold_s}
                        />
                      )}
                    </span>
                    {node.last_status_at !== null ? (
                      <span>
                        {t("health.last_status")}:{" "}
                        <span className="tabular-nums">
                          {formatRelativeSeconds(
                            Math.max(0, now - node.last_status_at),
                            lang,
                          )}
                        </span>
                      </span>
                    ) : null}
                    {node.connection_state !== "unknown" ? (
                      <span>
                        {t("health.connectivity")}: {t(`health.state.${node.connection_state}`)}
                      </span>
                    ) : null}
                    {node.firmware_version ? (
                      <span>
                        {t("health.firmware")}:{" "}
                        <span className="font-mono">{node.firmware_version}</span>
                      </span>
                    ) : null}
                  </div>

                  <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px]">
                                        <span className="text-muted-foreground">
                      {t("health.sensor_quality")}: {" "}
                      {invalidTotal === 0
                        ? t("health.all_valid")
                        : qualityEntries
                            .map(([quality, count]) => `${quality} ×${count}`)
                            .join(", ")}
                    </span>
                    {node.calibrated_metric_count > 0 ? (
                      <span className="text-muted-foreground">
                        {t("health.calibrated", { count: node.calibrated_metric_count })}
                      </span>
                    ) : null}
                    {node.open_alert ? (
                      <span className="text-status-warning-ink">
                        {t("health.open_alert", {
                          type: t(alertTypeKey(node.open_alert)),
                        })}
                      </span>
                    ) : null}
                    {node.health === "reserved" ? (
                      <span className="text-muted-foreground">{t("health.reserved_note")}</span>
                    ) : null}
                  </div>

                  {node.reasons.length > 0 ? (
                    <p className="text-[10px] text-muted-foreground">
                      {t("health.reasons")}: {node.reasons.join(", ")}
                    </p>
                  ) : null}

                  {node.health !== "reserved" ? (
                    <p className="text-[10px] text-muted-foreground">
                      {t("health.provenance_note", { source: node.provenance })}
                    </p>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}

        {error && data ? (
          <p className="text-[11px] text-status-warning-ink">{t("health.error_stale")}</p>
        ) : null}
      </CardContent>
    </Card>
  );
}
