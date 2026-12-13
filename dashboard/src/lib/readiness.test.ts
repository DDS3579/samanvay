import { describe, expect, it } from "vitest";

import { computeReadiness, overallFromItems, type ReadinessItem } from "@/lib/readiness";
import type { HealthResponse } from "@/lib/types";
import { NOW, farm, measurement, reservoir, worldSnapshot } from "@/test/fixtures";

function healthOk(overrides: Partial<HealthResponse> = {}): HealthResponse {
  return {
    status: "ok",
    project: "Samanvay",
    version: "0.1.0",
    stage: "foundation",
    mqtt: { connected: true, host: "127.0.0.1", port: 1883, error: null },
    database: { connected: true },
    active_pack: "irrigation",
    mode: "observe",
    timestamp: NOW,
    ...overrides,
  };
}

function item(
  status: ReadinessItem["status"],
  required = true,
  id: ReadinessItem["id"] = "backend",
): ReadinessItem {
  return {
    id,
    status,
    required,
    labelKey: "readiness.item.backend",
    descriptionKey: "readiness.item.backend.desc",
    checkKey: "readiness.item.backend.check",
    detailKey: "readiness.detail.health_ok",
    href: null,
  };
}

function findBy(report: ReturnType<typeof computeReadiness>, id: ReadinessItem["id"]) {
  const found = report.items.find((entry) => entry.id === id);
  if (!found) {
    throw new Error(`Missing readiness item ${id}`);
  }
  return found;
}

describe("overall readiness rules", () => {
  it("is Ready only when every item is Ready", () => {
    expect(overallFromItems([item("ready"), item("ready")])).toBe("ready");
  });

  it("is Ready with warnings when warnings exist and nothing is Not ready", () => {
    expect(overallFromItems([item("ready"), item("warning")])).toBe(
      "ready_with_warnings",
    );
  });

  it("is Not ready when any required item is Not ready", () => {
    expect(overallFromItems([item("warning"), item("not_ready")])).toBe("not_ready");
  });

  it("is Unknown when a required item is Unknown, never Ready", () => {
    expect(overallFromItems([item("ready"), item("unknown")])).toBe("unknown");
  });

  it("ignores Unknown from an informational item", () => {
    expect(overallFromItems([item("ready"), item("unknown", false)])).toBe("ready");
  });
});

describe("computeReadiness", () => {
  it("does not report Ready from API health alone", () => {
    const report = computeReadiness({
      health: healthOk(),
      snapshot: null,
      now: NOW,
    });

    expect(report.overall).not.toBe("ready");
    expect(findBy(report, "nodes").status).toBe("not_ready");
  });

  it("reports stale telemetry as a Warning, not Ready", () => {
    const staleMetric = measurement({
      metric: "soil_raw",
      value: 2310,
      raw: 2310,
      unit: "adc",
      received_at: NOW - 180,
    });
    const stale = worldSnapshot({
      farms: [
        farm({ metrics: [staleMetric] }),
        farm({ node_id: "farm_b", metrics: [staleMetric] }),
      ],
    });

    const report = computeReadiness({
      health: healthOk(),
      snapshot: stale,
      now: NOW,
    });

    expect(findBy(report, "freshness").status).toBe("warning");
    expect(report.overall).not.toBe("ready");
  });

  it("keeps calibration Unknown because the API has no evidence", () => {
    const report = computeReadiness({
      health: healthOk(),
      snapshot: worldSnapshot(),
      now: NOW,
    });

    const calibration = findBy(report, "calibration");
    expect(calibration.status).toBe("unknown");
    expect(calibration.detailKey).toBe("readiness.detail.calibration_none");
    expect(report.overall).toBe("unknown");
  });

  it("marks required nodes offline when the snapshot says so", () => {
    const offline = worldSnapshot({
      farms: [
        farm({ connection_state: "offline" }),
        farm({ node_id: "farm_b", connection_state: "offline" }),
      ],
    });

    const report = computeReadiness({ health: healthOk(), snapshot: offline, now: NOW });
    expect(findBy(report, "nodes").status).toBe("not_ready");
    expect(report.overall).toBe("not_ready");
  });

  it("reports the broker and database failures from health", () => {
    const report = computeReadiness({
      health: healthOk({
        status: "degraded",
        mqtt: { connected: false, host: "127.0.0.1", port: 1883, error: "refused" },
        database: { connected: false },
      }),
      snapshot: worldSnapshot(),
      now: NOW,
    });

    expect(findBy(report, "mqtt").status).toBe("not_ready");
    expect(findBy(report, "database").status).toBe("not_ready");
    expect(report.overall).toBe("not_ready");
  });

  it("keeps the reservoir item uncalibrated: it only checks reporting", () => {
    const report = computeReadiness({
      health: healthOk(),
      snapshot: worldSnapshot(),
      now: NOW,
    });

    const reservoirItem = findBy(report, "reservoir");
    expect(reservoirItem.status).toBe("ready");
    expect(reservoirItem.descriptionKey).toBe("readiness.item.reservoir.desc");
  });

  it("shows the reservoir as not ready when it is missing", () => {
    const report = computeReadiness({
      health: healthOk(),
      snapshot: worldSnapshot({ reservoir: null }),
      now: NOW,
    });

    expect(findBy(report, "reservoir").status).toBe("not_ready");
  });

  it("uses the backend mode and never invents AUTO", () => {
    const report = computeReadiness({
      health: healthOk({ mode: "observe" }),
      snapshot: worldSnapshot({ mode: "observe" }),
      now: NOW,
    });

    const mode = findBy(report, "mode");
    expect(mode.status).toBe("ready");
    expect(mode.detailVars?.mode).toBe("observe");

    const unknownReport = computeReadiness({
      health: healthOk({ mode: "weird" }),
      snapshot: worldSnapshot({ mode: "weird" }),
      now: NOW,
    });
    expect(findBy(unknownReport, "mode").status).toBe("unknown");
  });

  it("counts the reservoir as a required node for the freshness check", () => {
    const staleReservoir = worldSnapshot({
      reservoir: reservoir({
        metrics: [
          measurement({
            metric: "dist_cm",
            value: 42.8,
            raw: 42.8,
            unit: "cm",
            received_at: NOW - 90,
          }),
        ],
      }),
    });

    const report = computeReadiness({
      health: healthOk(),
      snapshot: staleReservoir,
      now: NOW,
    });

    expect(findBy(report, "reservoir").status).toBe("warning");
    expect(findBy(report, "freshness").status).toBe("ready");
  });
});
