import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ResourceMap } from "@/components/farms/resource-map";
import { useWorldStore } from "@/store/useWorldStore";
import { worldSnapshot } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    fetchReadings: vi.fn().mockResolvedValue([]),
  };
});

describe("ResourceMap", () => {
  beforeEach(() => {
    useWorldStore.getState().reset();
    useWorldStore.getState().applySnapshot(worldSnapshot());
  });

  it("renders every consumer slot and names the status in each accessible label", () => {
    renderWithProviders(<ResourceMap />);

    expect(screen.getByRole("button", { name: /Farm A / })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Farm D / })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Reservoir / })).toBeInTheDocument();
  });

  it("keeps reserved consumers neutral and out of the resource links", () => {
    const { container } = renderWithProviders(<ResourceMap />);

    expect(screen.getByRole("button", { name: /Farm D Expansion Ready Not Deployed/ })).toHaveTextContent(
      "Expansion Ready",
    );
    expect(container.querySelectorAll("line")).toHaveLength(2);
    expect(screen.getByText(/pump_a → Farm A, pump_b → Farm B/)).toBeInTheDocument();
  });

  it("opens the detail sheet from the keyboard and returns focus on Escape", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    renderWithProviders(<ResourceMap />);

    const node = screen.getByRole("button", { name: /Farm A / });
    node.focus();
    expect(node).toHaveFocus();

    await user.keyboard("{Enter}");

    const dialog = await screen.findByRole("dialog");
    expect(dialog).toBeInTheDocument();
    expect(within(dialog).getByText("Farm A")).toBeInTheDocument();
    expect(within(dialog).getByText("Latest readings")).toBeInTheDocument();

    await user.keyboard("{Escape}");

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    await waitFor(() => {
      expect(node).toHaveFocus();
    });
  });

  it("opens with the Space key too", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    renderWithProviders(<ResourceMap />);

    const node = screen.getByRole("button", { name: /Reservoir / });
    node.focus();
    await user.keyboard(" ");

    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("shows no flow indicator when no operation is active", () => {
    const { container } = renderWithProviders(<ResourceMap />);

    expect(screen.queryByText("Active")).toBeNull();
    expect(container.querySelector(".motion-safe\\:animate-pulse")).toBeNull();
  });

  it("shows an activity indicator only for an acknowledged active operation", () => {
    useWorldStore.getState().applyAck(
      { cmd_id: "c-9", node_id: "farm_b", state: "started", pump_on: true },
      Math.floor(Date.now() / 1000),
    );

    renderWithProviders(<ResourceMap />);

    expect(screen.getByText("Active")).toBeInTheDocument();
  });
});
