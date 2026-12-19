"use client";

import { AgentsView } from "@/components/agents/agents-view";
import { ConnectionBanner } from "@/components/overview/connection-banner";
import { useT } from "@/i18n";

export default function AgentsPage() {
  const { t } = useT();

  return (
    <section className="mx-auto flex w-full max-w-6xl flex-col gap-3">
      <h1 className="text-lg font-semibold tracking-tight">{t("agents.title")}</h1>
      <p className="text-xs text-muted-foreground">{t("agents.description")}</p>
      <ConnectionBanner />
      <AgentsView />
    </section>
  );
}
