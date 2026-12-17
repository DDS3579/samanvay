"use client";

import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight, ShieldCheck } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/i18n";
import { fetchSafetyEvaluation } from "@/lib/api";
import { ackKey, commandTimeline, lifecycleKey, simulationOnly } from "@/lib/commands";
import { consumerLabelKey, packFor } from "@/lib/pack";
import {
  dispatchOutcomeKey,
  safetyOutcomeKey,
} from "@/lib/safety";
import type { CommandRecord, SafetyEvaluation } from "@/lib/types";
import { selectSafetyEvaluations, useSafetyStore } from "@/store/useSafetyStore";
import { RuleList, outcomeClass } from "@/components/control/safety-panel";
import {
  selectActuationStatus,
  selectCommands,
  selectCommandsPhase,
  useCommandsStore,
} from "@/store/useCommandsStore";
import { useWorldStore } from "@/store/useWorldStore";

function clock(ts: number | null): string {
  if (ts === null) {
    return "—";
  }
  return `${new Date(ts * 1000).toISOString().slice(11, 19)}Z`;
}

function NodeLabel({ nodeId }: { nodeId: string }) {
  const { t } = useT();
  const pack = packFor(useWorldStore((state) => state.snapshot?.active_pack ?? null));
  const key = consumerLabelKey(pack, nodeId);
  return <>{key ? t(key) : nodeId}</>;
}

function Timeline({ command }: { command: CommandRecord }) {
  const { t } = useT();
  const steps = commandTimeline(command);
  const terminal = !["CREATED", "SIMULATED_DISPATCHED", "RECEIVED", "STARTED"].includes(
    command.lifecycle_status,
  );
  return (
    <ol className="flex flex-col gap-1 border-t border-line pt-2 text-[11px]">
      {steps.map((step) => (
        <li key={step.key} className="flex items-center justify-between gap-3">
          <span className={step.done ? "text-foreground" : "text-ink-disabled"}>
            {t(lifecycleKey(step.key))}
          </span>
          <span className="font-mono tabular-nums text-muted-foreground">{clock(step.at)}</span>
        </li>
      ))}
      {terminal ? (
        <li className="flex items-center justify-between gap-3">
          <span className="font-medium text-status-warning-ink">
            {t(lifecycleKey(command.lifecycle_status))}
          </span>
          <span className="font-mono tabular-nums text-muted-foreground">
            {clock(command.completed_at ?? command.last_ack_at ?? command.last_dispatch_at)}
          </span>
        </li>
      ) : null}
      {command.failure_reason ? (
        <li className="text-status-warning-ink">
          {t("command.failure")}: {command.failure_reason}
        </li>
      ) : null}
    </ol>
  );
}

