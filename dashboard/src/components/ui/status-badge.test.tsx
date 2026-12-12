import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { StatusBadge } from "@/components/ui/status-badge";
import { STATUS_ORDER, type StatusKey } from "@/lib/status";
import { renderWithProviders } from "@/test/render";

const LABELS: Record<StatusKey, string> = {
  not_deployed: "Not Deployed",
  offline: "Offline",
  awaiting_data: "Awaiting Data",
  stale: "Stale",
  critical: "Critical",
  attention: "Attention",
  healthy: "Healthy",
};

describe("StatusBadge", () => {
  it.each(STATUS_ORDER)("renders an icon and a plain-language label for %s", (status) => {
    const { container } = renderWithProviders(<StatusBadge status={status} />);

    const badge = container.querySelector(`[data-status="${status}"]`);
    expect(badge).not.toBeNull();
    expect(screen.getByText(LABELS[status])).toBeInTheDocument();
    // Colour is never the only signal: an icon must be present too.
    expect(badge?.querySelector("svg")).not.toBeNull();
  });

  it("resolves the priority rules from a descriptor", () => {
    const { container } = renderWithProviders(
      <StatusBadge
        input={{
          deploymentStatus: "active",
          connectionState: "online",
          hasValidReading: true,
          latestReadingAgeSeconds: 120,
          critical: true,
        }}
      />,
    );

    expect(container.querySelector('[data-status="stale"]')).not.toBeNull();
    expect(screen.getByText("Stale")).toBeInTheDocument();
  });

  it("shows reserved slots as not deployed", () => {
    const { container } = renderWithProviders(
      <StatusBadge input={{ deploymentStatus: "reserved", connectionState: "unknown" }} />,
    );

    expect(container.querySelector('[data-status="not_deployed"]')).not.toBeNull();
    expect(screen.getByText("Not Deployed")).toBeInTheDocument();
  });
});
