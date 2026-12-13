import { describe, expect, it } from "vitest";

import {
  CAPABILITIES,
  DURATION_DEFAULT_S,
  DURATION_MAX_S,
  DURATION_MIN_S,
  clampDuration,
  isValidDuration,
  pumpCommandAvailable,
  reduceCommand,
  stepIndex,
  type PumpCommandPhase,
} from "@/lib/control";

describe("control capabilities", () => {
  it("marks the pump command as unavailable because the endpoint is missing", () => {
    expect(pumpCommandAvailable()).toBe(false);
    expect(CAPABILITIES.pumpCommand.available).toBe(false);
    expect(CAPABILITIES.pumpCommand.endpoint).toBeNull();
    expect(CAPABILITIES.pumpCommand.reasonKey).toBe("control.pump.unavailable");
  });

  it("marks mode change, kill switch and calibration as unavailable", () => {
    expect(CAPABILITIES.modeChange.available).toBe(false);
    expect(CAPABILITIES.killSwitch.available).toBe(false);
    expect(CAPABILITIES.calibration.available).toBe(false);
  });
});

describe("duration", () => {
  it("accepts whole seconds inside the safe range", () => {
    expect(isValidDuration(DURATION_MIN_S)).toBe(true);
    expect(isValidDuration(DURATION_DEFAULT_S)).toBe(true);
    expect(isValidDuration(DURATION_MAX_S)).toBe(true);
  });

  it("rejects out-of-range, fractional and missing values", () => {
    expect(isValidDuration(DURATION_MIN_S - 1)).toBe(false);
    expect(isValidDuration(DURATION_MAX_S + 1)).toBe(false);
    expect(isValidDuration(12.5)).toBe(false);
    expect(isValidDuration(Number.NaN)).toBe(false);
  });

  it("clamps a value into the safe range", () => {
    expect(clampDuration(0)).toBe(DURATION_MIN_S);
    expect(clampDuration(9_999)).toBe(DURATION_MAX_S);
    expect(clampDuration(Number.NaN)).toBe(DURATION_DEFAULT_S);
  });
});

describe("command state machine", () => {
  function run(events: Parameters<typeof reduceCommand>[1][]) {
    return events.reduce<PumpCommandPhase>(
      (phase, event) => reduceCommand(phase, event),
      "idle",
    );
  }

  it("walks Requested -> Sent -> Received -> Started -> Completed", () => {
    const phase = run([
      { type: "request" },
      { type: "sent" },
      { type: "ack", state: "received" },
      { type: "ack", state: "started" },
      { type: "ack", state: "done" },
    ]);

    expect(phase).toBe("completed");
  });

  it("reaches Rejected and Expired as terminal states", () => {
    expect(run([{ type: "request" }, { type: "ack", state: "rejected" }])).toBe("rejected");
    expect(run([{ type: "request" }, { type: "ack", state: "expired" }])).toBe("expired");
  });

  it("never moves backwards or skips a step", () => {
    expect(
      reduceCommand("sent", { type: "ack", state: "received" }),
    ).toBe("received");
    // A repeated received ack after started must not regress.
    expect(reduceCommand("started", { type: "ack", state: "received" })).toBe("started");
    // A completed command stays completed.
    expect(reduceCommand("completed", { type: "request" })).toBe("requested");
    expect(reduceCommand("completed", { type: "ack", state: "started" })).toBe("completed");
  });

  it("maps each acknowledgement to exactly one phase", () => {
    expect(stepIndex("requested")).toBe(0);
    expect(stepIndex("completed")).toBe(4);
    expect(stepIndex("idle")).toBe(-1);
    expect(stepIndex("rejected")).toBe(-1);
  });
});
