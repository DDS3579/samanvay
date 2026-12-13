"use client";

import { useEffect } from "react";

import { BottomNav } from "@/components/layout/bottom-nav";
import { PresentationFlow } from "@/components/presentation/presentation-flow";
import { useWorldData } from "@/hooks/use-world-data";
import { Sidebar } from "@/components/layout/sidebar";
import { TopBar } from "@/components/layout/top-bar";
import { useT } from "@/i18n";
import { useUiStore } from "@/store/useUiStore";

export function AppShell({ children }: { children: React.ReactNode }) {
  const { t } = useT();
  const view = useUiStore((state) => state.view);
  const syncFromUrl = useUiStore((state) => state.syncFromUrl);
  const restorePreferences = useUiStore((state) => state.restorePreferences);

  useWorldData();

  useEffect(() => {
    syncFromUrl();
    restorePreferences();
  }, [syncFromUrl, restorePreferences]);

  // Presentation is a dedicated guided experience: no sidebar, no bottom nav,
  // no operator top bar and no Emergency Stop control.
  if (view === "presentation") {
    return <PresentationFlow />;
  }

  return (
    <div className="flex min-h-dvh">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:border focus:border-line focus:bg-surface-card focus:px-3 focus:py-2 focus:text-sm focus:font-medium"
      >
        {t("a11y.skip_to_content")}
      </a>

      <Sidebar />

      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar />
        <main id="main-content" className="flex-1 px-3 pb-24 pt-4 sm:px-5 md:pb-8">
          {children}
        </main>
        <BottomNav />
      </div>
    </div>
  );
}
