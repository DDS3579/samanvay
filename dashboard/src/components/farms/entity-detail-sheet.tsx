"use client";

import { useEffect, useMemo, useState } from "react";

import { AlertDetailSheet } from "@/components/alerts/alert-detail-sheet";
import { AllocationDetail } from "@/components/allocation/allocation-detail";
import { CommandStatusForNode } from "@/components/control/command-history";
import { AlertList } from "@/components/alerts/alert-list";
import { EmptyState } from "@/components/ui/empty-state";
import { Freshness } from "@/components/ui/freshness";
import { ProvenanceMarker } from "@/components/ui/provenance-marker";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { StatusBadge } from "@/components/ui/status-badge";
import { UrgencyDetail } from "@/components/urgency/urgency-detail";
import { useT } from "@/i18n";
import { fetchReadings } from "@/lib/api";
import type { EntityView } from "@/lib/entities";
import { findNodeInSnapshot } from "@/lib/entities";
import { formatClock, formatNumber } from "@/lib/format";
import { consumerLabelKey, metricLabelKey, packFor } from "@/lib/pack";
import { telemetryProvenance } from "@/lib/provenance";
import type { AlertRecord, ReadingRecord } from "@/lib/types";
import { urgencyForNode } from "@/lib/urgency";
import { selectUrgencyNodes, useUrgencyStore } from "@/store/useUrgencyStore";
import {
  alertsForNode,
  openAlerts,
  selectAlerts,
  useAlertsStore,
} from "@/store/useAlertsStore";
import { selectReadings, useWorldStore } from "@/store/useWorldStore";

interface HistoryState {
  forId: string | null;
  status: "ready" | "error";
  rows: ReadingRecord[];
}

