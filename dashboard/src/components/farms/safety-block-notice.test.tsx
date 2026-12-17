import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { useSafetyStore } from "@/store/useSafetyStore";
import { blockedSafetyEvaluation, safetyEvaluation } from "@/test/safety";
import { renderWithProviders } from "@/test/render";

import { SafetyBlockNotice, latestBlocksByNode } from "./safety-block-notice";

afterEach(() => {
  useSafetyStore.getState().reset();
});

describe("Farms safety block notice", () => {
  it("shows one concise plain-language reason per blocked farm", () => {
    useSafetyStore.getState().applyEvaluations([
      blockedSafetyEvaluation({ evaluation_id: "safe-a", node_id: "farm_a", evaluated_at: 100 }),
      blockedSafetyEvaluation({
        evaluation_id: "safe-b",
        node_id: "farm_b",
        evaluated_at: 200,
        rule_results: blockedSafetyEvaluation().rule_results.map((rule) =>
          rule.rule_id === "S5"
            ? {
                ...rule,
                status: "BLOCK",
                reason_codes: ["MOISTURE_AT_OR_ABOVE_SATURATION"],
                evidence: { value: 90 },
              }
            : rule.rule_id === "S1"
              ? { ...rule, status: "PASS", reason_codes: ["RESERVOIR_LEVEL_SAFE"] }
              : rule,
        ),
        failed_rule_ids: ["S5"],
        reason_codes: ["MOISTURE_AT_OR_ABOVE_SATURATION"],
      }),
      safetyEvaluation({ evaluation_id: "safe-clamp", node_id: "farm_a", outcome: "CLAMP" }),
    ]);
    renderWithProviders(<SafetyBlockNotice />);

    expect(screen.getAllByText(/Irrigation is currently blocked/).length).toBeGreaterThan(0);
    expect(screen.getByText("Reservoir level is below the safe minimum.")).toBeInTheDocument();
    expect(
      screen.getByText("Soil moisture is at or above the saturation limit."),
    ).toBeInTheDocument();
    // Internal rule codes do not leak into the plain Farms view.
    expect(screen.queryByText(/RESERVOIR_BELOW_MINIMUM/)).not.toBeInTheDocument();
    expect(screen.queryByText(/MOISTURE_AT_OR_ABOVE_SATURATION/)).not.toBeInTheDocument();
    expect(screen.queryByText(/S1|S5/)).not.toBeInTheDocument();
  });

  it("keeps only the latest block per node", () => {
    const latest = latestBlocksByNode([
      blockedSafetyEvaluation({ evaluation_id: "old", node_id: "farm_a", evaluated_at: 10 }),
      blockedSafetyEvaluation({ evaluation_id: "new", node_id: "farm_a", evaluated_at: 20 }),
      blockedSafetyEvaluation({ evaluation_id: "b", node_id: "farm_b", evaluated_at: 15 }),
    ]);
    expect(latest.map((item) => item.evaluation_id)).toEqual(["new", "b"]);
  });

  it("renders nothing when there is no blocked evaluation", () => {
    useSafetyStore.getState().applyEvaluations([safetyEvaluation()]);
    renderWithProviders(<SafetyBlockNotice />);
    expect(screen.queryByText(/Irrigation is currently blocked/)).not.toBeInTheDocument();
  });
});
