import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { EmptyState } from "@/components/ui/empty-state";
import { LoadingState } from "@/components/ui/loading-state";
import { renderWithProviders } from "@/test/render";

describe("EmptyState", () => {
  it("renders nothing when no source confirms the emptiness", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const { container } = render(<EmptyState title="Nothing here" body="No records." />);

    expect(container.firstChild).toBeNull();
    expect(screen.queryByText("Nothing here")).toBeNull();
    warn.mockRestore();
  });

  it("renders when a real source confirms it returned zero records", () => {
    render(<EmptyState title="No advice yet" body="The queue is empty." confirmedBy="GET /api/advice" />);

    expect(screen.getByText("No advice yet")).toBeInTheDocument();
  });

  it("is not used during loading: the loading state is separate", () => {
    const { container } = renderWithProviders(<LoadingState rows={2} />);

    expect(container.querySelector('[aria-busy="true"]')).not.toBeNull();
  });
});
