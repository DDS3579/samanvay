import { afterEach, describe, expect, it } from "vitest";

import {
  urgencyNode,
  insufficientNode,
  reservedNode,
} from "@/test/urgency";
import { urgencyPayload } from "@/test/urgency";
import { useUrgencyStore } from "@/store/useUrgencyStore";

import { bandLabelKey, formatScore, rankedUrgency, urgencyReasonKey } from "./urgency";

describe("urgency helpers", () => {
  it("ranks only valid scores, highest first", () => {
    const ranked = rankedUrgency([
      urgencyNode({ node_id: "farm_a", score: 0.2 }),
      urgencyNode({ node_id: "farm_b", score: 0.9 }),
      insufficientNode(),
      reservedNode("farm_c"),
    ]);
    expect(ranked.map((node) => node.node_id)).toEqual(["farm_b", "farm_a"]);
  });

  it("maps reason codes and bands to translation keys with a safe fallback", () => {
    expect(urgencyReasonKey("MOISTURE_STALE")).toBe("urgency.reason.MOISTURE_STALE");
    expect(urgencyReasonKey("SOMETHING_NEW")).toBe("urgency.reason.unknown");
    expect(bandLabelKey("critical")).toBe("urgency.band.critical");
    expect(bandLabelKey(null)).toBe("urgency.band.none");
  });

  it("formats a missing score without inventing a zero", () => {
    expect(formatScore(null)).toBe("—");
    expect(formatScore(0.5)).toBe("0.50");
  });
});

describe("urgency store", () => {
  afterEach(() => {
    useUrgencyStore.getState().reset();
  });

  it("applies a REST payload", () => {
    useUrgencyStore.getState().applyUrgency(urgencyPayload([urgencyNode()]));
    const state = useUrgencyStore.getState();
    expect(state.phase).toBe("ready");
    expect(state.nodes).toHaveLength(1);
    expect(state.scoredCount).toBe(1);
    expect(state.method).toBe("linear_30m_fallback");
  });

  it("ignores an older WebSocket update", () => {
    useUrgencyStore.getState().applyUrgency(urgencyPayload([urgencyNode({ score: 0.6 })]));
    useUrgencyStore.getState().applyEvent({
      generated_at: 1,
      active_pack: "irrigation",
      method: "linear_30m_fallback",
      provenance: "sim",
      count: 1,
      scored_count: 1,
      nodes: [urgencyNode({ score: 0.1 })],
    });
    expect(useUrgencyStore.getState().nodes[0].score).toBe(0.6);
  });
});
