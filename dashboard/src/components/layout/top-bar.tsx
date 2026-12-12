"use client";

import { CircleDashed, Gauge, Wifi, WifiOff } from "lucide-react";

import { EngineerDrawer } from "@/components/layout/engineer-drawer";
import { LanguageMenu } from "@/components/layout/language-menu";
import { NotificationButton } from "@/components/layout/notification-button";
import { ThemeMenu } from "@/components/layout/theme-menu";
import { ViewSwitcher } from "@/components/layout/view-switcher";
import { Button } from "@/components/ui/button";
import { EmergencyStop } from "@/components/ui/emergency-stop";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useT, type TranslationKey } from "@/i18n";
import { useUiStore } from "@/store/useUiStore";
import { useWorldStore } from "@/store/useWorldStore";
import { cn } from "@/lib/utils";

type LinkState = boolean | null;

/** Operating modes are AUTO / MANUAL / OBSERVE only. Anything else is Unknown. */
export function modeKey(mode: string | null | undefined): TranslationKey {
  if (mode === "observe") {
    return "mode.observe";
  }
  if (mode === "auto") {
    return "mode.auto";
  }
  if (mode === "manual") {
    return "mode.manual";
  }
  return "mode.unknown";
}

function ConnectivityChip({
  label,
  connected,
  unknownLabel,
  connectedLabel,
  disconnectedLabel,
  className,
}: {
  label: string;
  connected: LinkState;
  unknownLabel: string;
  connectedLabel: string;
  disconnectedLabel: string;
  className?: string;
}) {
  const Icon = connected === null ? CircleDashed : connected ? Wifi : WifiOff;
  const value = connected === null ? unknownLabel : connected ? connectedLabel : disconnectedLabel;

  return (
    <span
      data-connected={connected === null ? "unknown" : String(connected)}
      className={cn(
        "inline-flex items-center gap-1 rounded-md border border-line bg-surface-muted px-1.5 py-1 text-[11px] text-muted-foreground",
        className,
      )}
    >
      <Icon aria-hidden="true" className="size-3.5" />
      <span className="sr-only">{label}: </span>
      <span className="font-medium">{value}</span>
    </span>
  );
}

export function TopBar() {
  const { t } = useT();
  const health = useWorldStore((state) => state.health);
  const snapshot = useWorldStore((state) => state.snapshot);
  const view = useUiStore((state) => state.view);
  const toggleSidebar = useUiStore((state) => state.toggleSidebar);

  const mqttConnected = health?.mqtt.connected ?? snapshot?.mqtt.connected ?? null;
  const databaseConnected = health?.database.connected ?? snapshot?.database.connected ?? null;
  const activePack = snapshot?.active_pack ?? health?.active_pack ?? null;
  const mode = snapshot?.mode ?? health?.mode ?? null;

  const packLabel = activePack ?? t("topbar.pack_unknown");
  const modeLabel = mode ? t(modeKey(mode)) : t("topbar.mode_unknown");

  return (
    <header className="sticky top-0 z-30 border-b border-line bg-surface-card/95 backdrop-blur">
      <div className="flex flex-wrap items-center gap-2 px-3 py-2 sm:px-4">
        <span className="text-sm font-semibold tracking-tight md:hidden">{t("app.name")}</span>

        <ViewSwitcher />

        <div className="ml-auto flex items-center gap-1.5">
          <ConnectivityChip
            label={t("topbar.mqtt")}
            connected={mqttConnected}
            unknownLabel={t("topbar.unknown")}
            connectedLabel={t("topbar.connected")}
            disconnectedLabel={t("topbar.disconnected")}
            className="hidden lg:inline-flex"
          />
          <ConnectivityChip
            label={t("topbar.database")}
            connected={databaseConnected}
            unknownLabel={t("topbar.unknown")}
            connectedLabel={t("topbar.connected")}
            disconnectedLabel={t("topbar.disconnected")}
            className="hidden xl:inline-flex"
          />

          <span className="hidden items-center gap-1 rounded-md border border-line bg-surface-muted px-1.5 py-1 text-[11px] text-muted-foreground md:inline-flex">
            <Gauge aria-hidden="true" className="size-3.5" />
            <span className="sr-only">{t("topbar.pack")}: </span>
            <span className="font-mono font-medium">{packLabel}</span>
          </span>

          <Tooltip>
            <TooltipTrigger asChild>
              <span className="hidden items-center gap-1 rounded-md border border-line bg-surface-muted px-1.5 py-1 text-[11px] text-muted-foreground lg:inline-flex">
                <span className="sr-only">{t("topbar.mode")}: </span>
                <span className="font-medium">{modeLabel}</span>
              </span>
            </TooltipTrigger>
            <TooltipContent>{t("topbar.mode_note")}</TooltipContent>
          </Tooltip>

          <EngineerDrawer />
          <NotificationButton />
          <LanguageMenu />
          <ThemeMenu />

          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="size-9 md:hidden"
            onClick={toggleSidebar}
            aria-label={t("nav.expand")}
          >
            <CircleDashed aria-hidden="true" className="size-4" />
          </Button>

          <span className="mx-0.5 hidden h-6 w-px bg-line sm:block" aria-hidden="true" />
          <EmergencyStop />
        </div>
      </div>

      {view === "presentation" ? (
        <p className="sr-only">{t("emergency.presentation_note")}</p>
      ) : null}
    </header>
  );
}