export function EntityDetailSheet({
  entity,
  onClose,
}: {
  entity: EntityView | null;
  onClose: () => void;
}) {
  const { t, lang } = useT();
  const entityId = entity?.id ?? null;
  const node = useWorldStore((state) =>
    entityId ? findNodeInSnapshot(state.snapshot, entityId) : null,
  );
  const activePack = useWorldStore((state) => state.snapshot?.active_pack ?? null);
  const storedReadings = useWorldStore(selectReadings);
  const alerts = useAlertsStore(selectAlerts);
  const urgencyNodes = useUrgencyStore(selectUrgencyNodes);
  const urgency = entity?.kind === "consumer" ? urgencyForNode(urgencyNodes, entity.id) : null;
  const [selectedAlert, setSelectedAlert] = useState<AlertRecord | null>(null);
  const nodeAlerts = entityId ? openAlerts(alertsForNode(alerts, entityId)) : [];

  const pack = packFor(activePack);
  const initialHistory = useMemo(
    () => storedReadings.filter((reading) => reading.node_id === entityId),
    [entityId, storedReadings],
  );

  const [history, setHistory] = useState<HistoryState>({ forId: null, status: "ready", rows: [] });

  useEffect(() => {
    if (!entityId) {
      return;
    }
    const controller = new AbortController();
    let cancelled = false;

    fetchReadings({ nodeId: entityId, limit: 20 }, controller.signal)
      .then((rows) => {
        if (!cancelled) {
          setHistory({ forId: entityId, status: "ready", rows });
        }
      })
      .catch(() => {
        if (!cancelled && initialHistory.length === 0) {
          setHistory({ forId: entityId, status: "error", rows: [] });
        }
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [entityId, initialHistory]);

  if (!entity) {
    return null;
  }

  const title =
    entity.kind === "resource"
      ? t(pack.resourceLabelKey)
      : (() => {
          const key = consumerLabelKey(pack, entity.id);
          return key ? t(key) : entity.id;
        })();
  const hasCurrentHistory = history.forId === entity.id;
  const historyRows = hasCurrentHistory ? history.rows : initialHistory;
  const historyError = hasCurrentHistory && history.status === "error";
  const historyLoading = !hasCurrentHistory && initialHistory.length === 0;

  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent side="right" className="w-full max-w-md">
        <SheetHeader>
          <SheetTitle className="flex flex-wrap items-center gap-2">
            <span>{title}</span>
            {entity.isReserved ? null : <StatusBadge status={entity.status} />}
          </SheetTitle>
          <SheetDescription className="font-mono text-[11px]">{entity.id}</SheetDescription>
        </SheetHeader>

        <ScrollArea className="h-[calc(100dvh-8rem)] px-4 pb-6">
          <div className="flex flex-col gap-4 pt-2">
            {entity.isReserved ? (
              <p className="text-xs text-muted-foreground">{t("home.consumers.reserved_note")}</p>
            ) : null}

            <section className="flex flex-col gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                {t("detail.readings")}
              </h3>
              {entity.metrics.length === 0 ? (
                <p className="text-xs text-muted-foreground">{t("detail.no_readings")}</p>
              ) : (
                <ul className="flex flex-col divide-y divide-line">
                  {entity.metrics.map((metric) => {
                    const key = metricLabelKey(pack, metric.metric);
                    const calibrated =
                      metric.calibrated && metric.calibrated_value !== null && metric.calibrated_value !== undefined;
                    const shownValue = calibrated ? metric.calibrated_value : metric.value;
                    const shownUnit = calibrated
                      ? (metric.calibrated_unit ?? metric.unit)
                      : metric.unit;
                    return (
                      <li key={metric.metric} className="flex flex-col gap-0.5 py-2">
                        <div className="flex items-baseline justify-between gap-2">
                          <span className="text-xs text-ink-secondary">
                            {key ? t(key) : metric.metric}
                          </span>
                          <span className="text-sm font-semibold tabular-nums">
                            {shownValue === null || shownValue === undefined
                              ? t("metric.no_value")
                              : `${formatNumber(shownValue, 1)} ${shownUnit}`}
                          </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5">
                          <Freshness timestampSec={metric.received_at} />
                          <ProvenanceMarker
                            provenance={
                              calibrated
                                ? "estimated"
                                : metric.metric.endsWith("_raw")
                                  ? "raw"
                                  : telemetryProvenance()
                            }
                          />
                          <span className="font-mono text-[10px] text-muted-foreground">
                            {metric.quality}
                          </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[10px] text-muted-foreground">
                          {metric.raw !== null && metric.raw !== undefined ? (
                            <span className="font-mono">
                              {t("detail.raw_value")}: {formatNumber(metric.raw, 1)}{" "}
                              {metric.raw_unit ?? metric.unit}
                            </span>
                          ) : null}
                          {metric.calibration_id ? (
                            <span className="font-mono">
                              {t("detail.calibration")}: {metric.calibration_id}
                              {metric.calibration_version !== null && metric.calibration_version !== undefined
                                ? ` v${metric.calibration_version}`
                                : ""}
                            </span>
                          ) : null}
                          {metric.quality_reason ? <span>{metric.quality_reason}</span> : null}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            {entity.kind === "consumer" ? (
              urgency ? (
                <UrgencyDetail node={urgency} />
              ) : (
                <section className="flex flex-col gap-1">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    {t("urgency.title")}
                  </h3>
                  <p className="text-[11px] text-muted-foreground">{t("urgency.empty")}</p>
                </section>
              )
            ) : null}

            {entity.kind === "consumer" ? <AllocationDetail nodeId={entity.id} /> : null}

            {entity.kind === "consumer" ? <CommandStatusForNode nodeId={entity.id} /> : null}

            <section className="flex flex-col gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                {t("detail.history")}
              </h3>
              {historyLoading ? (
                <p className="text-xs text-muted-foreground">{t("loading.title")}</p>
              ) : historyError ? (
                <p className="text-xs text-muted-foreground">{t("detail.history_error")}</p>
              ) : historyRows.length === 0 ? (
                <EmptyState
                  title={t("detail.history_empty")}
                  body={t("detail.history")}
                  confirmedBy="GET /api/readings"
                />
              ) : (
                <ul className="flex flex-col divide-y divide-line">
                  {historyRows
                    .slice(-8)
                    .reverse()
                    .map((row) => {
                      const key = metricLabelKey(pack, row.metric);
                      return (
                        <li key={row.id} className="flex items-center gap-2 py-1 text-[11px]">
                          <span className="w-16 shrink-0 tabular-nums text-muted-foreground">
                            {formatClock(row.ts, lang)}
                          </span>
                          <span className="min-w-0 flex-1 truncate text-ink-secondary">
                            {key ? t(key) : row.metric}
                          </span>
                          <span className="shrink-0 tabular-nums">
                            {row.value === null ? t("metric.no_value") : formatNumber(row.value, 1)}
                            {row.value === null ? "" : ` ${row.unit}`}
                          </span>
                        </li>
                      );
                    })}
                </ul>
              )}
            </section>

            <section className="flex flex-col gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                {t("detail.alerts")}
              </h3>
              {entity.isReserved ? (
                <p className="text-xs text-muted-foreground">{t("detail.alerts_reserved")}</p>
              ) : (
                <AlertList
                  alerts={nodeAlerts}
                  onSelect={setSelectedAlert}
                  emptyBodyKey="alerts.none_for_node"
                />
              )}
            </section>

            <section className="flex flex-col gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                {t("detail.decisions")}
              </h3>
              <p className="text-xs text-muted-foreground">{t("detail.decisions_empty")}</p>
            </section>

            <section className="flex flex-col gap-1">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                {t("detail.technical")}
              </h3>
              <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]">
                <dt className="text-muted-foreground">{t("detail.deployment")}</dt>
                <dd className="font-medium">{entity.deploymentStatus}</dd>
                <dt className="text-muted-foreground">{t("detail.firmware")}</dt>
                <dd className="font-mono">{node?.firmware_version ?? t("topbar.unknown")}</dd>
                <dt className="text-muted-foreground">{t("detail.ip")}</dt>
                <dd className="font-mono">{node?.ip ?? t("topbar.unknown")}</dd>
                <dt className="text-muted-foreground">{t("detail.rssi")}</dt>
                <dd className="font-mono tabular-nums">
                  {node?.rssi === null || node?.rssi === undefined
                    ? t("topbar.unknown")
                    : `${node.rssi} dBm`}
                </dd>
                <dt className="text-muted-foreground">{t("detail.uptime")}</dt>
                <dd className="font-mono tabular-nums">
                  {node?.uptime_s === null || node?.uptime_s === undefined
                    ? t("topbar.unknown")
                    : `${node.uptime_s} s`}
                </dd>
                <dt className="text-muted-foreground">{t("detail.last_seen")}</dt>
                <dd>
                  {node?.last_seen ? (
                    formatClock(node.last_seen, lang)
                  ) : (
                    <span className="text-muted-foreground">{t("freshness.missing")}</span>
                  )}
                </dd>
              </dl>
            </section>

            <Button type="button" variant="outline" size="sm" onClick={onClose} className="self-start">
              {t("detail.close")}
            </Button>
          </div>
        </ScrollArea>
      </SheetContent>

      <AlertDetailSheet alert={selectedAlert} onClose={() => setSelectedAlert(null)} />
    </Sheet>
  );
}
