"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { useT } from "@/i18n";
import { formatClock, formatNumber } from "@/lib/format";
import { metricLabelKey, packFor } from "@/lib/pack";
import { selectActivity, selectConnection, useWorldStore } from "@/store/useWorldStore";

/** Real events only, from the live stream. Nothing is synthesised. */
export function RecentActivity() {
  const { t, lang } = useT();
  const activity = useWorldStore(selectActivity);
  const connection = useWorldStore(selectConnection);
  const activePack = useWorldStore((state) => state.snapshot?.active_pack ?? null);
  const pack = packFor(activePack);

  const describe = (row: (typeof activity)[number]) => {
    if (row.type === "reading") {
      const key = metricLabelKey(pack, row.metric ?? "");
      const metric = key ? t(key) : (row.metric ?? "");
      if (row.value === null || row.value === undefined) {
        return t("home.activity.reading_missing", { metric });
      }
      return t("home.activity.reading", {
        metric,
        value: formatNumber(row.value, 1),
        unit: row.unit ?? "",
      });
    }
    if (row.type === "status") {
      const stateKey =
        row.state === "online" ? "node.online" : row.state === "offline" ? "node.offline" : "node.unknown";
      return t("home.activity.status", { state: t(stateKey) });
    }
    let acknowledgement = "";
    switch (row.state) {
      case "received":
        acknowledgement = t("ack.received");
        break;
      case "started":
        acknowledgement = t("ack.started");
        break;
      case "done":
        acknowledgement = t("ack.done");
        break;
      case "rejected":
        acknowledgement = t("ack.rejected");
        break;
      case "expired":
        acknowledgement = t("ack.expired");
        break;
      default:
        break;
    }
    return t("home.activity.ack", { cmd: row.cmdId ?? "", state: acknowledgement });
  };

  return (
    <Card data-slot="recent-activity">
      <CardHeader>
        <CardTitle className="text-sm">{t("home.activity.section")}</CardTitle>
      </CardHeader>
      <CardContent>
        {connection !== "live" ? (
          <p className="text-xs text-muted-foreground">{t("home.activity.disconnected")}</p>
        ) : activity.length === 0 ? (
          <EmptyState
            title={t("home.activity.empty_title")}
            body={t("home.activity.empty_body")}
            confirmedBy="/ws live stream"
          />
        ) : (
          <ul className="flex flex-col divide-y divide-line">
            {[...activity].reverse().map((row) => (
              <li key={row.id} className="flex items-start gap-2 py-1.5 text-xs">
                <span className="w-16 shrink-0 tabular-nums text-muted-foreground">
                  {formatClock(row.ts, lang)}
                </span>
                <span className="w-24 shrink-0 font-medium text-ink-secondary">
                  {t(`home.activity.type.${row.type}`)}
                </span>
                <span className="min-w-0 flex-1 text-foreground">{describe(row)}</span>
                <span className="shrink-0 font-mono text-[10px] text-muted-foreground">
                  {row.nodeId}
                </span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
