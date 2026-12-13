import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useEntity } from "@/hooks/use-entities";
import { useWorldStore } from "@/store/useWorldStore";
import { farm, measurement, NOW, reservedFarm, worldSnapshot } from "@/test/fixtures";

describe("useEntity subscriptions", () => {
  beforeEach(() => {
    // Freeze the one-second freshness clock so only the store event under test
    // can cause a rerender.
    vi.useFakeTimers();
    useWorldStore.getState().reset();
    useWorldStore.getState().applySnapshot(worldSnapshot());
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("does not rerender an entity for another node's sensor tick", () => {
    const render = vi.fn();
    const { result } = renderHook(() => {
      render();
      return useEntity("farm_b").entity;
    });
    const initialEntity = result.current;

    act(() => {
      useWorldStore.getState().applyReading(
        { node_id: "farm_a", metric: "soil_temp_c", value: 25, unit: "C", quality: "raw" },
        NOW + 1,
      );
    });

    expect(render).toHaveBeenCalledTimes(1);
    expect(result.current).toBe(initialEntity);

    act(() => {
      useWorldStore.getState().applySnapshot(
        worldSnapshot({
          timestamp: NOW + 2,
          farms: [
            farm({
              metrics: [
                measurement({ metric: "soil_temp_c", value: 25, received_at: NOW + 2 }),
              ],
            }),
            farm({ node_id: "farm_b", last_seq: 8 }),
            reservedFarm("farm_c"),
            reservedFarm("farm_d"),
          ],
        }),
      );
    });

    expect(render).toHaveBeenCalledTimes(1);
    expect(result.current).toBe(initialEntity);
  });
});
