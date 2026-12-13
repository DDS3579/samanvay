"use client";

import { ChartLine } from "lucide-react";

import { useT } from "@/i18n";

/**
 * Benchmark step.
 *
 * The backend exposes no benchmark or evidence field at all. There is no
 * chart, no percentage and no comparison, because any of those would be
 * invented.
 */
export function BenchmarkStep() {
  const { t } = useT();

  return (
    <div className="flex flex-col gap-6">
      <h2 className="text-2xl font-semibold tracking-tight">{t("presentation.benchmark.title")}</h2>

      <div
        data-benchmark-state="unavailable"
        className="rounded-md border border-dashed border-line bg-surface-muted/50 p-4"
      >
        <p className="flex items-center gap-2 text-sm font-semibold">
          <ChartLine aria-hidden="true" className="size-4 text-status-neutral-ink" />
          {t("presentation.benchmark.waiting_title")}
        </p>
        <p className="mt-1 text-sm leading-relaxed text-muted-foreground">
          {t("presentation.benchmark.waiting_body")}
        </p>
      </div>
    </div>
  );
}
