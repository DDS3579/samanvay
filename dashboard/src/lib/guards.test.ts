import { describe, expect, it } from "vitest";

import { isAckEvent, isNodeStatusEvent, isReadingEvent, isWorldSnapshot } from "@/lib/guards";
import { worldSnapshot } from "@/test/fixtures";

describe("WebSocket event guards", () => {
  it("accepts valid implemented payloads", () => {
    expect(isWorldSnapshot(worldSnapshot())).toBe(true);
    expect(
      isReadingEvent({
        node_id: "farm_a",
        metric: "soil_raw",
        value: null,
        unit: "adc",
        quality: "missing",
      }),
    ).toBe(true);
    expect(isNodeStatusEvent({ node_id: "farm_a", state: "offline", last_seen: 100 })).toBe(true);
    expect(isAckEvent({ cmd_id: "c-1", node_id: "farm_a", state: "started", pump_on: true })).toBe(
      true,
    );
  });

  it("rejects malformed or incomplete payloads without throwing", () => {
    expect(isWorldSnapshot({ timestamp: 100, farms: [null] })).toBe(false);
    expect(isReadingEvent({ node_id: "farm_a", metric: "soil_raw", value: "zero" })).toBe(false);
    expect(isNodeStatusEvent({ node_id: "farm_a", state: "unknown", last_seen: "now" })).toBe(false);
    expect(isAckEvent({ cmd_id: "c-1", node_id: "farm_a", state: "started", pump_on: "yes" })).toBe(
      false,
    );
  });
});
