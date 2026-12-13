import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { configure } from "@testing-library/dom";
import { afterEach, vi } from "vitest";
import { useAlertsStore } from "@/store/useAlertsStore";
import { useWorldStore } from "@/store/useWorldStore";

// Several suites run in parallel; allow slower async UI updates under load.
configure({ asyncUtilTimeout: 5000 });

afterEach(() => {
  cleanup();
  useWorldStore.getState().reset();
  useAlertsStore.getState().reset();
  window.localStorage.clear();
  document.documentElement.className = "";
  document.documentElement.removeAttribute("lang");
});

// jsdom has no matchMedia. next-themes needs it for the "system" option.
if (typeof window !== "undefined" && typeof window.matchMedia !== "function") {
  window.matchMedia = vi.fn((query: string) => {
    const listeners = new Set<(event: MediaQueryListEvent) => void>();
    const list: MediaQueryList = {
      matches: false,
      media: query,
      onchange: null,
      addEventListener: (_type: string, listener: EventListenerOrEventListenerObject) => {
        listeners.add(listener as (event: MediaQueryListEvent) => void);
      },
      removeEventListener: (_type: string, listener: EventListenerOrEventListenerObject) => {
        listeners.delete(listener as (event: MediaQueryListEvent) => void);
      },
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    } as MediaQueryList;
    return list;
  });
}

// Radix primitives observe their trigger size.
if (typeof globalThis.ResizeObserver === "undefined") {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  globalThis.ResizeObserver = ResizeObserverStub as unknown as typeof ResizeObserver;
}
