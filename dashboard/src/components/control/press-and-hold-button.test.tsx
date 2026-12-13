import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PressAndHoldButton } from "@/components/control/press-and-hold-button";

const HOLD = 1200;

function setup(onComplete = vi.fn()) {
  render(
    <PressAndHoldButton
      label="Hold to turn on"
      holdingLabel="Keep holding…"
      ariaLabel="Hold to activate Farm A pump for 30 s"
      holdMs={HOLD}
      onComplete={onComplete}
    />,
  );

  return {
    onComplete,
    button: screen.getByRole("button", { name: /hold to activate farm a pump/i }),
  };
}

describe("PressAndHoldButton", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("completes only after the full hold time", () => {
    vi.useFakeTimers();
    const { onComplete, button } = setup();

    fireEvent.pointerDown(button);
    act(() => {
      vi.advanceTimersByTime(HOLD - 100);
    });
    expect(onComplete).not.toHaveBeenCalled();

    act(() => {
      vi.advanceTimersByTime(100);
    });
    expect(onComplete).toHaveBeenCalledTimes(1);
  });

  it("cancels on an early pointer release and resets progress", () => {
    vi.useFakeTimers();
    const { onComplete, button } = setup();

    fireEvent.pointerDown(button);
    act(() => {
      vi.advanceTimersByTime(500);
    });
    fireEvent.pointerUp(button);

    act(() => {
      vi.advanceTimersByTime(HOLD * 2);
    });

    expect(onComplete).not.toHaveBeenCalled();
    expect(button).toHaveAttribute("data-holding", "false");
  });

  it("cancels when the pointer leaves the button", () => {
    vi.useFakeTimers();
    const { onComplete, button } = setup();

    fireEvent.pointerDown(button);
    act(() => {
      vi.advanceTimersByTime(400);
    });
    fireEvent.pointerLeave(button);
    act(() => {
      vi.advanceTimersByTime(HOLD);
    });

    expect(onComplete).not.toHaveBeenCalled();
  });

  it("works with the keyboard: Space held for the hold time", () => {
    vi.useFakeTimers();
    const { onComplete, button } = setup();

    fireEvent.keyDown(button, { key: " " });
    act(() => {
      vi.advanceTimersByTime(HOLD);
    });

    expect(onComplete).toHaveBeenCalledTimes(1);
  });

  it("cancels on an early keyboard release", () => {
    vi.useFakeTimers();
    const { onComplete, button } = setup();

    fireEvent.keyDown(button, { key: "Enter" });
    act(() => {
      vi.advanceTimersByTime(300);
    });
    fireEvent.keyUp(button, { key: "Enter" });
    act(() => {
      vi.advanceTimersByTime(HOLD);
    });

    expect(onComplete).not.toHaveBeenCalled();
  });

  it("uses a static progress ring instead of the fill under reduced motion", () => {
    vi.useFakeTimers();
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

    const { onComplete, button } = setup();

    expect(screen.getByTestId("hold-ring")).toBeInTheDocument();
    expect(screen.queryByTestId("hold-fill")).toBeNull();
    expect(button).toHaveAttribute("data-reduced-motion", "true");

    fireEvent.pointerDown(button);
    act(() => {
      vi.advanceTimersByTime(HOLD);
    });

    expect(onComplete).toHaveBeenCalledTimes(1);
  });

  it("does nothing when disabled", () => {
    vi.useFakeTimers();
    const onComplete = vi.fn();
    render(
      <PressAndHoldButton
        label="Hold to turn on"
        holdingLabel="Keep holding…"
        ariaLabel="Hold to activate Farm A pump for 30 s"
        holdMs={HOLD}
        disabled
        disabledReason="Endpoint not available"
        onComplete={onComplete}
      />,
    );

    const button = screen.getByRole("button", { name: /hold to activate/i });
    expect(button).toBeDisabled();
    fireEvent.pointerDown(button);
    act(() => {
      vi.advanceTimersByTime(HOLD * 2);
    });
    expect(onComplete).not.toHaveBeenCalled();
    expect(screen.getByText("Endpoint not available")).toBeInTheDocument();
  });
});
