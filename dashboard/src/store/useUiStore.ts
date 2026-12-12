"use client";

import { create } from "zustand";

export type View = "presentation" | "operator" | "engineer";
export type Lang = "en" | "ne";

export const VIEWS: readonly View[] = ["presentation", "operator", "engineer"];
export const LANGS: readonly Lang[] = ["en", "ne"];

export const DEFAULT_VIEW: View = "operator";
export const LANG_STORAGE_KEY = "samanvay-lang";
export const SIDEBAR_STORAGE_KEY = "samanvay-sidebar-collapsed";

export function isView(value: unknown): value is View {
  return typeof value === "string" && (VIEWS as readonly string[]).includes(value);
}

export function isLang(value: unknown): value is Lang {
  return typeof value === "string" && (LANGS as readonly string[]).includes(value);
}

/** `?view=engineer` -> "engineer". No parameter means Operator. */
export function viewFromSearch(search: string): View {
  const params = new URLSearchParams(search);
  const requested = params.get("view");
  return isView(requested) ? requested : DEFAULT_VIEW;
}

export function writeViewToUrl(view: View) {
  if (typeof window === "undefined") {
    return;
  }
  const url = new URL(window.location.href);
  url.searchParams.set("view", view);
  window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
}

interface UiState {
  view: View;
  lang: Lang;
  sidebarCollapsed: boolean;
  preferencesLoaded: boolean;
  setView: (view: View) => void;
  setLang: (lang: Lang) => void;
  toggleSidebar: () => void;
  syncFromUrl: (search?: string) => void;
  restorePreferences: () => void;
}

export const useUiStore = create<UiState>((set) => ({
  view: DEFAULT_VIEW,
  lang: "en",
  sidebarCollapsed: false,
  preferencesLoaded: false,

  setView: (view) => {
    set({ view });
    writeViewToUrl(view);
  },

  setLang: (lang) => {
    set({ lang });
    if (typeof window !== "undefined") {
      window.localStorage.setItem(LANG_STORAGE_KEY, lang);
    }
  },

  toggleSidebar: () => {
    set((state) => {
      const sidebarCollapsed = !state.sidebarCollapsed;
      if (typeof window !== "undefined") {
        window.localStorage.setItem(SIDEBAR_STORAGE_KEY, String(sidebarCollapsed));
      }
      return { sidebarCollapsed };
    });
  },

  syncFromUrl: (search) => {
    const source = search ?? (typeof window === "undefined" ? "" : window.location.search);
    set({ view: viewFromSearch(source) });
  },

  restorePreferences: () => {
    if (typeof window === "undefined") {
      return;
    }
    const storedLang = window.localStorage.getItem(LANG_STORAGE_KEY);
    const storedSidebar = window.localStorage.getItem(SIDEBAR_STORAGE_KEY);
    set({
      lang: isLang(storedLang) ? storedLang : "en",
      sidebarCollapsed: storedSidebar === "true",
      preferencesLoaded: true,
    });
  },
}));
