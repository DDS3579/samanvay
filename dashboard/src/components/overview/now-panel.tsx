"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT } from "@/i18n";

/**
 * NOW panel: the first element on Home.
 *
 * Decisions and commands are not implemented in this milestone. The backend
 * reports `intelligence.decision = { available: false, reason: "not_implemented" }`
 * and the contract carries no decision payload, so the only honest thing to
 * render is the waiting state. No summary, reason or next action is invented.
 */
export function NowPanel() {
  const { t } = useT();

  return (
    <Card data-slot="now-panel">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          {t("home.now.title")}
          <span className="inline-flex items-center gap-1.5 rounded-md border border-line bg-surface-muted px-2 py-0.5 text-xs font-medium text-muted-foreground">
            <span aria-hidden="true" className="size-1.5 rounded-full bg-status-neutral" />
            {t("home.now.unavailable")}
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        <p className="text-sm leading-relaxed text-ink-secondary">{t("home.now.unavailable_body")}</p>
        <dl className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted-foreground">
          <div className="flex items-center gap-1">
            <dt className="font-medium">{t("home.now.status")}:</dt>
            <dd>{t("home.now.unavailable")}</dd>
          </div>
        </dl>
      </CardContent>
    </Card>
  );
}