function CommandSafetyDetail({ command }: { command: CommandRecord }) {
  const { t } = useT();
  const evaluationId = command.safety_evaluation_id;
  const shared = useSafetyStore((state) =>
    evaluationId
      ? selectSafetyEvaluations(state).find((item) => item.evaluation_id === evaluationId)
      : undefined,
  );
  const [remote, setRemote] = useState<SafetyEvaluation | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!evaluationId || shared) {
      return;
    }
    const controller = new AbortController();
    fetchSafetyEvaluation(evaluationId, controller.signal)
      .then((evaluation) => {
        if (!controller.signal.aborted) {
          setRemote(evaluation);
          useSafetyStore.getState().applyEvaluation(evaluation);
          setFailed(false);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setFailed(true);
        }
      });
    return () => controller.abort();
  }, [evaluationId, shared]);

  const evaluation = shared ?? remote;
  const outcome = evaluation?.outcome ?? command.safety_outcome;

  return (
    <section
      className="mt-2 flex flex-col gap-1.5 border-t border-line pt-2 text-[11px]"
      data-slot="command-safety-detail"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold">{t("safety.detail_title")}</span>
        {outcome ? (
          <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${outcomeClass(outcome)}`}>
            {t(safetyOutcomeKey(outcome))}
          </span>
        ) : null}
        {command.safety_evaluation_id ? (
          <span className="ml-auto font-mono text-[10px] text-muted-foreground">
            {command.safety_evaluation_id}
          </span>
        ) : null}
      </div>
      {!evaluationId ? (
        <p className="text-muted-foreground">{t("safety.no_evaluation")}</p>
      ) : evaluation ? (
        <>
          <dl className="grid grid-cols-2 gap-x-3 gap-y-0.5">
            <dt className="text-muted-foreground">{t("safety.requested")}</dt>
            <dd className="tabular-nums">
              {evaluation.requested_duration_s === null
                ? t("command.none")
                : `${evaluation.requested_duration_s} s`}
            </dd>
            <dt className="text-muted-foreground">{t("safety.approved")}</dt>
            <dd className="tabular-nums">
              {evaluation.approved_duration_s === null
                ? t("command.none")
                : `${evaluation.approved_duration_s} s`}
            </dd>
            <dt className="text-muted-foreground">{t("safety.dispatch")}</dt>
            <dd>{t(dispatchOutcomeKey(evaluation.dispatch_outcome))}</dd>
            <dt className="text-muted-foreground">{t("safety.provenance")}</dt>
            <dd>
              {evaluation.provenance} · {t("safety.engine")} {evaluation.safety_engine_version}
            </dd>
            <dt className="text-muted-foreground">{t("safety.origin")}</dt>
            <dd>{evaluation.command_origin}</dd>
          </dl>
          {evaluation.warnings.length > 0 ? (
            <p className="text-status-warning-ink">
              {t("safety.warnings")}: {evaluation.warnings.join(", ")}
            </p>
          ) : null}
          {evaluation.reason_codes.length > 0 ? (
            <p className="text-muted-foreground">
              {t("safety.reasons")}: {evaluation.reason_codes.join(", ")}
            </p>
          ) : null}
          <RuleList evaluation={evaluation} />
          <details>
            <summary className="cursor-pointer text-[10px] text-muted-foreground">
              {t("safety.evidence")}
            </summary>
            <code className="mt-1 block break-all font-mono text-[10px] leading-relaxed text-muted-foreground">
              {JSON.stringify(evaluation.evidence_snapshot)}
            </code>
          </details>
          <p className="text-[10px] text-muted-foreground">{t("safety.no_physical")}</p>
        </>
      ) : (
        <p className="text-muted-foreground">
          {failed ? t("safety.error") : t("safety.loading")}
        </p>
      )}
    </section>
  );
}

function CommandRow({ command }: { command: CommandRecord }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const Icon = open ? ChevronDown : ChevronRight;

  return (
    <li className="rounded-md border border-line bg-surface-muted/40 p-2" data-command-id={command.cmd_id}>
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="flex w-full flex-col gap-1 text-left"
      >
        <span className="flex flex-wrap items-center gap-2">
          <Icon aria-hidden="true" className="size-3.5 text-muted-foreground" />
          <span className="font-mono text-[11px]">{command.cmd_id}</span>
          <span className="text-xs font-semibold">
            <NodeLabel nodeId={command.node_id} />
          </span>
          <span className="rounded border border-line px-1.5 py-0.5 text-[10px] text-muted-foreground">
            {command.command === "off" ? t("command.off") : t("command.on")}
          </span>
          {command.safety_outcome ? (
            <span
              className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${outcomeClass(command.safety_outcome)}`}
            >
              {t(safetyOutcomeKey(command.safety_outcome))}
            </span>
          ) : null}
          <span className="ml-auto text-[11px] font-medium">
            {t(lifecycleKey(command.lifecycle_status))}
          </span>
        </span>
        <span className="flex flex-wrap gap-x-4 gap-y-0.5 pl-5 text-[11px] text-muted-foreground">
          <span>
            {t("command.duration")}:{" "}
            <span className="tabular-nums">
              {command.duration_s === null ? t("command.none") : `${command.duration_s} s`}
            </span>
          </span>
          <span>
            {t("command.retry")}: <span className="tabular-nums">{command.retry_count}</span>
          </span>
          <span>
            {t("command.last_ack")}:{" "}
            {command.last_ack_state ? t(ackKey(command.last_ack_state)) : t("command.none")}
          </span>
          <span className="tabular-nums">{clock(command.created_at)}</span>
          {simulationOnly(command) ? (
            <span className="text-status-warning-ink">{t("command.simulation_badge")}</span>
          ) : null}
        </span>
      </button>
      {open ? (
        <div className="pl-5">
          <Timeline command={command} />
          <CommandSafetyDetail command={command} />
        </div>
      ) : null}
    </li>
  );
}

