import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { allocationPreview, unavailablePreview } from "@/test/allocation";
import { renderWithProviders } from "@/test/render";
import { useAllocationStore } from "@/store/useAllocationStore";

import { AllocationDetail } from "./allocation-detail";
import { AllocationList } from "./allocation-list";
import { AllocationSummary } from "./allocation-summary";

function load(plan = allocationPreview()) {
  useAllocationStore.getState().applyPreview(plan);
}

afterEach(() => {
  useAllocationStore.getState().reset();
});

describe("allocation summary", () => {
  it("shows a proposed plan with budget and never claims execution", () => {
    load();
    renderWithProviders(<AllocationSummary />);

    expect(screen.getByText("Water allocation preview")).toBeInTheDocument();
    expect(screen.getAllByText("PROPOSED — NOT EXECUTED").length).toBeGreaterThan(0);
    expect(screen.getByText("15.00 L")).toBeInTheDocument();
    expect(screen.getByText("12.00 L")).toBeInTheDocument();
    expect(screen.getByText(/Highest priority: Farm A/)).toBeInTheDocument();
    expect(screen.getByText(/Nothing has been executed/)).toBeInTheDocument();
  });

  it("shows an unavailable budget without inventing litres", () => {
    load(unavailablePreview());
    renderWithProviders(<AllocationSummary />);

    expect(screen.getByText("Usable water volume is unavailable.")).toBeInTheDocument();
    expect(screen.getByText(/A level percentage is not converted to litres/)).toBeInTheDocument();
    expect(screen.getByText("No farm is proposed to receive water.")).toBeInTheDocument();
    expect(screen.queryByText("0.00 L")).not.toBeInTheDocument();
  });
});

describe("allocation list", () => {
  it("lists every farm with rank, request, grant, reason and constraint", () => {
    load();
    renderWithProviders(<AllocationList />);

    expect(screen.getByText("#1")).toBeInTheDocument();
    expect(screen.getByText("#2")).toBeInTheDocument();
    expect(screen.getByText("Below target — water proposed")).toBeInTheDocument();
    expect(screen.getByText("Critical moisture — water proposed")).toBeInTheDocument();
    expect(screen.getByText("At or above target")).toBeInTheDocument();
    expect(screen.getByText(/The usable budget set the amount/)).toBeInTheDocument();
  });

  it("marks reserved farms as reserved, not as zero priority", () => {
    load();
    renderWithProviders(<AllocationList />);

    expect(screen.getByText("Reserved slot — not allocated")).toBeInTheDocument();
    expect(screen.getAllByText("0.00 L").length).toBeGreaterThan(0);
  });

  it("shows the unavailable resource state on the farms page", () => {
    load(unavailablePreview());
    renderWithProviders(<AllocationList />);
    expect(screen.getByText(/A level percentage is not converted to litres/)).toBeInTheDocument();
    expect(screen.getByText("No valid urgency score")).toBeInTheDocument();
  });
});

describe("allocation detail", () => {
  it("explains one farm's grant and limiting constraint", () => {
    load();
    renderWithProviders(<AllocationDetail nodeId="farm_a" />);

    expect(screen.getByText("#1")).toBeInTheDocument();
    expect(screen.getByText("8.75 L")).toBeInTheDocument();
    expect(screen.getByText("5.00 L")).toBeInTheDocument();
    expect(screen.getByText("50.0 s")).toBeInTheDocument();
    expect(screen.getByText(/The farm's own need set the amount/)).toBeInTheDocument();
    expect(screen.getByText("2.00 %/L")).toBeInTheDocument();
  });

  it("shows an empty state when the farm has no allocation record", () => {
    renderWithProviders(<AllocationDetail nodeId="farm_z" />);
    expect(screen.getByText(/No allocation record was returned/)).toBeInTheDocument();
  });
});

describe("allocation store", () => {
  it("ignores an older preview", () => {
    load();
    useAllocationStore.getState().applyPreview({
      ...allocationPreview(),
      generated_at: 1,
      plan_id: "older",
    });
    expect(useAllocationStore.getState().plan?.plan_id).toBe("alloc-test-preview");
  });
});
