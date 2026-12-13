import { beforeEach, describe, expect, it } from "vitest";

import { usePresentationStore } from "@/store/usePresentationStore";
import { useWorldStore } from "@/store/useWorldStore";
import { NOW, worldSnapshot } from "@/test/fixtures";

describe("usePresentationStore", () => {
  beforeEach(() => {
    usePresentationStore.getState().reset();
  });

  it("starts on attract with no run started", () => {
    const state = usePresentationStore.getState();
    expect(state.step).toBe("attract");
    expect(state.startedAt).toBeNull();
    expect(state.visited).toEqual(["attract"]);
  });

  it("begins the guided run", () => {
    usePresentationStore.getState().begin();
    const state = usePresentationStore.getState();
    expect(state.step).toBe("status");
    expect(state.startedAt).not.toBeNull();
    expect(state.visited).toEqual(["attract", "status"]);
  });

  it("moves forward and wraps back to attract after the last step", () => {
    const store = usePresentationStore.getState();
    store.begin();

    for (const expected of ["decision", "benchmark", "try", "attract"]) {
      usePresentationStore.getState().next();
      expect(usePresentationStore.getState().step).toBe(expected);
    }
  });

  it("does not go before attract", () => {
    usePresentationStore.getState().back();
    expect(usePresentationStore.getState().step).toBe("attract");
  });

  it("reset returns to attract and clears story progress", () => {
    const store = usePresentationStore.getState();
    store.begin();
    store.next();
    store.next();

    usePresentationStore.getState().reset();
    const state = usePresentationStore.getState();
    expect(state.step).toBe("attract");
    expect(state.startedAt).toBeNull();
    expect(state.lastTransitionAt).toBeNull();
    expect(state.visited).toEqual(["attract"]);
  });

  it("reset does not alter operational world data", () => {
    useWorldStore.getState().reset();
    useWorldStore.getState().applySnapshot(worldSnapshot({ timestamp: NOW }));
    useWorldStore.getState().applyReading(
      { node_id: "farm_a", metric: "soil_temp_c", value: 24.4, unit: "C", quality: "raw" },
      NOW + 1,
    );

    const before = useWorldStore.getState();
    const beforeSnapshot = before.snapshot;
    const beforeReadings = before.latestReadings;
    const beforeActivity = before.activity;

    usePresentationStore.getState().begin();
    usePresentationStore.getState().reset();

    const after = useWorldStore.getState();
    expect(after.snapshot).toBe(beforeSnapshot);
    expect(after.latestReadings).toBe(beforeReadings);
    expect(after.activity).toBe(beforeActivity);
    expect(after.connection).toBe(before.connection);
  });
});