/** Read-only command history. Physical controls stay disabled. */
export function CommandHistory() {
  const { t } = useT();
  const commands = useCommandsStore(selectCommands);
  const phase = useCommandsStore(selectCommandsPhase);
  const status = useCommandsStore(selectActuationStatus);
  const error = useCommandsStore((state) => state.error);

  return (
    <Card data-slot="command-history">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <span>{t("command.title")}</span>
          <span className="rounded-md border border-line bg-surface-muted px-2 py-0.5 text-[10px] font-semibold tracking-wide text-status-warning-ink">
            {t("command.simulation_badge")}
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        <p className="flex items-start gap-2 rounded-md border border-line bg-surface-muted/60 px-2.5 py-2 text-[11px] leading-relaxed text-status-warning-ink">
          <ShieldCheck aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
          <span>{t("command.simulation_note")}</span>
        </p>

        {status ? (
          <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px] text-muted-foreground">
            <span>{t("command.transport")}</span>
            <span className="font-mono">{status.transport}</span>
            <span>{t("command.in_flight")}</span>
            <span className="tabular-nums">{status.in_flight}</span>
            <span>{t("command.ack_window")}</span>
            <span className="tabular-nums">{status.ack_window_s} s</span>
            <span>{t("command.grace")}</span>
            <span className="tabular-nums">{status.completion_grace_s} s</span>
          </div>
        ) : null}

        {phase === "error" && commands.length === 0 ? (
          <p className="text-xs text-status-warning-ink">{t("command.error")}</p>
        ) : phase === "loading" ? (
          <Skeleton className="h-20 w-full" />
        ) : commands.length === 0 ? (
          <p className="text-xs text-muted-foreground">{t("command.empty")}</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {commands.map((command) => (
              <CommandRow key={command.cmd_id} command={command} />
            ))}
          </ul>
        )}

        {error && commands.length > 0 ? (
          <p className="text-[11px] text-status-warning-ink">{t("command.error_stale")}</p>
        ) : null}
      </CardContent>
    </Card>
  );
}

/** Compact line for the Home page. Never presents a command as live hardware. */
export function CommandStatusStrip() {
  const { t } = useT();
  const commands = useCommandsStore(selectCommands);
  const status = useCommandsStore(selectActuationStatus);
  const latest = commands[0] ?? null;

  return (
    <Card data-slot="command-status">
      <CardContent className="flex flex-wrap items-center justify-between gap-2 pt-4 text-xs">
        <span className="font-medium">{t("command.status.title")}</span>
        <span className="text-muted-foreground">
          {t("command.status.in_flight")}:{" "}
          <span className="tabular-nums">{status?.in_flight ?? 0}</span>
        </span>
        <span className="text-muted-foreground">
          {latest ? (
            <>
              {t("command.status.last")}: {t(lifecycleKey(latest.lifecycle_status))} ({latest.cmd_id})
            </>
          ) : (
            t("command.status.none")
          )}
        </span>
        <span className="text-[10px] font-semibold text-status-warning-ink">
          {t("command.simulation_badge")}
        </span>
      </CardContent>
    </Card>
  );
}

/** Latest command for one farm, inside the entity drawer. */
export function CommandStatusForNode({ nodeId }: { nodeId: string }) {
  const { t } = useT();
  const commands = useCommandsStore(selectCommands);
  const latest = commands.find((item) => item.node_id === nodeId) ?? null;

  return (
    <section className="flex flex-col gap-1" data-slot="command-detail">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          {t("command.detail.title")}
        </h3>
        <span className="rounded border border-line bg-surface-muted px-1.5 py-0.5 text-[9px] font-semibold text-status-warning-ink">
          {t("command.simulation_badge")}
        </span>
      </div>
      {latest ? (
        <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]">
          <dt className="text-muted-foreground">{t("command.cmd_id")}</dt>
          <dd className="font-mono">{latest.cmd_id}</dd>
          <dt className="text-muted-foreground">{t("command.lifecycle")}</dt>
          <dd>{t(lifecycleKey(latest.lifecycle_status))}</dd>
          <dt className="text-muted-foreground">{t("command.duration")}</dt>
          <dd className="tabular-nums">
            {latest.duration_s === null ? t("command.none") : `${latest.duration_s} s`}
          </dd>
          <dt className="text-muted-foreground">{t("command.last_ack")}</dt>
          <dd>
            {latest.last_ack_state ? t(ackKey(latest.last_ack_state)) : t("command.none")}
          </dd>
        </dl>
      ) : (
        <p className="text-[11px] text-muted-foreground">{t("command.detail.none")}</p>
      )}
      <p className="text-[10px] text-muted-foreground">{t("command.simulation_note")}</p>
    </section>
  );
}
