"use client";

import { ConnectionBanner } from "@/components/overview/connection-banner";
import { PreflightPanel } from "@/components/preflight/preflight-panel";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT } from "@/i18n";

/**
 * Preflight has its own route so it can be reviewed and measured on its own.
 * The Control Center shows the same panel.
 */
export default function PreflightPage() {
  const { t } = useT();

  return (
    <section className="mx-auto flex w-full max-w-6xl flex-col gap-3">
      <h1 className="text-lg font-semibold tracking-tight">{t("control.preflight.title")}</h1>
      <ConnectionBanner />

      <Card data-slot="control-preflight">
        <CardHeader>
          <CardTitle className="text-sm">{t("control.preflight.title")}</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="mb-3 text-xs text-muted-foreground">{t("control.preflight.description")}</p>
          <PreflightPanel />
        </CardContent>
      </Card>
    </section>
  );
}
