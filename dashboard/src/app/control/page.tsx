"use client";

import { Power } from "lucide-react";

import { AutonomyPanel } from "@/components/control/autonomy-indicators";
import { CommandHistory } from "@/components/control/command-history";
import { ControlPanel } from "@/components/control/control-panel";
import { PumpControlPanel } from "@/components/control/pump-control-panel";
import { SafetyPanel } from "@/components/control/safety-panel";
import { SimulationPanel } from "@/components/control/simulation-panel";
import { ConnectionBanner } from "@/components/overview/connection-banner";
import { PreflightPanel } from "@/components/preflight/preflight-panel";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmergencyStop } from "@/components/ui/emergency-stop";
import { useT } from "@/i18n";
import { CAPABILITIES } from "@/lib/control";

export default function ControlCenterPage() {
  const { t } = useT();

  return (
    <section className="mx-auto flex w-full max-w-6xl flex-col gap-3">
      <h1 className="text-lg font-semibold tracking-tight">{t("control.title")}</h1>
      <ConnectionBanner />

      <ControlPanel />

      <Card data-slot="control-preflight">
        <CardHeader>
          <CardTitle className="text-sm">{t("control.preflight.title")}</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="mb-3 text-xs text-muted-foreground">{t("control.preflight.description")}</p>
          <PreflightPanel />
        </CardContent>
      </Card>

      <div className="grid gap-3 lg:grid-cols-2">
        <Card data-slot="control-autonomy">
          <CardHeader>
            <CardTitle className="text-sm">{t("control.autonomy.title")}</CardTitle>
          </CardHeader>
          <CardContent>
            <AutonomyPanel />
          </CardContent>
        </Card>

        <Card data-slot="control-emergency">
          <CardHeader>
            <CardTitle className="text-sm">{t("control.emergency.title")}</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <Power aria-hidden="true" className="size-4 text-status-critical" />
              <span className="text-xs text-muted-foreground">
                {t(CAPABILITIES.killSwitch.reasonKey)}
              </span>
              <EmergencyStop />
            </div>
            <p className="rounded-md border border-status-warning-border bg-status-warning-bg px-2.5 py-2 text-[11px] leading-relaxed text-status-warning-ink">
              {t("control.emergency.note")}
            </p>
            <p className="text-[11px] leading-relaxed text-muted-foreground">
              {t("emergency.reason")}
            </p>
          </CardContent>
        </Card>
      </div>

      <Card data-slot="control-pump">
        <CardHeader>
          <CardTitle className="text-sm">{t("control.pump.section")}</CardTitle>
        </CardHeader>
        <CardContent>
          <PumpControlPanel />
        </CardContent>
      </Card>

      <SafetyPanel />

      <SimulationPanel />

      <CommandHistory />
    </section>
  );
}
