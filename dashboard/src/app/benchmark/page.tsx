"use client";

import { BenchmarkView } from "@/components/benchmark/benchmark-view";
import { ConnectionBanner } from "@/components/overview/connection-banner";
import { useT } from "@/i18n";

export default function BenchmarkPage() {
  const { t } = useT();

  return (
    <section className="mx-auto flex w-full max-w-6xl flex-col gap-3">
      <h1 className="text-lg font-semibold tracking-tight">{t("benchmark.title")}</h1>
      <p className="text-xs text-muted-foreground">{t("benchmark.description")}</p>
      <ConnectionBanner />
      <BenchmarkView />
    </section>
  );
}
