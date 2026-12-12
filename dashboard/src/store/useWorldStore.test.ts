import { beforeEach, describe, expect, it } from "vitest";

import { useWorldStore } from "@/store/useWorldStore";
import { farm, NOW, worldSnapshot } from "@/test/fixtures";

describe("useWorldStore", () => {
  beforeEach(() => {
    useWorldStore.getState().reset();
  });

  it("ignores a snapshot older than the current one", () => {
    const store = useWorldStore.getState();
    const newer = worldSnapshot({ timestamp: NOW });
    const older = worldSnapshot({ timestamp: NOW - 30, mode: "auto" });

    expect(store.applySnapshot(newer)).toBe(true);
    expect(useWorldStore.getState().applySnapshot(older)).toBe(false);
    expect(useWorldStore.getState().snapshot?.timestamp).toBe(NOW);
    expect(useWorldStore.getState().snapshot?.mode).toBe("observe");
  });

  it("applies an equally old snapshot without going backwards in time", () => {
    const store = useWorldStore.getState();
    store.applySnapshot(worldSnapshot({ timestamp: NOW }));
    expect(useWorldStore.getState().applySnapshot(worldSnapshot({ timestamp: NOW }))).toBe(true);
  });

  it("keeps other reading entries untouched when one metric updates", () => {
    const store = useWorldStore.getState();
    store.applyReading(
      { node_id: "farm_a", metric: "soil_raw", value: 2310, unit: "adc", quality: "raw" },
      NOW - 20,
    );
    const before = useWorldStore.getState().latestReadings;
    const untouched = before["farm_a:soil_raw"];

    useWorldStore.getState().applyReading(
      { node_id: "farm_a", metric: "soil_temp_c", value: 24.1, unit: "C", quality: "raw" },
      NOW - 5,
    );

    const after = useWorldStore.getState().latestReadings;
    expect(after["farm_a:soil_raw"]).toBe(untouched);
    expect(after["farm_a:soil_temp_c"].value).toBe(24.1);
  });

  it("rejects an older reading event for the same metric", () => {
    const store = useWorldStore.getState();
    store.applyReading(
      { node_id: "farm_a", metric: "soil_raw", value: 2310, unit: "adc", quality: "raw" },
      NOW - 5,
    );

    const applied = useWorldStore.getState().applyReading(
      { node_id: "farm_a", metric: "soil_raw", value: 1000, unit: "adc", quality: "raw" },
      NOW - 40,
    );

    expect(applied).toBe(false);
    expect(useWorldStore.getState().latestReadings["farm_a:soil_raw"].value).toBe(2310);
  });

  it("drops a live status overlay that the newer snapshot already covers", () => {
    const store = useWorldStore.getState();
    store.applyNodeStatus({ node_id: "farm_a", state: "offline", last_seen: NOW - 100 }, NOW - 100);

    useWorldStore.getState().applySnapshot(worldSnapshot({ timestamp: NOW }));
    expect(useWorldStore.getState().liveStatus).toEqual({});
  });

  it("reconciles reconnect snapshots without replacing newer live readings", () => {
    const store = useWorldStore.getState();
    store.applySnapshot(worldSnapshot({ timestamp: NOW }));
    store.applyReading(
      { node_id: "farm_a", metric: "soil_temp_c", value: 25.5, unit: "C", quality: "raw" },
      NOW + 10,
    );

    useWorldStore.getState().applySnapshot(
      worldSnapshot({
        timestamp: NOW + 5,
        farms: [
          farm({
            metrics: [
              {
                metric: "soil_temp_c",
                value: 20,
                raw: 20,
                unit: "C",
                received_at: NOW + 5,
                age_seconds: 0,
                quality: "raw",
                calibrated: false,
              },
            ],
          }),
        ],
      }),
    );

    const current = useWorldStore.getState();
    expect(current.snapshot?.timestamp).toBe(NOW + 5);
    expect(current.latestReadings["farm_a:soil_temp_c"].value).toBe(25.5);
  });

  it("ignores older node-status and acknowledgement events", () => {
    const store = useWorldStore.getState();
    store.applySnapshot(worldSnapshot({ timestamp: NOW }));
    store.applyNodeStatus({ node_id: "farm_a", state: "offline", last_seen: NOW + 10 }, NOW + 10);
    store.applyNodeStatus({ node_id: "farm_a", state: "online", last_seen: NOW + 5 }, NOW + 5);
    store.applyAck(
      { cmd_id: "new", node_id: "farm_a", state: "started", pump_on: true },
      NOW + 10,
    );
    store.applyAck(
      { cmd_id: "old", node_id: "farm_a", state: "done", pump_on: false },
      NOW + 5,
    );

    const current = useWorldStore.getState();
    expect(current.liveStatus.farm_a.state).toBe("offline");
    expect(current.activeOperations.farm_a?.cmdId).toBe("new");
  });

  it("tracks an active operation from an acknowledged start", () => {
    const store = useWorldStore.getState();
    store.applyAck(
      { cmd_id: "c-1", node_id: "farm_a", state: "started", pump_on: true },
      NOW,
    );
    expect(useWorldStore.getState().activeOperations.farm_a?.cmdId).toBe("c-1");

    useWorldStore.getState().applyAck(
      { cmd_id: "c-1", node_id: "farm_a", state: "done", pump_on: false },
      NOW + 30,
    );
    expect(useWorldStore.getState().activeOperations.farm_a).toBeUndefined();
  });

  it("coalesces repeated readings from one node into one activity row", () => {
    const store = useWorldStore.getState();
    for (let index = 0; index < 4; index += 1) {
      store.applyReading(
        { node_id: "farm_a", metric: "soil_raw", value: 2300 + index, unit: "adc", quality: "raw" },
        NOW + index,
      );
    }

    expect(useWorldStore.getState().activity).toHaveLength(1);
    expect(useWorldStore.getState().activity[0].value).toBe(2303);
  });
});
