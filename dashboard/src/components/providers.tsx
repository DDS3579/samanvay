"use client";

import { ThemeProvider } from "next-themes";

import { TooltipProvider } from "@/components/ui/tooltip";
import { I18nProvider } from "@/i18n";

export function AppProviders({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider
      attribute="class"
      defaultTheme="system"
      enableSystem
      disableTransitionOnChange
      storageKey="samanvay-theme"
    >
      <I18nProvider>
        <TooltipProvider delayDuration={200}>{children}</TooltipProvider>
      </I18nProvider>
    </ThemeProvider>
  );
}
