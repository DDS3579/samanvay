import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EXIT_HOLD_MS, ExitHold } from "@/components/presentation/exit-hold";
import { DEFAULT_VIEW, useUiStore } from "@/store/useUiStore";
import { renderWithProviders } from "@/test/render";

function setup() {
  renderWithProviders(<ExitHold />);
  return screen.getByRole("button", { name: /exit presentation \(hold 3 seconds\)/i });
}

describe("ExitHold", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    useUiStore.setState({ view: "presentation" });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("returns to the Operator View after a full 3 second hold", () => {
    const button = setup();

    fireEvent.pointerDown(button);
    act(() => {
      vi.advanceTimersByTime(EXIT_HOLD_MS - 100);
    });
    expect(useUiStore.getState().view).toBe("presentation");

    act(() => {
      vi.advanceTimersByTime(100);
    });

    expect(useUiStore.getState().view).toBe("operator");
    const url = new URL(window.location.href);
    expect(url.searchParams.get("view")).toBe("operator");
  });

  it("cancels with no side effect on an early release", () => {
    const button = setup();

    fireEvent.pointerDown(button);
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    fireEvent.pointerUp(button);

    act(() => {
      vi.advanceTimersByTime(EXIT_HOLD_MS * 2);
    });

    expect(useUiStore.getState().view).toBe("presentation");
    expect(button).toHaveAttribute("data-holding", "false");
  });

  it("works with the keyboard: Space held for 3 seconds", () => {
    const button = setup();

    fireEvent.keyDown(button, { key: " " });
    act(() => {
      vi.advanceTimersByTime(EXIT_HOLD_MS);
    });

    expect(useUiStore.getState().view).toBe("operator");
  });

  it("cancels on an early keyboard release", () => {
    const button = setup();

    fireEvent.keyDown(button, { key: "Enter" });
    act(() => {
      vi.advanceTimersByTime(1200);
    });
    fireEvent.keyUp(button, { key: "Enter" });
    act(() => {
      vi.advanceTimersByTime(EXIT_HOLD_MS * 2);
    });

    expect(useUiStore.getState().view).toBe("presentation");
  });

  it("keeps the same behaviour with reduced motion", () => {
    vi.spyOn(window, "matchMedia").mockImplementation(
      (query: string) =>
        ({
          matches: query.includes("prefers-reduced-motion"),
          media: query,
          onchange: null,
          addEventListener: () => {},
          removeEventListener: () => {},
          addListener: () => {},
          removeListener: () => {},
          dispatchEvent: () => false,
        }) as MediaQueryList,
    );

    const button = setup();
    expect(button).toHaveAttribute("data-reduced-motion", "true");

    fireEvent.pointerDown(button);
    act(() => {
      vi.advanceTimersByTime(EXIT_HOLD_MS);
    });

    expect(useUiStore.getState().view).toBe("operator");
  });

  it("does not exit on a simple tap", () => {
    const button = setup();

    fireEvent.pointerDown(button);
    fireEvent.pointerUp(button);
    act(() => {
      vi.advanceTimersByTime(EXIT_HOLD_MS * 2);
    });

    expect(useUiStore.getState().view).toBe("presentation");
  });
});

describe("Operator default", () => {
  it("keeps operator as the default view", () => {
    expect(DEFAULT_VIEW).toBe("operator");
  });
});
