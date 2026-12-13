"use client";

import { CircleCheck, CircleDashed, CircleSlash, OctagonX, TriangleExclamationPoint } from "lucide-react";

import { useT } from "@/i18n";
import { COMMAND_STEPS, isTerminalPhase, stepIndex, type PumpCommandPhase } from "@/lib/control";
import { cn } from "@/lib/utils";

const PHASE_KEYS = {
  idle: "command.state.idle",
  requested: "command.state.requested",
  sent: "command.state.sent",
  received: "command.state.received",
  started: "command.state.started",
  completed: "command.state.completed",
  rejected: "command.state.rejected",
  expired: "command.state.expired",
} as const;

interface CommandStateMachineProps {
  phase: PumpCommandPhase;
  className?: string;
}

/**
 * Renders Requested -> Sent -> Received -> Started -> Completed with the
 * current step marked. Rejected and Expired are shown as terminal states.
 *
 * The step list is a real state machine, not decoration: no step is marked as
 * reached without a matching backend acknowledgement.
 */
export function CommandStateMachine({ phase, className }: CommandStateMachineProps) {
  const { t } = useT();
  const currentIndex = stepIndex(phase);
  const terminal = isTerminalPhase(phase);

  return (
    <div className={cn("flex flex-col gap-2", className)}>
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">
          {t("control.pump.state_machine")}:
        </span>
        <span className="text-xs font-semibold" data-phase={phase}>
          {t(PHASE_KEYS[phase])}
        </span>
      </div>

      <ol className="flex flex-wrap items-center gap-x-2 gap-y-1">
        {COMMAND_STEPS.map((step, index) => {
          const reached = currentIndex >= index;
          const active = currentIndex === index;
          const Icon = reached ? CircleCheck : CircleDashed;
          return (
            <li
              key={step}
              data-step={step}
              data-reached={reached ? "true" : "false"}
              aria-current={active ? "step" : undefined}
              className={cn(
                "inline-flex items-center gap-1 text-[11px]",
                reached
                  ? "text-status-healthy-ink"
                  : "text-muted-foreground",
                active && "font-semibold",
              )}
            >
              <Icon aria-hidden="true" className="size-3.5" />
              <span>{t(PHASE_KEYS[step])}</span>
              {index < COMMAND_STEPS.length - 1 ? (
                <span aria-hidden="true" className="px-0.5 text-muted-foreground">
                  →
                </span>
              ) : null}
            </li>
          );
        })}
      </ol>

      {terminal ? (
        <p
          data-terminal={phase}
          className={cn(
            "inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-[11px] font-medium",
            phase === "completed"
              ? "border-status-healthy-border bg-status-healthy-bg text-status-healthy-ink"
              : phase === "expired"
                ? "border-status-warning-border bg-status-warning-bg text-status-warning-ink"
                : "border-status-critical-border bg-status-critical-bg text-status-critical-ink",
          )}
        >
          {phase === "completed" ? (
            <CircleCheck aria-hidden="true" className="size-3.5" />
          ) : phase === "expired" ? (
            <TriangleExclamationPoint aria-hidden="true" className="size-3.5" />
          ) : (
            <OctagonX aria-hidden="true" className="size-3.5" />
          )}
          {t("command.state.terminal", { state: t(PHASE_KEYS[phase]) })}
        </p>
      ) : null}
    </div>
  );
}

/** One-line summary of the newest backend-confirmed state for a node. */
export function LastConfirmedState({ phase }: { phase: PumpCommandPhase }) {
  const { t } = useT();

  if (phase === "idle") {
    return <p className="text-[11px] text-muted-foreground">{t("command.state.none")}</p>;
  }

  return (
    <p className="inline-flex items-center gap-1.5 text-[11px] text-muted-foreground">
      <CircleSlash aria-hidden="true" className="size-3.5" />
      {t("command.state.last_confirmed", { state: t(PHASE_KEYS[phase]) })}
    </p>
  );
}
