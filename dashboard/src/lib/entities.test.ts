import { describe, expect, it } from "vitest";

import { buildEntities, findEntity, statusInputFor } from "@/lib/entities";
import { STALE_AFTER_SECONDS } from "@/lib/status";
import { farm, measurement, NOW, reservoir, worldSnapshot } from "@/test/fixtures";

describe("buildEntities", () => {
  it("resolves the priority order from real fixture shapes", () => {
    const snapshot = worldSnapshot({
      farms: [
        farm({ node_id: "farm_a", connection_state: "offline" }),
        farm({
          node_id: "farm_b",
          connection_state: "online",
          metrics: [measurement({ metric: "soil_temp_c", value: null, quality: "missing" })],
        }),
        farm({
          node_id: "farm_c",
          deployment_status: "active",
          connection_state: "online",
          metrics: [measurement({ metric: "soil_temp_c", value: 22, received_at: NOW - 120 })],
        }),
        farm({
          node_id: "farm_d",
          deployment_status: "reserved",
          connection_state: "unknown",
          metrics: [],
        }),
      ],
      reservoir: reservoir({ connection_state: "unknown" }),
    });

    const entities = buildEntities(snapshot, { now: NOW });
    const byId = Object.fromEntries(entities.map((entity) => [entity.id, entity.status]));

    expect(byId.farm_a).toBe("offline");
    expect(byId.farm_b).toBe("awaiting_data");
    expect(byId.farm_c).toBe("stale");
    expect(byId.farm_d).toBe("not_deployed");
    // The reservoir has fresh valid readings, so healthy is correct here.
    expect(byId.reservoir).toBe("healthy");
  });

  it("keeps reserved slots neutral and never gives them readings", () => {
    const snapshot = worldSnapshot({
      farms: [
        farm(),
        farm({ node_id: "farm_b" }),
        farm({
          node_id: "farm_c",
          deployment_status: "reserved",
          metrics: [measurement({ metric: "soil_temp_c", value: 22 })],
        }),
        farm({ node_id: "farm_d", deployment_status: "reserved" }),
      ],
    });
    const entities = buildEntities(snapshot, { now: NOW });
    const reserved = entities.filter((entity) => entity.isReserved);

    expect(reserved).toHaveLength(2);
    for (const entity of reserved) {
      expect(entity.status).toBe("not_deployed");
      expect(entity.metrics).toEqual([]);
      expect(entity.hasValidReading).toBe(false);
      expect(entity.newest).toBeNull();
    }
  });

  it("transitions to stale exactly at the 60 second threshold", () => {
    const fresh = buildEntities(
      worldSnapshot({
        farms: [farm({ metrics: [measurement({ metric: "soil_temp_c", value: 24, received_at: NOW - (STALE_AFTER_SECONDS - 1) })] })],
        reservoir: null,
      }),
      { now: NOW },
    );

    const stale = buildEntities(
      worldSnapshot({
        farms: [farm({ metrics: [measurement({ metric: "soil_temp_c", value: 24, received_at: NOW - STALE_AFTER_SECONDS })] })],
        reservoir: null,
      }),
      { now: NOW },
    );

    expect(fresh[0].status).toBe("healthy");
    expect(stale[0].status).toBe("stale");
  });

  it("lets a newer live reading win over the REST snapshot", () => {
    const snapshot = worldSnapshot({
      farms: [
        farm({
          metrics: [measurement({ metric: "soil_temp_c", value: 20, received_at: NOW - 30 })],
        }),
      ],
      reservoir: null,
    });

    const entities = buildEntities(snapshot, {
      now: NOW,
      latestReadings: {
        "farm_a:soil_temp_c": measurement({
          metric: "soil_temp_c",
          value: 25.5,
          unit: "C",
          received_at: NOW - 2,
        }),
      },
    });

    expect(entities[0].metrics.find((metric) => metric.metric === "soil_temp_c")?.value).toBe(25.5);
    expect(entities[0].status).toBe("healthy");
  });

  it("ignores a live reading older than the snapshot value", () => {
    const snapshot = worldSnapshot({
      farms: [
        farm({
          metrics: [measurement({ metric: "soil_temp_c", value: 20, received_at: NOW - 2 })],
        }),
      ],
      reservoir: null,
    });

    const entities = buildEntities(snapshot, {
      now: NOW,
      latestReadings: {
        "farm_a:soil_temp_c": measurement({
          metric: "soil_temp_c",
          value: 12,
          received_at: NOW - 50,
        }),
      },
    });

    expect(entities[0].metrics.find((metric) => metric.metric === "soil_temp_c")?.value).toBe(20);
  });

  it("applies a live node_status overlay", () => {
    const snapshot = worldSnapshot({ farms: [farm({ connection_state: "online" })], reservoir: null });
    const entities = buildEntities(snapshot, {
      now: NOW,
      liveStatus: { farm_a: { state: "offline", last_seen: NOW, receivedAt: NOW } },
    });

    expect(entities[0].status).toBe("offline");
  });

  it("returns no entities without a snapshot", () => {
    expect(buildEntities(null, { now: NOW })).toEqual([]);
  });

  it("never marks a node healthy when it has no valid value", () => {
    const input = statusInputFor(
      { node_id: "farm_a", deployment_status: "active", connection_state: "online" },
      [measurement({ metric: "soil_raw", value: null, quality: "missing" })],
      undefined,
      NOW,
    );

    expect(input.hasValidReading).toBe(false);
    expect(input.latestReadingAgeSeconds).toBeNull();
  });
});

describe("findEntity", () => {
  it("finds one entity by id and returns null for an unknown id", () => {
    const entities = buildEntities(worldSnapshot(), { now: NOW });
    expect(findEntity(entities, "farm_b")?.id).toBe("farm_b");
    expect(findEntity(entities, "farm_z")).toBeNull();
    expect(findEntity(entities, null)).toBeNull();
  });
});
