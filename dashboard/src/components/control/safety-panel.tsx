"use client";

import { useState } from "react";
import { ChevronDown, ChevronRight, ShieldAlert, ShieldCheck } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/i18n";
import { alertTypeKey } from "@/lib/alerts";
import {
  dispatchOutcomeKey,
  formatSafetyClock,
  killSwitchKey,
  plainBlockedReason,
  ruleNameKey,
  ruleStatusKey,
  safetyOutcomeKey,
} from "@/lib/safety";
import type { SafetyEvaluation, SafetyRuleResult } from "@/lib/types";
import { openAlerts, selectAlerts, useAlertsStore } from "@/store/useAlertsStore";
import {
  isSafetyAlertType,
  selectSafetyError,
  selectSafetyEvaluations,
  selectSafetyPhase,
  selectSafetyStatus,
  useSafetyStore,
} from "@/store/useSafetyStore";

const RULE_ORDER = ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"];

export function orderedRules(evaluation: SafetyEvaluation): SafetyRuleResult[] {
  const map = new Map(evaluation.rule_results.map((rule) => [rule.rule_id, rule]));
  return RULE_ORDER.map((ruleId) => map.get(ruleId)).filter(
    (rule): rule is SafetyRuleResult => Boolean(rule),
  );
}

export function outcomeClass(outcome: string): string {
  if (outcome === "ALLOW") {
    return "border-status-healthy-border bg-status-healthy-bg text-status-healthy-ink";
  }
  if (outcome === "CLAMP") {
    return "border-status-warning-border bg-status-warning-bg text-status-warning-ink";
  }
  return "border-status-critical-border bg-status-critical-bg text-status-critical-ink";
}

export function RuleList({ evaluation }: { evaluation: SafetyEvaluation }) {
  const { t } = useT();
  const rules = orderedRules(evaluation);
  if (rules.length === 0) {
    return <p className="text-[11px] text-muted-foreground">{t("safety.no_rules")}</p>;
  }
  return (
    <div className="flex flex-col gap-1" data-slot="safety-rules">
      <p className="text-[10px] font-semibold text-muted-foreground">
        {t("safety.rules")}
      </p>
      <ul className="flex flex-col gap-1">
      {rules.map((rule) => (
        <li
          key={rule.rule_id}
          className="rounded border border-line bg-surface-muted/40 px-2 py-1 text-[11px]"
          data-rule-id={rule.rule_id}
          data-rule-status={rule.status}
        >
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono font-semibold">{rule.rule_id}</span>
            <span className="font-medium">{t(ruleNameKey(rule.rule_id))}</span>
            <span className="ml-auto font-semibold" data-rule-status-label={rule.status}>
              {t(ruleStatusKey(rule.status))}
            </span>
          </div>
          {rule.reason_codes.length > 0 ? (
            <p className="mt-0.5 text-muted-foreground">{rule.reason_codes.join(", ")}</p>
          ) : null}
          {rule.warnings.length > 0 ? (
            <p className="text-status-warning-ink">{rule.warnings.join(", ")}</p>
          ) : null}
          <details className="mt-0.5">
            <summary className="cursor-pointer text-[10px] text-muted-foreground">
              {t("safety.evidence")}
            </summary>
            <code className="mt-1 block break-all font-mono text-[10px] leading-relaxed text-muted-foreground">
              {JSON.stringify(rule.evidence)}
            </code>
          </details>
        </li>
      ))}
      </ul>
    </div>
  );
}

