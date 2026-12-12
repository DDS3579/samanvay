"use client";

import { ConnectionBanner } from "@/components/overview/connection-banner";
import { AlertStrip } from "@/components/overview/alert-strip";
import { ConsumerCards } from "@/components/overview/consumer-cards";
import { NowPanel } from "@/components/overview/now-panel";
import { RecentActivity } from "@/components/overview/recent-activity";
import { ResourceOverview } from "@/components/overview/resource-overview";
import { useT } from "@/i18n";

export default function OverviewPage() {
  const { t } = useT();

  return (
    <section className="mx-auto flex w-full max-w-6xl flex-col gap-3">
      <NowPanel />
      <h1 className="text-lg font-semibold tracking-tight">{t("overview.title")}</h1>

      <ConnectionBanner />
      <ResourceOverview />
      <ConsumerCards />
      <AlertStrip />
      <RecentActivity />
    </section>
  );
}
