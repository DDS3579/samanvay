import { afterEach, describe, expect, it, vi } from "vitest";

import { deploymentHardware, telemetryProvenance } from "@/lib/provenance";

describe("telemetry provenance fallback", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("identifies simulator data only from the deployment configuration", () => {
    expect(telemetryProvenance("sim")).toBe("simulated");
    vi.stubEnv("NEXT_PUBLIC_DEPLOYMENT_HARDWARE", "simulator");
    expect(deploymentHardware()).toBe("sim");
    expect(telemetryProvenance()).toBe("simulated");
  });

  it("uses unknown when deployment configuration does not identify a simulator", () => {
    expect(telemetryProvenance("unknown")).toBe("unknown");
    expect(telemetryProvenance("mixed")).toBe("unknown");
    expect(telemetryProvenance("real")).toBe("unknown");
  });
});
