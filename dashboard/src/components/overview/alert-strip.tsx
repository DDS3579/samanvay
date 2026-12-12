"use client";

import { Alert } from "@/components/ui/alert";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT } from "@/i18n";

/**
 * Alert strip.
 *
 * The current backend exposes only alert-source availability, not active alert
 * data or a zero-count confirmation. CP2 therefore cannot claim an all-clear.
 */
export function AlertStrip() {
  const { t } = useT();
  return (
    <Card data-slot="alert-strip">
      <CardHeader>
        <CardTitle className="text-sm">{t("home.alerts.section")}</CardTitle>
      </CardHeader>
      <CardContent>
        <Alert
          severity="info"
          title={t("home.alerts.unavailable_title")}
          description={t("home.alerts.unavailable_body")}
          source={null}
        />
      </CardContent>
    </Card>
  );
}