function EvaluationSummary({ evaluation }: { evaluation: SafetyEvaluation }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const Icon = open ? ChevronDown : ChevronRight;
  return (
    <li
      className="rounded-md border border-line bg-surface-muted/40 p-2"
      data-evaluation-id={evaluation.evaluation_id}
      data-outcome={evaluation.outcome}
    >
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="flex w-full flex-col gap-1 text-left"
      >
        <span className="flex flex-wrap items-center gap-2">
          <Icon aria-hidden="true" className="size-3.5 text-muted-foreground" />
          <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${outcomeClass(evaluation.outcome)}`}>
            {t(safetyOutcomeKey(evaluation.outcome))}
          </span>
          <span className="text-xs font-semibold">{evaluation.node_id}</span>
          <span className="rounded border border-line px-1.5 py-0.5 text-[10px] text-muted-foreground">
            {evaluation.command === "off" ? t("command.off") : t("command.on")}
          </span>
          <span className="ml-auto font-mono text-[10px] text-muted-foreground">
            {formatSafetyClock(evaluation.evaluated_at)}
          </span>
        </span>
        <span className="flex flex-wrap gap-x-3 gap-y-0.5 pl-5 text-[11px] text-muted-foreground">
          {evaluation.command_id ? (
            <span className="font-mono">{evaluation.command_id}</span>
          ) : null}
          <span>
            {t("safety.requested")}:{" "}
            <span className="tabular-nums">
              {evaluation.requested_duration_s === null
                ? t("command.none")
                : `${evaluation.requested_duration_s} s`}
            </span>
          </span>
          <span>
            {t("safety.approved")}:{" "}
            <span className="tabular-nums">
              {evaluation.approved_duration_s === null
                ? t("command.none")
                : `${evaluation.approved_duration_s} s`}
            </span>
          </span>
          {evaluation.failed_rule_ids.length > 0 ? (
            <span className="text-status-warning-ink">
              {t("safety.failed_rules")}: {evaluation.failed_rule_ids.join(", ")}
            </span>
          ) : null}
        </span>
        {evaluation.outcome === "BLOCK" ? (
          <span className="pl-5 text-[11px] text-muted-foreground">
            {t(plainBlockedReason(evaluation))}
          </span>
        ) : null}
      </button>
      {open ? (
        <div className="mt-2 flex flex-col gap-2 border-t border-line pt-2 pl-5">
          <div className="flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-muted-foreground">
            <span>
              {t("safety.dispatch")}: {t(dispatchOutcomeKey(evaluation.dispatch_outcome))}
            </span>
            <span>
              {t("safety.provenance")}: {evaluation.provenance}
            </span>
            <span>
              {t("safety.engine")}: {evaluation.safety_engine_version}
            </span>
          </div>
          {evaluation.warnings.length > 0 ? (
            <p className="text-[11px] text-status-warning-ink">
              {t("safety.warnings")}: {evaluation.warnings.join(", ")}
            </p>
          ) : null}
          {evaluation.reason_codes.length > 0 ? (
            <p className="text-[11px] text-muted-foreground">
              {t("safety.reasons")}: {evaluation.reason_codes.join(", ")}
            </p>
          ) : null}
          <RuleList evaluation={evaluation} />
        </div>
      ) : null}
    </li>
  );
}

/** Engineer safety view (S-14). Read-only: no override, no kill-switch UI. */
export function SafetyPanel() {
  const { t } = useT();
  const status = useSafetyStore(selectSafetyStatus);
  const evaluations = useSafetyStore(selectSafetyEvaluations);
  const phase = useSafetyStore(selectSafetyPhase);
  const error = useSafetyStore(selectSafetyError);
  const alerts = useAlertsStore(selectAlerts);
  const safetyAlerts = openAlerts(alerts).filter((alert) =>
    isSafetyAlertType(alert.type),
  );

  if (status === null) {
    return (
      <Card data-slot="safety-panel">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-sm">
            <ShieldCheck aria-hidden="true" className="size-4" />
            {t("safety.title")}
          </CardTitle>
        </CardHeader>
        <CardContent>
          {phase === "error" || error ? (
            <p className="text-xs text-status-warning-ink">{t("safety.error")}</p>
          ) : (
            <Skeleton className="h-24 w-full" />
          )}
        </CardContent>
      </Card>
    );
  }

  const config = status.configuration;
  const killSwitchState = status.kill_switch.state;

  return (
    <Card data-slot="safety-panel">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2 text-sm">
          <ShieldCheck aria-hidden="true" className="size-4" />
          {t("safety.title")}
          <span className="rounded-full border border-line bg-surface-muted px-2 py-0.5 text-[10px] font-semibold text-muted-foreground">
            {t("safety.badge")}
          </span>
          <span className="ml-auto text-[11px] font-normal text-muted-foreground">
            {status.available ? t("safety.available") : t("safety.unavailable")}
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <p className="flex items-start gap-2 rounded-md border border-status-warning-border bg-status-warning-bg px-2.5 py-2 text-[11px] leading-relaxed text-status-warning-ink">
          <ShieldAlert aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
          <span>{t("safety.no_physical")}</span>
        </p>

        <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px] sm:grid-cols-4">
          <span className="text-muted-foreground">{t("safety.total")}</span>
          <span className="tabular-nums">{status.counts.total}</span>
          <span className="text-muted-foreground">{t("safety.allow")}</span>
          <span className="tabular-nums text-status-healthy-ink">{status.counts.allow}</span>
          <span className="text-muted-foreground">{t("safety.clamp")}</span>
          <span className="tabular-nums text-status-warning-ink">{status.counts.clamp}</span>
          <span className="text-muted-foreground">{t("safety.block")}</span>
          <span className="tabular-nums text-status-critical-ink">{status.counts.block}</span>
        </div>

        <div className="grid gap-2 lg:grid-cols-2">
          <div className="flex flex-col gap-1 rounded-md border border-line p-2.5 text-[11px]">
            <p className="text-xs font-semibold">{t("safety.counts")}</p>
            <div className="grid grid-cols-2 gap-x-3 gap-y-0.5">
              <span className="text-muted-foreground">{t("safety.engine")}</span>
              <span className="font-mono">{status.safety_engine_version}</span>
              <span className="text-muted-foreground">{t("safety.pack")}</span>
              <span className="font-mono">{status.pack}</span>
              <span className="text-muted-foreground">{t("safety.pack_version")}</span>
              <span className="font-mono">{status.pack_version}</span>
              <span className="text-muted-foreground">{t("safety.provenance")}</span>
              <span>{status.provenance}</span>
              <span className="text-muted-foreground">{t("safety.config_valid")}</span>
              <span className={status.configuration_valid ? "text-status-healthy-ink" : "text-status-critical-ink"}>
                {status.configuration_valid ? t("safety.config_valid") : t("safety.config_invalid")}
              </span>
            </div>
            {status.configuration_errors.length > 0 ? (
              <p className="text-status-critical-ink">{status.configuration_errors.join(" ")}</p>
            ) : null}
          </div>

          <div className="flex flex-col gap-1 rounded-md border border-line p-2.5 text-[11px]">
            <p className="text-xs font-semibold">{t("safety.kill_switch")}</p>
            <p
              className={
                killSwitchState === "off"
                  ? "text-status-healthy-ink"
                  : "text-status-critical-ink"
              }
              data-kill-switch-state={killSwitchState}
            >
              {t(killSwitchKey(killSwitchState))}
            </p>
            <p className="text-muted-foreground">{t("safety.kill_switch_note")}</p>
          </div>
        </div>

        <div className="rounded-md border border-line p-2.5">
          <p className="mb-1.5 text-xs font-semibold">{t("safety.pack")}</p>
          <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]">
            <dt className="text-muted-foreground">{t("safety.min_level")}</dt>
            <dd className="tabular-nums">{config.min_level_pct}%</dd>
            <dt className="text-muted-foreground">{t("safety.max_runtime")}</dt>
            <dd className="tabular-nums">
              {config.max_command_duration_s} s ({t("safety.protocol_max")}:{" "}
              {config.protocol_max_duration_s} s)
            </dd>
            <dt className="text-muted-foreground">{t("safety.soak")}</dt>
            <dd className="tabular-nums">{config.soak_min} min</dd>
            <dt className="text-muted-foreground">{t("safety.max_concurrent")}</dt>
            <dd className="tabular-nums">{config.max_concurrent}</dd>
            <dt className="text-muted-foreground">{t("safety.saturation")}</dt>
            <dd className="tabular-nums">{config.saturation_pct}%</dd>
            <dt className="text-muted-foreground">{t("safety.actuator_limits")}</dt>
            <dd>
              {config.actuators.length === 0
                ? t("command.none")
                : config.actuators
                    .map((item) =>
                      t("safety.actuator_limit_value", {
                        node: item.node_id,
                        actuator: item.actuator_id,
                        seconds: item.max_on_s,
                      }),
                    )
                    .join("; ")}
            </dd>
          </dl>
        </div>

        <div className="flex flex-col gap-1.5">
          <p className="text-xs font-semibold">{t("safety.alert_recent")}</p>
          {safetyAlerts.length === 0 ? (
            <p className="text-[11px] text-muted-foreground">{t("safety.alert_none")}</p>
          ) : (
            <ul className="flex flex-col gap-1">
              {safetyAlerts.slice(0, 5).map((alert) => (
                <li
                  key={alert.id}
                  className="flex flex-wrap items-baseline gap-x-2 rounded border border-line bg-surface-muted/40 px-2 py-1 text-[11px]"
                >
                  <span className="font-medium">{t(alertTypeKey(alert.type))}</span>
                  <span className="text-muted-foreground">{alert.title}</span>
                  <span className="ml-auto text-[10px] uppercase text-muted-foreground">
                    {alert.severity}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="flex flex-col gap-1.5">
          <p className="text-xs font-semibold">{t("safety.recent")}</p>
          {evaluations.length === 0 ? (
            <p className="text-[11px] text-muted-foreground">{t("safety.recent_empty")}</p>
          ) : (
            <ul className="flex flex-col gap-2">
              {evaluations.slice(0, 10).map((evaluation) => (
                <EvaluationSummary key={evaluation.evaluation_id} evaluation={evaluation} />
              ))}
            </ul>
          )}
        </div>

        {error ? (
          <p className="text-[11px] text-status-warning-ink">{t("safety.error_stale")}</p>
        ) : null}
      </CardContent>
    </Card>
  );
}
