"use client";

import { useState } from "react";
import { Ban, CircleCheck, CircleDashed } from "lucide-react";

import { CommandStateMachine, LastConfirmedState } from "@/components/control/command-progress";
import { PressAndHoldButton } from "@/components/control/press-and-hold-button";
import { SafetyPreconditions, preconditionsFor } from "@/components/control/safety-preconditions";
import { Input } from "@/components/ui/input";
import { useNowSecondsRounded } from "@/components/ui/freshness";
import { useEntities } from "@/hooks/use-entities";
import { useT } from "@/i18n";
import {
  CAPABILITIES,
  DURATION_DEFAULT_S,
  DURATION_MAX_S,
  DURATION_MIN_S,
  isValidDuration,
  phaseFromAck,
  type PumpCommandPhase,
} from "@/lib/control";
import { cn } from "@/lib/utils";
import { useWorldStore } from "@/store/useWorldStore";

/**
 * Per-farm pump control.
 *
 * The backend has no command endpoint, so ON and OFF are disabled with the
 * reason. The press-and-hold control is still rendered and fully operable when
 * an endpoint exists, but it can never report success without a backend
 * acknowledgement.
 */
export function PumpControlPanel() {
  const { t } = useT();
  const { snapshot, pack, entities } = useEntities();
  const now = useNowSecondsRounded(1);
  const lastAck = useWorldStore((state) => state.lastAck);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [durationText, setDurationText] = useState(String(DURATION_DEFAULT_S));

  const activeIds = snapshot?.deployment.active_farm_ids ?? [];
  const reservedIds = snapshot?.deployment.reserved_farm_ids ?? [];
  const mode = snapshot?.mode ?? null;

  const selected =
    selectedId !== null && activeIds.includes(selectedId)
      ? (entities.find((entity) => entity.id === selectedId) ?? null)
      : null;

  const duration = Number.parseInt(durationText, 10);
  const durationValid = isValidDuration(duration);
  const commandAvailable = CAPABILITIES.pumpCommand.available;
  const disabledReason = commandAvailable ? null : t(CAPABILITIES.pumpCommand.reasonKey);

  const phase: PumpCommandPhase = selected
    ? lastAck[selected.id]
      ? phaseFromAck(lastAck[selected.id].state)
      : "idle"
    : "idle";

  const labelFor = (id: string) => {
    const key = pack.consumerLabelKeys[id];
    return key ? t(key) : id;
  };

  const actuatorLabel = t(pack.actuatorLabelKey);

  return (
    <div className="flex flex-col gap-4" data-slot="pump-control">
      <div className="flex flex-col gap-1">
        <h3 className="text-sm font-semibold">
          {t("control.pump.title", { actuator: actuatorLabel })}
        </h3>
        <p className="text-xs text-muted-foreground">
          {t("control.pump.description", { consumer: t(pack.consumerLabelKey) })}
        </p>
      </div>

      {activeIds.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          {t("control.pump.no_active", { consumer: t(pack.consumerLabelKey) })}
        </p>
      ) : (
        <>
          <fieldset className="flex flex-col gap-2">
            <legend className="text-xs font-medium text-muted-foreground">
              {t("control.pump.select", { consumer: t(pack.consumerLabelKey) })}
            </legend>
            <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label={t("control.pump.select", { consumer: t(pack.consumerLabelKey) })}>
              {activeIds.map((id) => {
                const checked = selectedId === id;
                return (
                  <label
                    key={id}
                    className={cn(
                      "inline-flex cursor-pointer items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-sm",
                      checked
                        ? "border-brand bg-brand-soft font-medium text-foreground"
                        : "border-line bg-surface-card text-ink-secondary hover:bg-surface-hover",
                    )}
                  >
                    <input
                      type="radio"
                      name="pump-farm"
                      value={id}
                      checked={checked}
                      onChange={() => setSelectedId(id)}
                      className="size-3.5 accent-[var(--brand)]"
                    />
                    <span>{labelFor(id)}</span>
                  </label>
                );
              })}

              {reservedIds.map((id) => (
                <span
                  key={id}
                  data-reserved="true"
                  aria-disabled="true"
                  title={t("control.pump.reserved_note")}
                  className="inline-flex cursor-not-allowed items-center gap-1.5 rounded-md border border-line bg-surface-disabled px-2.5 py-1.5 text-sm text-ink-disabled"
                >
                  <Ban aria-hidden="true" className="size-3.5" />
                  <span>
                    {labelFor(id)} — {t("control.pump.reserved_note")}
                  </span>
                </span>
              ))}
            </div>
          </fieldset>

          <div className="flex flex-col gap-1.5">
            <label htmlFor="pump-duration" className="text-xs font-medium text-muted-foreground">
              {t("control.pump.duration")}
            </label>
            <div className="flex items-center gap-2">
              <Input
                id="pump-duration"
                type="number"
                inputMode="numeric"
                min={DURATION_MIN_S}
                max={DURATION_MAX_S}
                step={1}
                value={durationText}
                onChange={(event) => setDurationText(event.target.value)}
                aria-invalid={durationValid ? undefined : "true"}
                aria-describedby="pump-duration-hint"
                className="w-28 font-mono tabular-nums"
              />
              {durationValid ? (
                <CircleCheck aria-hidden="true" className="size-4 text-status-healthy-ink" />
              ) : (
                <CircleDashed aria-hidden="true" className="size-4 text-status-warning-ink" />
              )}
            </div>
            <p id="pump-duration-hint" className="text-[11px] leading-relaxed text-muted-foreground">
              {durationValid
                ? t("control.pump.duration_hint", { min: DURATION_MIN_S, max: DURATION_MAX_S })
                : t("control.pump.duration_invalid", { min: DURATION_MIN_S, max: DURATION_MAX_S })}
            </p>
            <p className="text-[11px] text-muted-foreground">{t("control.pump.never_indefinite")}</p>
          </div>

          {selected ? (
            <SafetyPreconditions rows={preconditionsFor(selected, mode, now)} />
          ) : (
            <p className="text-xs text-muted-foreground">{t("control.pump.select_first")}</p>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <PressAndHoldButton
                label={t("control.pump.hold")}
                holdingLabel={t("control.pump.hold_active")}
                ariaLabel={
                  selected
                    ? t("control.pump.on_aria", {
                        consumer: labelFor(selected.id),
                        actuator: actuatorLabel,
                        seconds: durationValid ? duration : DURATION_DEFAULT_S,
                      })
                    : t("control.pump.on_aria_generic", {
                        actuator: actuatorLabel,
                        seconds: durationValid ? duration : DURATION_DEFAULT_S,
                      })
                }
                disabled={selected === null || !commandAvailable || !durationValid}
                disabledReason={disabledReason}
                onComplete={() => {
                  // No endpoint exists, so this can never run in this build.
                  // When one exists, the ack event moves the state machine.
                }}
              />
              <p className="text-[11px] text-muted-foreground">
                {t("control.pump.hold_note", { seconds: (1.2).toFixed(1) })}
              </p>
            </div>

            <div className="flex flex-col gap-1.5">
              <button
                type="button"
                data-testid="pump-off"
                data-command-phase={phase}
                disabled={selected === null || !commandAvailable}
                aria-describedby={disabledReason ? "pump-off-reason" : undefined}
                className={cn(
                  "h-12 w-full rounded-md border px-4 text-sm font-semibold",
                  "border-status-critical-border bg-status-critical-bg text-status-critical-ink",
                  "focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
                  "disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-disabled disabled:text-ink-disabled",
                )}
              >
                {t("control.pump.off")}
              </button>
              {disabledReason ? (
                <p id="pump-off-reason" className="text-[11px] leading-relaxed text-muted-foreground">
                  {disabledReason}
                </p>
              ) : null}
              <p className="text-[11px] text-muted-foreground">{t("control.pump.off_note")}</p>
            </div>
          </div>

          <CommandStateMachine phase={phase} />
          <LastConfirmedState phase={phase} />

          <p className="rounded-md border border-line bg-surface-muted/60 px-2.5 py-2 text-[11px] leading-relaxed text-muted-foreground">
            {t("control.pump.no_optimistic")}
          </p>
        </>
      )}
    </div>
  );
}
