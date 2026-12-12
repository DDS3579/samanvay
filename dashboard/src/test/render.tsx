import { render, type RenderOptions } from "@testing-library/react";
import { ThemeProvider } from "next-themes";

import { TooltipProvider } from "@/components/ui/tooltip";
import { I18nProvider } from "@/i18n";
import { DEFAULT_VIEW, useUiStore } from "@/store/useUiStore";

function Wrapper({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider
      attribute="class"
      defaultTheme="system"
      enableSystem
      storageKey="samanvay-theme"
    >
      <I18nProvider>
        <TooltipProvider>{children}</TooltipProvider>
      </I18nProvider>
    </ThemeProvider>
  );
}

export function renderWithProviders(
  ui: React.ReactElement,
  options?: Omit<RenderOptions, "wrapper">,
) {
  return render(ui, { wrapper: Wrapper, ...options });
}

export function resetUiStore() {
  useUiStore.setState({
    view: DEFAULT_VIEW,
    lang: "en",
    sidebarCollapsed: false,
    preferencesLoaded: false,
  });
}
