import { fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { translate } from "@/i18n";
import { lifecycleKey, ackKey, commandTimeline } from "@/lib/commands";
import { useCommandsStore } from "@/store/useCommandsStore";
import { actuationStatus, commandRecord, timedOutCommand } from "@/test/commands";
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
});
