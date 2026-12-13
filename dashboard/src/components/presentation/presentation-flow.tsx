"use client";

import { AttractScreen } from "@/components/presentation/attract-screen";
import { BenchmarkStep } from "@/components/presentation/benchmark-step";
import { DecisionStep } from "@/components/presentation/decision-step";
import { ExitHold } from "@/components/presentation/exit-hold";
import { StatusStep } from "@/components/presentation/status-step";
import { StepNav } from "@/components/presentation/step-nav";
import { TryStep } from "@/components/presentation/try-step";
import { useT } from "@/i18n";
import { usePresentationStore } from "@/store/usePresentationStore";
import { useWorldStore } from "@/store/useWorldStore";
import { cn } from "@/lib/utils";

/**
 * Dedicated Presentation View: minimal chrome, guided story, no controls.
 * The Emergency Stop is deliberately absent here (see shared preamble).
 */
export function PresentationFlow() {
  const { t } = useT();
  const step = usePresentationStore((state) => state.step);
  const connection = useWorldStore((state) => state.connection);
  const health = useWorldStore((state) => state.health);

  const connectionTone =
    connection === "live"
      ? health === null
        ? "neutral"
        : health.mqtt.connected
          ? "ok"
          : "warning"
      : connection === "connecting" || connection === "reconnecting"
        ? "neutral"
        : "off";

  const connectionLabel =
    connectionTone === "ok"
      ? t("presentation.header.connected")
      : connectionTone === "warning"
        ? t("presentation.header.partly_connected")
        : connection === "connecting" || connection === "reconnecting"
          ? t("presentation.header.connecting")
          : t("presentation.header.not_connected");

  return (
    <div data-view="presentation" className="flex min-h-dvh flex-col bg-background">
      <a
        href="#presentation-content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:border focus:border-line focus:bg-surface-card focus:px-3 focus:py-2 focus:text-sm focus:font-medium"
      >
        {t("a11y.skip_to_content")}
      </a>

      <header className="flex items-center justify-between gap-3 px-4 py-3 sm:px-6">
        <span className="text-sm font-semibold tracking-tight">{t("app.name")}</span>
        <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
          <span
            aria-hidden="true"
            data-tone={connectionTone}
            className={cn(
              "size-2 rounded-full",
              connectionTone === "ok"
                ? "bg-status-healthy"
                : connectionTone === "warning"
                  ? "bg-status-warning"
                  : connectionTone === "off"
                    ? "bg-status-critical"
                    : "bg-status-neutral",
            )}
          />
          <span>{connectionLabel}</span>
        </span>
      </header>

      <main
        id="presentation-content"
        className="flex flex-1 items-center justify-center px-4 py-6 sm:px-6 sm:py-10"
      >
        <div className="flex w-full max-w-3xl flex-col gap-6">
          <div data-step={step} className="flex flex-col gap-6">
            {step === "attract" ? <AttractScreen /> : null}
            {step === "status" ? <StatusStep /> : null}
            {step === "decision" ? <DecisionStep /> : null}
            {step === "benchmark" ? <BenchmarkStep /> : null}
            {step === "try" ? <TryStep /> : null}
          </div>

          <StepNav />
        </div>
      </main>

      <div className="fixed bottom-3 right-3">
        <ExitHold />
      </div>
    </div>
  );
}
