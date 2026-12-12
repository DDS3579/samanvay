import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { ViewSwitcher } from "@/components/layout/view-switcher";
import { useUiStore, viewFromSearch, writeViewToUrl } from "@/store/useUiStore";
import { renderWithProviders, resetUiStore } from "@/test/render";

describe("viewFromSearch", () => {
  it("defaults to Operator when no parameter is present", () => {
    expect(viewFromSearch("")).toBe("operator");
    expect(viewFromSearch("?foo=bar")).toBe("operator");
  });

  it("reads a valid view parameter", () => {
    expect(viewFromSearch("?view=presentation")).toBe("presentation");
    expect(viewFromSearch("?view=engineer")).toBe("engineer");
  });

  it("ignores an invalid view parameter instead of trusting it", () => {
    expect(viewFromSearch("?view=wall")).toBe("operator");
  });
});

describe("ViewSwitcher", () => {
  beforeEach(() => {
    resetUiStore();
    window.history.replaceState(null, "", "/");
  });

  it("starts on Operator", () => {
    renderWithProviders(<ViewSwitcher />);

    expect(useUiStore.getState().view).toBe("operator");
    expect(screen.getByRole("button", { name: "Operator" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("updates the store and the ?view= URL parameter", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    renderWithProviders(<ViewSwitcher />);

    await user.click(screen.getByRole("button", { name: "Engineer" }));

    expect(useUiStore.getState().view).toBe("engineer");
    expect(window.location.search).toBe("?view=engineer");

    await user.click(screen.getByRole("button", { name: "Presentation" }));

    expect(useUiStore.getState().view).toBe("presentation");
    expect(window.location.search).toBe("?view=presentation");
  });

  it("writes the view into the URL without adding a history entry", () => {
    window.history.replaceState(null, "", "/farms?x=1");
    const before = window.history.length;

    writeViewToUrl("operator");

    expect(window.location.search).toBe("?x=1&view=operator");
    expect(window.history.length).toBe(before);
  });
});
