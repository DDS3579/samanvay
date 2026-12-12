import { describe, expect, it } from "vitest";

import { resolveStatus, STALE_AFTER_SECONDS } from "@/lib/status";

describe("resolveStatus priority order", () => {
  it("returns not_deployed for a reserved slot even when everything else is set", () => {
    expect(
      resolveStatus({
        deploymentStatus: "reserved",
        connectionState: "offline",
        hasValidReading: false,
        critical: true,
        attention: true,
      }),
    ).toBe("not_deployed");
  });

  it("returns offline before awaiting data", () => {
    expect(
      resolveStatus({ deploymentStatus: "active", connectionState: "offline", hasValidReading: false }),
    ).toBe("offline");
  });

  it("returns awaiting_data for an active node with no valid reading", () => {
    expect(
      resolveStatus({ deploymentStatus: "active", connectionState: "online", hasValidReading: false }),
    ).toBe("awaiting_data");
  });

  it("returns stale at and after the 60 second threshold", () => {
    const base = {
      deploymentStatus: "active" as const,
      connectionState: "online" as const,
      hasValidReading: true,
    };
    expect(resolveStatus({ ...base, latestReadingAgeSeconds: STALE_AFTER_SECONDS - 1 })).toBe(
      "healthy",
    );
    expect(resolveStatus({ ...base, latestReadingAgeSeconds: STALE_AFTER_SECONDS })).toBe("stale");
    expect(resolveStatus({ ...base, latestReadingAgeSeconds: 3600 })).toBe("stale");
  });

  it("treats a missing age as stale, never as fresh", () => {
    expect(
      resolveStatus({
        deploymentStatus: "active",
        connectionState: "online",
        hasValidReading: true,
        latestReadingAgeSeconds: null,
      }),
    ).toBe("stale");
  });

  it("returns critical before attention and healthy", () => {
    expect(
      resolveStatus({
        deploymentStatus: "active",
        connectionState: "online",
        hasValidReading: true,
        latestReadingAgeSeconds: 5,
        critical: true,
        attention: true,
      }),
    ).toBe("critical");
  });

  it("returns attention before healthy", () => {
    expect(
      resolveStatus({
        deploymentStatus: "active",
        connectionState: "online",
        hasValidReading: true,
        latestReadingAgeSeconds: 5,
        attention: true,
      }),
    ).toBe("attention");
  });

  it("returns healthy only for fresh valid data without an issue", () => {
    expect(
      resolveStatus({
        deploymentStatus: "active",
        connectionState: "online",
        hasValidReading: true,
        latestReadingAgeSeconds: 5,
      }),
    ).toBe("healthy");
  });
});
