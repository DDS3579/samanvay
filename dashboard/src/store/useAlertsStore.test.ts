import { describe, expect, it } from "vitest";

import { alertRecord } from "@/test/alerts";
import {
  alertCounts,
  alertsForNode,
  openAlerts,
  sortByPriority,
  useAlertsStore,
} from "@/store/useAlertsStore";

describe("alerts store", () => {
  it("keeps one record per alert ID and updates it in place", () => {
    const store = useAlertsStore.getState();
    store.applyAlerts([alertRecord()]);
    store.applyAlert(alertRecord({ last_observed_at: 1200 }));

    expect(useAlertsStore.getState().alerts).toHaveLength(1);
    expect(useAlertsStore.getState().alerts[0].last_observed_at).toBe(1200);
  });

  it("keeps history of a resolved alert episode", () => {
    const store = useAlertsStore.getState();
    store.applyAlerts([alertRecord({ id: "a1", status: "resolved", resolved_at: 2000 })]);
    store.applyAlert(alertRecord({ id: "a2", status: "active" }));

    const ids = useAlertsStore.getState().alerts.map((alert) => alert.id);
    expect(ids.sort()).toEqual(["a1", "a2"]);
    expect(openAlerts(useAlertsStore.getState().alerts).map((alert) => alert.id)).toEqual(["a2"]);
  });

  it("counts only open alerts and sorts by severity", () => {
    const alerts = [
      alertRecord({ id: "info", severity: "info" }),
      alertRecord({ id: "critical", severity: "critical" }),
      alertRecord({ id: "ack", status: "acknowledged" }),
      alertRecord({ id: "done", status: "resolved" }),
    ];
    expect(alertCounts(alerts)).toEqual({
      active: 2,
      acknowledged: 1,
      open: 3,
      critical: 1,
      warning: 1,
      info: 1,
    });
    expect(sortByPriority(openAlerts(alerts)).map((alert) => alert.id)).toEqual([
      "critical",
      "ack",
      "info",
    ]);
  });

  it("filters by node", () => {
    const alerts = [alertRecord({ id: "a" }), alertRecord({ id: "b", node_id: "farm_b" })];
    expect(alertsForNode(alerts, "farm_b").map((alert) => alert.id)).toEqual(["b"]);
  });

  it("caps stored history so the store cannot grow without bound", () => {
    const store = useAlertsStore.getState();
    store.applyAlerts(
      Array.from({ length: 260 }, (_, index) =>
        alertRecord({ id: `a${index}`, created_at: index }),
      ),
    );
    expect(useAlertsStore.getState().alerts).toHaveLength(200);
  });

  it("reports loading and error phases without inventing an all-clear", () => {
    useAlertsStore.getState().setPhase("loading");
    expect(useAlertsStore.getState().phase).toBe("loading");
    useAlertsStore.getState().setError("boom");
    expect(useAlertsStore.getState().phase).toBe("error");
    expect(useAlertsStore.getState().alerts).toEqual([]);
  });
});
