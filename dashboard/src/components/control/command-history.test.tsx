import { fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { translate } from "@/i18n";
import { lifecycleKey, ackKey, commandTimeline } from "@/lib/commands";
import { useCommandsStore } from "@/store/useCommandsStore";
import { useSafetyStore } from "@/store/useSafetyStore";
import { actuationStatus, commandRecord, timedOutCommand } from "@/test/commands";
import { safetyEvaluation } from "@/test/safety";
import { renderWithProviders } from "@/test/render";

import {
  CommandHistory,
  CommandStatusForNode,
  CommandStatusStrip,
} from "./command-history";

function load() {
  useCommandsStore.getState().applyCommands([timedOutCommand(), commandRecord()]);
  useCommandsStore.getState().applyStatus(actuationStatus);
}

afterEach(() => {
  useCommandsStore.getState().reset();
  useSafetyStore.getState().reset();
});

describe("command history", () => {
  it("labels every record as simulation only and keeps physical controls absent", () => {
    load();
    renderWithProviders(<CommandHistory />);

    expect(screen.getAllByText("SIMULATION ONLY — NO PHYSICAL ACTUATION").length).toBeGreaterThan(0);
    expect(screen.getByText(/Nothing was sent to a device/)).toBeInTheDocument();
    expect(screen.getByText("recording")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /execute|water now|start pump/i }),
    ).not.toBeInTheDocument();
  });

  it("shows command identity, lifecycle, retries and last acknowledgement", () => {
    load();
    renderWithProviders(<CommandHistory />);

    expect(screen.getByText("cmd-001")).toBeInTheDocument();
    expect(screen.getByText("cmd-002")).toBeInTheDocument();
    expect(screen.getByText("Started (simulated)")).toBeInTheDocument();
    expect(screen.getByText("Completion timeout")).toBeInTheDocument();
    expect(screen.getAllByText(/Last acknowledgement: Started/).length).toBe(2);
  });

  it("shows only the timeline events that occurred", () => {
    load();
    renderWithProviders(<CommandHistory />);

    const row = screen.getByText("cmd-001").closest("button");
    expect(row).not.toBeNull();
    fireEvent.click(row as HTMLElement);
    expect(screen.getByText("Simulated dispatch")).toBeInTheDocument();
    expect(screen.getByText("Created")).toBeInTheDocument();

    const timedOut = screen.getByText("cmd-002").closest("button");
    fireEvent.click(timedOut as HTMLElement);
    expect(screen.getByText(/No done acknowledgement/)).toBeInTheDocument();
    const steps = commandTimeline(commandRecord());
    expect(steps.find((step) => step.key === "DONE")?.at).toBeNull();
  });

  it("shows an empty state when nothing was recorded", () => {
    renderWithProviders(<CommandHistory />);
    expect(screen.getByText("No commands have been recorded.")).toBeInTheDocument();
  });

  it("shows the linked safety evaluation, rules S1-S8, evidence and clamp detail", () => {
    useSafetyStore.getState().applyEvaluation(safetyEvaluation());
    useCommandsStore.getState().applyCommands([
      commandRecord({
        safety_evaluation_id: "safe-001",
        safety_outcome: "CLAMP",
      }),
    ]);
    renderWithProviders(<CommandHistory />);
    fireEvent.click(screen.getByText("cmd-001").closest("button") as HTMLElement);

    expect(screen.getByText("Safety evaluation")).toBeInTheDocument();
    expect(screen.getByText("Requested runtime")).toBeInTheDocument();
    expect(screen.getByText("Approved runtime")).toBeInTheDocument();
    expect(screen.getByText("90 s")).toBeInTheDocument();
    expect(screen.getByText("60 s")).toBeInTheDocument();
    expect(screen.getAllByText("Rule results S1–S8").length).toBeGreaterThan(0);
    for (const ruleId of ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"]) {
      expect(screen.getAllByText(ruleId).length).toBeGreaterThan(0);
    }
    expect(screen.getByText(/Dispatched to simulator/)).toBeInTheDocument();
    expect(screen.getByText(/RUNTIME_CLAMPED/)).toBeInTheDocument();
    expect(screen.getByText(/ALLOW means the software checks passed/)).toBeInTheDocument();
  });
});

describe("command status surfaces", () => {
  it("shows the simulated in-flight count on Home", () => {
    load();
    renderWithProviders(<CommandStatusStrip />);
    expect(screen.getByText("1")).toBeInTheDocument();
    expect(screen.getByText(/Latest command/)).toBeInTheDocument();
  });

  it("shows the latest command for one farm without hardware claims", () => {
    load();
    renderWithProviders(<CommandStatusForNode nodeId="farm_b" />);
    expect(screen.getByText("cmd-002")).toBeInTheDocument();
    expect(screen.getByText("Completion timeout")).toBeInTheDocument();
    expect(screen.getByText(/simulation transport/)).toBeInTheDocument();
  });
});

describe("command labels", () => {
  it("has English and Nepali lifecycle and acknowledgement labels", () => {
    expect(translate("en", lifecycleKey("SIMULATED_DISPATCHED"))).toBe("Simulated dispatch");
    expect(translate("ne", lifecycleKey("SIMULATED_DISPATCHED"))).toBe("अनुकृत पठावट");
    expect(translate("en", ackKey("done"))).toBe("Done");
    expect(translate("ne", ackKey("done"))).toBe("सम्पन्न");
    expect(translate("ne", lifecycleKey("COMPLETION_TIMEOUT"))).toBe("समाप्ति समय सकियो");
  });

  it("has English and Nepali safety labels", () => {
    expect(translate("en", "safety.rule.S1")).toBe("Reservoir minimum level");
    expect(translate("ne", "safety.rule.S1")).toBe("जलाशय न्यूनतम स्तर");
    expect(translate("en", "safety.outcome.BLOCK")).toBe("Block");
    expect(translate("ne", "safety.outcome.BLOCK")).toBe("रोकियो");
    expect(translate("ne", "safety.kill_switch_state.unknown")).toContain("अज्ञात");
  });
});
