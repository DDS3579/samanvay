"use client";

import { useEffect, useMemo, useState } from "react";
import {
  CircleAlert,
  Network,
  Play,
  RefreshCw,
  ShieldCheck,
  Workflow,
} from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT, type Translate } from "@/i18n";
import { cn } from "@/lib/utils";
import type {
  AgentDecisionRecord,
  AgentNodeResult,
  AgentProposalRecord,
} from "@/lib/types";
import { useAgentsStore } from "@/store/useAgentsStore";

const FALLBACK_NODE_ORDER = [
  "observe",
  "forecast",
  "irrigation_agent",
  "climate_agent",
  "crop_agent",
  "soil_agent",
  "arbiter",
  "safety",
  "act",
  "explain",
  "log",
];

function formatTime(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return "—";
  }
  try {
    return new Date(value * 1000).toLocaleString();
  } catch {
    return String(value);
  }
}

function formatDuration(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return "—";
  }
  return `${value.toFixed(2)} ms`;
}

function compactJson(value: unknown): string {
  if (value === null || value === undefined) {
    return "—";
  }
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

function prettyJson(value: unknown): string {
  if (value === null || value === undefined) {
    return "—";
  }
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function valueText(value: unknown): string {
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  if (Array.isArray(value)) {
    return value.length > 0 ? value.map((item) => String(item)).join(", ") : "—";
  }
  if (typeof value === "object") {
    return compactJson(value);
  }
  return String(value);
}

function nodeStatusKey(status: string | null | undefined): string {
  switch (status) {
    case "running":
      return "agents.node.active";
    case "ok":
      return "agents.node.ok";
    case "unavailable":
    case "skipped":
      return "agents.node.unavailable";
    case "error":
      return "agents.node.error";
    default:
      return "agents.node.pending";
  }
}

function nodeOutputSlice(node: string, decision: AgentDecisionRecord | null): Record<string, unknown> {
  if (!decision) {
    return {};
  }
  const proposals = decision.proposals ?? [];
  switch (node) {
    case "observe":
      return {
        observed_at: decision.observed_at,
        snapshot_ref: decision.snapshot_ref,
        mode: decision.mode,
        provenance: decision.provenance,
        resource: decision.resource,
        policy: decision.policy,
        world: decision.world,
      };
    case "forecast":
      return { forecast: decision.forecast };
    case "irrigation_agent":
      return {
        urgency: decision.urgency,
        proposals: proposals.filter((item) => item.agent === "irrigation"),
      };
    case "climate_agent":
      return { proposals: proposals.filter((item) => item.agent === "climate") };
    case "crop_agent":
      return { proposals: proposals.filter((item) => item.agent === "crop") };
    case "soil_agent":
      return { proposals: proposals.filter((item) => item.agent === "soil") };
    case "arbiter":
      return { plan: decision.plan, policy: decision.policy, resource: decision.resource };
    case "safety":
      return { safety: decision.safety };
    case "act":
      return { commands: decision.commands };
    case "explain":
      return { explanation: decision.explanation, advice: decision.advice };
    case "log":
      return {
        cycle_id: decision.cycle_id,
        status: decision.status,
        duration_ms: decision.duration_ms,
        errors: decision.errors,
      };
    default:
      return {};
  }
}

function StatusBadge({
  children,
  tone = "neutral",
}: {
  children: React.ReactNode;
  tone?: "neutral" | "good" | "warn" | "danger" | "info";
}) {
  const toneClass =
    tone === "good"
      ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
      : tone === "warn"
        ? "border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300"
        : tone === "danger"
          ? "border-red-500/40 bg-red-500/10 text-red-700 dark:text-red-300"
          : tone === "info"
            ? "border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300"
            : "border-line bg-muted text-muted-foreground";
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide",
        toneClass,
      )}
    >
      {children}
    </span>
  );
}

function proposalTone(status: string): "good" | "warn" | "danger" | "info" | "neutral" {
  if (status === "valid") return "info";
  if (status === "unavailable") return "warn";
  if (status === "rejected" || status === "error") return "danger";
  return "neutral";
}

function nodeTone(status: string | null | undefined): "good" | "warn" | "danger" | "info" | "neutral" {
  if (status === "ok") return "good";
  if (status === "running") return "info";
  if (status === "unavailable" || status === "skipped") return "warn";
  if (status === "error") return "danger";
  return "neutral";
}

function ProposalCard({ proposal, t }: { proposal: AgentProposalRecord; t: Translate }) {
  return (
    <div className="rounded-md border border-line p-3" data-testid={`proposal-${proposal.agent}-${proposal.target_id}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm font-medium">
          {proposal.agent} → {proposal.target_type}:{proposal.target_id}
        </div>
        <StatusBadge tone={proposalTone(proposal.status)}>{proposal.status}</StatusBadge>
      </div>
      <dl className="mt-2 grid grid-cols-1 gap-1 text-xs sm:grid-cols-2">
        <div>
          <dt className="text-muted-foreground">{t("agents.proposals.type")}</dt>
          <dd>{proposal.proposal_type}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">{t("agents.proposals.evidence")}</dt>
          <dd>{proposal.evidence_quality}</dd>
        </div>
        <div className="sm:col-span-2">
          <dt className="text-muted-foreground">{t("agents.proposals.values")}</dt>
          <dd className="font-mono text-[11px] break-all">{compactJson(proposal.proposed_values)}</dd>
        </div>
        <div className="sm:col-span-2">
          <dt className="text-muted-foreground">{t("agents.proposals.reasons")}</dt>
          <dd className="flex flex-wrap gap-1 pt-0.5">
            {(proposal.reason_codes ?? []).length > 0
              ? proposal.reason_codes.map((code) => (
                  <span key={code} className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px]">
                    {code}
                  </span>
                ))
              : "—"}
          </dd>
        </div>
      </dl>
      <div className="mt-2 rounded bg-muted/40 px-2 py-1 text-[10px] text-muted-foreground">
        {t("agents.badge.proposal_only")}
      </div>
      <details className="mt-2 text-xs">
        <summary className="cursor-pointer text-muted-foreground">
          {t("agents.proposals.evidence_detail")}
        </summary>
        <div className="mt-2 grid grid-cols-1 gap-2">
          <div>
            <div className="font-medium">{t("agents.proposals.evidence_detail")}</div>
            <pre className="mt-1 max-h-48 overflow-auto rounded bg-muted/50 p-2 text-[10px]">
              {prettyJson(proposal.evidence)}
            </pre>
          </div>
          <div>
            <div className="font-medium">{t("agents.proposals.forecast_refs")}</div>
            <pre className="mt-1 max-h-40 overflow-auto rounded bg-muted/50 p-2 text-[10px]">
              {prettyJson(proposal.forecast_refs)}
            </pre>
          </div>
          {(proposal.validation_errors ?? []).length > 0 ? (
            <div>
              <div className="font-medium">{t("agents.proposals.validation_errors")}</div>
              <ul className="list-disc pl-4 text-red-600 dark:text-red-300">
                {proposal.validation_errors.map((message, index) => (
                  <li key={`${message}-${index}`}>{message}</li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      </details>
    </div>
  );
}

function climateInsightTypeLabel(type: string, t: Translate): string {
  switch (type) {
    case "rainfall_opportunity":
      return t("agents.climate_insights.type.rainfall_opportunity");
    case "low_rainfall_outlook":
      return t("agents.climate_insights.type.low_rainfall_outlook");
    case "heat_water_demand":
      return t("agents.climate_insights.type.heat_water_demand");
    case "temperature_trend":
      return t("agents.climate_insights.type.temperature_trend");
    case "weather_uncertain":
      return t("agents.climate_insights.type.weather_uncertain");
    default:
      return type;
  }
}

function insightSeverity(proposal: AgentProposalRecord): string {
  const evidence = proposal.evidence as Record<string, unknown> | undefined;
  const insights = evidence?.insights;
  if (Array.isArray(insights) && insights.length > 0 && typeof insights[0] === "object" && insights[0] !== null) {
    const severity = (insights[0] as Record<string, unknown>).severity;
    if (typeof severity === "string" && severity) {
      return severity;
    }
  }
  return proposal.status === "unavailable" ? "unavailable" : "—";
}

function WeatherEvidenceBlock({ proposal, t }: { proposal: AgentProposalRecord; t: Translate }) {
  const evidence = proposal.evidence as Record<string, unknown> | undefined;
  const weatherEvidence = evidence?.weather_evidence;
  const insights = evidence?.insights;
  const freshness = evidence?.freshness;
  return (
    <div className="mt-2 space-y-1 text-[11px] text-muted-foreground">
      <div>
        <span className="font-medium">{t("agents.climate_insights.evidence")}: </span>
        {weatherEvidence !== undefined ? compactJson(weatherEvidence) : "—"}
      </div>
      <div>
        <span className="font-medium">{t("agents.climate_insights.source")}: </span>
        {valueText(evidence?.source)} · {valueText(evidence?.provenance)} · {
          evidence?.simulated === true ? t("agents.climate_insights.simulated") : valueText(evidence?.simulated)
        }
      </div>
      <div>
        <span className="font-medium">{t("agents.climate_insights.freshness")}: </span>
        {freshness !== undefined ? compactJson(freshness) : "—"}
      </div>
      {Array.isArray(insights) && insights.length > 0 ? (
        <div>
          <span className="font-medium">{t("agents.climate_insights.insight")}: </span>
          {compactJson(insights[0])}
        </div>
      ) : null}
    </div>
  );
}

function ClimateInsightsCard({ proposals, t }: { proposals: AgentProposalRecord[]; t: Translate }) {
  const items = proposals.filter(
    (item) => item.agent === "climate" && item.proposal_type !== "climate_observation",
  );
  return (
    <Card data-testid="climate-insights-card">
      <CardHeader>
        <CardTitle className="text-sm">{t("agents.climate_insights.title")}</CardTitle>
        <p className="text-xs text-muted-foreground">{t("agents.climate_insights.note")}</p>
      </CardHeader>
      <CardContent className="flex flex-col gap-2 text-xs">
        {items.length === 0 ? (
          <div className="text-muted-foreground">{t("agents.climate_insights.none")}</div>
        ) : (
          items.map((proposal, index) => (
            <article
              key={`${proposal.proposal_type}-${proposal.target_id}-${index}`}
              data-testid={`climate-insight-${proposal.proposal_type}-${proposal.target_id}`}
              className="rounded-md border border-line p-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className={`rounded border px-1.5 py-0.5 text-[10px] font-medium uppercase ${proposal.status === "unavailable" ? "border-muted-foreground/30 bg-muted text-muted-foreground" : "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300"}`}>
                    {insightSeverity(proposal)}
                  </span>
                  <span className="font-medium">{climateInsightTypeLabel(proposal.proposal_type, t)}</span>
                </div>
                <span className="text-[11px] text-muted-foreground">
                  {t("agents.climate_insights.affected")}: {proposal.target_type === "farm" ? `${t("agents.climate_insights.farm")} ${proposal.target_id}` : t("agents.climate_insights.system")}
                </span>
              </div>
              <p className="mt-2" data-testid="climate-insight-recommendation">
                {proposal.recommendation ?? t("agents.value.unavailable")}
              </p>
              <WeatherEvidenceBlock proposal={proposal} t={t} />
              <div className="mt-2 flex flex-wrap items-center gap-2 text-[10px] text-muted-foreground">
                <StatusBadge tone={proposalTone(proposal.status)}>{proposal.status}</StatusBadge>
                <span>{t("agents.climate_insights.evidence_quality")}: {proposal.evidence_quality}</span>
                <span>{t("agents.badge.proposal_only")}</span>
              </div>
            </article>
          ))
        )}
      </CardContent>
    </Card>
  );
}

export function AgentsView() {
  const { t } = useT();
  const phase = useAgentsStore((state) => state.phase);
  const status = useAgentsStore((state) => state.status);
  const decisions = useAgentsStore((state) => state.decisions);
  const total = useAgentsStore((state) => state.total);
  const selected = useAgentsStore((state) => state.selected);
  const selectedLoading = useAgentsStore((state) => state.selectedLoading);
  const live = useAgentsStore((state) => state.live);
  const running = useAgentsStore((state) => state.running);
  const error = useAgentsStore((state) => state.error);
  const actionError = useAgentsStore((state) => state.actionError);
  const load = useAgentsStore((state) => state.load);
  const loadDecision = useAgentsStore((state) => state.loadDecision);
  const run = useAgentsStore((state) => state.run);

  const [openNode, setOpenNode] = useState<string | null>(null);

  useEffect(() => {
    if (phase === "idle") {
      void load();
    }
  }, [phase, load]);

  const nodes = status?.nodes ?? FALLBACK_NODE_ORDER;
  const execution = status?.execution ?? { status: "idle", active_cycle_id: null, active_node: null };
  const activeNode = live?.active_node ?? execution.active_node ?? null;
  const activeCycleId = live?.cycle_id ?? execution.active_cycle_id ?? selected?.cycle_id ?? null;
  const isRunning = execution.status === "running" || live !== null || running;

  const resultsByNode = useMemo(() => {
    const map = new Map<string, AgentNodeResult>();
    for (const result of selected?.node_results ?? []) {
      if (result && typeof result.node === "string") {
        map.set(result.node, result);
      }
      }
    for (const item of live?.node_results ?? []) {
      const result = item as unknown as AgentNodeResult;
      if (result && typeof result.node === "string") {
        map.set(result.node, result);
      }
    }
    return map;
  }, [selected, live]);

  const proposals = selected?.proposals ?? [];
  const validProposals = proposals.filter((item) => item.status === "valid");
  const unavailableProposals = proposals.filter((item) => item.status !== "valid");
  const failedNodes = (selected?.node_results ?? []).filter((item) => item.status === "error");
  const plan = selected?.plan ?? null;
  const planSummary = plan?.summary ?? {};
  const planConsumers = plan?.consumers ?? [];
  const safety = selected?.safety ?? null;
  const commands = selected?.commands ?? [];
  const explanation = selected?.explanation ?? null;
  const errors = selected?.errors ?? [];

  const chosenNode = openNode ?? activeNode ?? nodes[0] ?? "observe";
  const chosenResult = resultsByNode.get(chosenNode);
  const chosenSlice = nodeOutputSlice(chosenNode, selected);

  if (phase === "error" && status === null) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-sm">
            <CircleAlert className="h-4 w-4" />
            {t("agents.error")}
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-2 text-xs text-muted-foreground">
          <p>{error ?? t("agents.error_hint")}</p>
          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex w-fit items-center gap-1 rounded-md border border-line px-2 py-1 text-xs"
          >
            <RefreshCw className="h-3 w-3" /> {t("agents.refresh")}
          </button>
        </CardContent>
      </Card>
    );
  }

  if (phase === "loading" && status === null) {
    return (
      <Card>
        <CardContent className="p-4 text-xs text-muted-foreground">{t("agents.loading")}</CardContent>
      </Card>
    );
  }

  return (
    <div className="flex flex-col gap-3" data-testid="agents-view">
      {/* Graph status and execution */}
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2 text-sm">
              <Network className="h-4 w-4" /> {t("agents.execution")}
            </CardTitle>
            <p className="mt-1 text-xs text-muted-foreground">{t("agents.isolation_note")}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void run()}
              disabled={running || isRunning}
              className="inline-flex items-center gap-1 rounded-md border border-line bg-surface-card px-2 py-1 text-xs font-medium disabled:opacity-50"
            >
              <Play className="h-3 w-3" />
              {running ? t("agents.running") : t("agents.run")}
            </button>
            <button
              type="button"
              onClick={() => void load()}
              className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-1 text-xs"
            >
              <RefreshCw className="h-3 w-3" /> {t("agents.refresh")}
            </button>
          </div>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
            <div>
              <div className="text-muted-foreground">{t("agents.engine")}</div>
              <div className="font-medium">{status?.engine ?? "—"}</div>
            </div>
            <div>
              <div className="text-muted-foreground">{t("agents.graph_version")}</div>
              <div className="font-medium">{status?.graph_version ?? "—"}</div>
            </div>
            <div>
              <div className="text-muted-foreground">{t("agents.state_schema")}</div>
              <div className="font-medium">{status?.state_schema ?? "—"}</div>
            </div>
            <div>
              <div className="text-muted-foreground">{t("agents.execution_status")}</div>
              <div className="flex items-center gap-1 font-medium">
                <StatusBadge tone={isRunning ? "info" : "neutral"}>
                  {isRunning ? t("agents.execution_running") : t("agents.execution_idle")}
                </StatusBadge>
              </div>
            </div>
            <div>
              <div className="text-muted-foreground">{t("agents.active_node")}</div>
              <div className="font-mono font-medium">{activeNode ?? "—"}</div>
            </div>
            <div className="sm:col-span-3">
              <div className="text-muted-foreground">{t("agents.active_cycle")}</div>
              <div className="font-mono font-medium break-all">{activeCycleId ?? "—"}</div>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
            <span className="inline-flex items-center gap-1 rounded-full border border-line px-2 py-0.5">
              <ShieldCheck className="h-3 w-3" /> {t("agents.llm_disabled")}
            </span>
            <span>{t("agents.isolation")}: {compactJson(status?.isolation)}</span>
            {error ? <span className="text-amber-600">{error}</span> : null}
            {actionError ? <span className="text-red-600">{actionError}</span> : null}
          </div>

          <div>
            <div className="mb-1 flex items-center gap-2 text-xs font-medium">
              <Workflow className="h-3.5 w-3.5" /> {t("agents.nodes")}
            </div>
            <p className="mb-2 text-[11px] text-muted-foreground">{t("agents.node_legend")}</p>
            <div className="flex flex-wrap gap-1.5">
              {nodes.map((node) => {
                const result = resultsByNode.get(node);
                const nodeStatus = result?.status ?? (activeNode === node ? "running" : null);
                const isActive = activeNode === node || chosenNode === node;
                return (
                  <button
                    key={node}
                    type="button"
                    onClick={() => setOpenNode(node)}
                    data-testid={`node-${node}`}
                    className={cn(
                      "flex flex-col items-start gap-1 rounded-md border px-2 py-1.5 text-left text-[11px] transition-colors",
                      isActive ? "border-brand bg-brand/5" : "border-line hover:bg-muted/50",
                    )}
                  >
                    <span className="font-mono font-medium">{node}</span>
                    <StatusBadge tone={nodeTone(nodeStatus)}>
                      {t(nodeStatusKey(nodeStatus) as Parameters<Translate>[0])}
                    </StatusBadge>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="rounded-md border border-line p-3" data-testid="node-detail">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-semibold">
                {t("agents.node.details")}: <span className="font-mono">{chosenNode}</span>
              </div>
              <div className="text-[11px] text-muted-foreground">
                {t("agents.node.duration")}: {formatDuration(chosenResult?.duration_ms)}
              </div>
            </div>
            {chosenResult ? (
              <div className="mt-2 grid grid-cols-1 gap-2 text-xs">
                <div>
                  <div className="text-muted-foreground">{t("agents.node.result")}</div>
                  <div className="mt-1 flex flex-wrap items-center gap-2">
                    <StatusBadge tone={nodeTone(chosenResult.status)}>{chosenResult.status}</StatusBadge>
                    {chosenResult.error ? (
                      <span className="text-red-600 dark:text-red-300">{chosenResult.error}</span>
                    ) : null}
                  </div>
                </div>
                <div>
                  <div className="text-muted-foreground">{t("agents.node.summary")}</div>
                  <pre className="mt-1 max-h-48 overflow-auto rounded bg-muted/50 p-2 text-[10px]">
                    {prettyJson(chosenResult.summary)}
                  </pre>
                </div>
              </div>
            ) : (
              <p className="mt-2 text-xs text-muted-foreground">
                {t(nodeStatusKey(activeNode === chosenNode ? "running" : null) as Parameters<Translate>[0])}
              </p>
            )}
            <details className="mt-2 text-xs">
              <summary className="cursor-pointer text-muted-foreground">
                {t("agents.node.input_state")}
              </summary>
              <pre className="mt-1 max-h-72 overflow-auto rounded bg-muted/50 p-2 text-[10px]">
                {prettyJson(chosenSlice)}
              </pre>
            </details>
          </div>
        </CardContent>
      </Card>

      {selected === null ? (
        <Card>
          <CardHeader>
            <CardTitle className="text-sm">{t("agents.empty_title")}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {t("agents.empty_body")}
            {selectedLoading ? <span className="ml-1">{t("agents.history.loading")}</span> : null}
          </CardContent>
        </Card>
      ) : (
        <>
          {/* Cycle summary */}
          <Card>
            <CardHeader>
              <CardTitle className="text-sm">
                {t("agents.cycle.title")}: <span className="font-mono">{selected.cycle_id}</span>
              </CardTitle>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                <div>
                  <div className="text-muted-foreground">{t("agents.cycle.status")}</div>
                  <div className="font-medium">{selected.status}</div>
                </div>
                <div>
                  <div className="text-muted-foreground">{t("agents.cycle.mode")}</div>
                  <div className="font-medium">{valueText(selected.mode)}</div>
                </div>
                <div>
                  <div className="text-muted-foreground">{t("agents.cycle.provenance")}</div>
                  <div className="font-medium">{valueText(selected.provenance)}</div>
                </div>
                <div>
                  <div className="text-muted-foreground">{t("agents.cycle.trigger")}</div>
                  <div className="font-medium">{valueText(selected.trigger)}</div>
                </div>
                <div>
                  <div className="text-muted-foreground">{t("agents.cycle.observed")}</div>
                  <div className="font-medium">{formatTime(selected.observed_at)}</div>
                </div>
                <div>
                  <div className="text-muted-foreground">{t("agents.cycle.started")}</div>
                  <div className="font-medium">{formatTime(selected.started_at)}</div>
                </div>
                <div>
                  <div className="text-muted-foreground">{t("agents.cycle.finished")}</div>
                  <div className="font-medium">{formatTime(selected.finished_at)}</div>
                </div>
                <div>
                  <div className="text-muted-foreground">{t("agents.cycle.duration")}</div>
                  <div className="font-medium">{formatDuration(selected.duration_ms)}</div>
                </div>
                <div className="col-span-2 sm:col-span-4">
                  <div className="text-muted-foreground">{t("agents.cycle.snapshot")}</div>
                  <div className="font-mono text-[11px] break-all">{valueText(selected.snapshot_ref)}</div>
                </div>
              </div>
              {errors.length > 0 ? (
                <div className="mt-3 rounded border border-amber-500/40 bg-amber-500/5 p-2 text-xs">
                  <div className="font-medium">{t("agents.proposals.unavailable")}</div>
                  <ul className="mt-1 list-disc pl-4">
                    {errors.map((item, index) => (
                      <li key={`${item.node}-${item.code}-${index}`}>
                        <span className="font-mono">{item.node}</span>: {item.code} — {item.message}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </CardContent>
          </Card>

          {/* Proposals and unavailable agents */}
          <Card>
            <CardHeader>
              <CardTitle className="text-sm">{t("agents.proposals.title")}</CardTitle>
              <p className="text-xs text-muted-foreground">{t("agents.proposals.note")}</p>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                {validProposals.map((proposal, index) => (
                  <ProposalCard
                    key={`${proposal.agent}-${proposal.target_id}-${index}`}
                    proposal={proposal}
                    t={t}
                  />
                ))}
              </div>
              {validProposals.length === 0 ? (
                <div className="text-xs text-muted-foreground">{t("agents.value.unavailable")}</div>
              ) : null}
              <div>
                <div className="mb-1 text-xs font-semibold">{t("agents.unavailable.title")}</div>
                {unavailableProposals.length === 0 && failedNodes.length === 0 ? (
                  <p className="text-xs text-muted-foreground">
                    {t("agents.proposals.no_unavailable")}
                  </p>
                ) : (
                  <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                    {unavailableProposals.map((proposal, index) => (
                      <ProposalCard
                        key={`unavailable-${proposal.agent}-${proposal.target_id}-${index}`}
                        proposal={proposal}
                        t={t}
                      />
                    ))}
                  </div>
                )}
              </div>
            </CardContent>
          </Card>

          {/* Allocator */}
          <Card>
            <CardHeader>
              <CardTitle className="text-sm">{t("agents.allocator.title")}</CardTitle>
              <p className="text-xs text-muted-foreground">{t("agents.allocator.note")}</p>
            </CardHeader>
            <CardContent className="flex flex-col gap-2 text-xs">
              {plan === null ? (
                <div className="text-muted-foreground">{t("agents.value.unavailable")}</div>
              ) : (
                <>
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                    <div>
                      <div className="text-muted-foreground">{t("agents.allocator.plan_id")}</div>
                      <div className="font-mono break-all">{valueText(plan.plan_id)}</div>
                    </div>
                    <div>
                      <div className="text-muted-foreground">{t("agents.allocator.status")}</div>
                      <div className="font-medium">{valueText(plan.status)}</div>
                    </div>
                    <div>
                      <div className="text-muted-foreground">{t("agents.allocator.version")}</div>
                      <div className="font-medium">{valueText(plan.allocator_version)}</div>
                    </div>
                    <div>
                      <div className="text-muted-foreground">{t("agents.allocator.allocated")}</div>
                      <div className="font-medium">{valueText(planSummary.allocated_count)}</div>
                    </div>
                    <div>
                      <div className="text-muted-foreground">{t("agents.allocator.total_l")}</div>
                      <div className="font-medium">{valueText(planSummary.total_allocated_l)}</div>
                    </div>
                    <div className="sm:col-span-3">
                      <div className="text-muted-foreground">{t("agents.allocator.constraints")}</div>
                      <div>{valueText(plan.constraints)}</div>
                    </div>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="text-muted-foreground">
                        <tr>
                          <th className="py-1 pr-2">{t("agents.allocator.farm")}</th>
                          <th className="py-1 pr-2">{t("agents.allocator.decision")}</th>
                          <th className="py-1 pr-2">{t("agents.allocator.litres")}</th>
                          <th className="py-1 pr-2">{t("agents.allocator.reason")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {planConsumers.map((entry) => (
                          <tr key={entry.node_id} className="border-t border-line">
                            <td className="py-1 pr-2 font-mono">{entry.node_id}</td>
                            <td className="py-1 pr-2">
                              <StatusBadge tone={entry.allocated ? "good" : "neutral"}>
                                {entry.allocated ? t("agents.allocator.yes") : t("agents.allocator.no")}
                              </StatusBadge>
                            </td>
                            <td className="py-1 pr-2 tabular-nums">
                              {valueText(entry.allocated_litres)} / {valueText(entry.requested_litres)}
                            </td>
                            <td className="py-1 pr-2">
                              {valueText(entry.reason)}
                              {entry.detail ? ` (${entry.detail})` : ""}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </CardContent>
          </Card>

          {/* Safety */}
          <Card>
            <CardHeader>
              <CardTitle className="text-sm">{t("agents.safety.title")}</CardTitle>
              <p className="text-xs text-muted-foreground">{t("agents.safety.note")}</p>
            </CardHeader>
            <CardContent className="flex flex-col gap-2 text-xs">
              {safety === null ? (
                <div className="text-muted-foreground">{t("agents.value.unavailable")}</div>
              ) : (
                <>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-muted-foreground">{t("agents.safety.status")}:</span>
                    <StatusBadge>{safety.status}</StatusBadge>
                    <span className="text-muted-foreground">{t("agents.safety.counts")}:</span>
                    <span className="font-mono">{compactJson(safety.counts)}</span>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="text-muted-foreground">
                        <tr>
                          <th className="py-1 pr-2">{t("agents.commands.node")}</th>
                          <th className="py-1 pr-2">{t("agents.safety.outcome")}</th>
                          <th className="py-1 pr-2">{t("agents.safety.rule_failures")}</th>
                          <th className="py-1 pr-2">{t("agents.safety.reasons")}</th>
                          <th className="py-1 pr-2">{t("agents.safety.control")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(safety.evaluations ?? []).map((item, index) => (
                          <tr key={`${item.cmd_id}-${index}`} className="border-t border-line">
                            <td className="py-1 pr-2 font-mono">{item.node_id}</td>
                            <td className="py-1 pr-2">
                              <StatusBadge
                                tone={
                                  item.safety_outcome === "ALLOW"
                                    ? "good"
                                    : item.safety_outcome === "BLOCK"
                                      ? "danger"
                                      : "warn"
                                }
                              >
                                {item.safety_outcome}
                              </StatusBadge>
                            </td>
                            <td className="py-1 pr-2">{valueText(item.failed_rule_ids)}</td>
                            <td className="py-1 pr-2">{valueText(item.reason_codes)}</td>
                            <td className="py-1 pr-2">
                              {item.control_allowed
                                ? t("agents.safety.allowed")
                                : `${t("agents.safety.blocked")}${item.control_code ? ` (${item.control_code})` : ""}`}
                            </td>
                          </tr>
                        ))}
                        {(safety.evaluations ?? []).length === 0 ? (
                          <tr>
                            <td colSpan={5} className="py-2 text-muted-foreground">
                              {t("agents.value.unavailable")}
                            </td>
                          </tr>
                        ) : null}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </CardContent>
          </Card>

          {/* Commands */}
          <Card>
            <CardHeader>
              <CardTitle className="text-sm">{t("agents.commands.title")}</CardTitle>
              <p className="text-xs text-muted-foreground">{t("agents.commands.note")}</p>
            </CardHeader>
            <CardContent>
              {commands.length === 0 ? (
                <div className="text-xs text-muted-foreground">{t("agents.value.unavailable")}</div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="text-muted-foreground">
                      <tr>
                        <th className="py-1 pr-2">{t("agents.commands.cmd_id")}</th>
                        <th className="py-1 pr-2">{t("agents.commands.node")}</th>
                        <th className="py-1 pr-2">{t("agents.commands.lifecycle")}</th>
                        <th className="py-1 pr-2">{t("agents.commands.dispatched")}</th>
                        <th className="py-1 pr-2">{t("agents.commands.ack")}</th>
                        <th className="py-1 pr-2">{t("agents.commands.attempts")}</th>
                        <th className="py-1 pr-2">{t("agents.commands.confirmed")}</th>
                        <th className="py-1 pr-2">{t("agents.commands.failure")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {commands.map((command) => (
                        <tr key={command.cmd_id} className="border-t border-line">
                          <td className="py-1 pr-2 font-mono">{command.cmd_id}</td>
                          <td className="py-1 pr-2 font-mono">{command.node_id}</td>
                          <td className="py-1 pr-2">
                            <StatusBadge
                              tone={
                                command.confirmed_complete
                                  ? "good"
                                  : command.dispatched
                                    ? "info"
                                    : command.lifecycle_status.includes("BLOCK")
                                      ? "warn"
                                      : "neutral"
                              }
                            >
                              {command.lifecycle_status}
                            </StatusBadge>
                          </td>
                          <td className="py-1 pr-2">
                            {command.dispatched ? t("agents.commands.yes") : t("agents.commands.no")}
                          </td>
                          <td className="py-1 pr-2">{valueText(command.last_ack_state)}</td>
                          <td className="py-1 pr-2 tabular-nums">
                            {command.dispatch_attempts ?? 0} / {command.retry_count ?? 0}
                          </td>
                          <td className="py-1 pr-2">
                            {command.confirmed_complete
                              ? t("agents.commands.yes")
                              : t("agents.commands.no")}
                          </td>
                          <td className="py-1 pr-2">{valueText(command.failure_reason)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardContent>
          </Card>

          {/* Climate Agent weather insights (S-22A) */}
          <ClimateInsightsCard proposals={proposals} t={t} />

          {/* Explanation */}
          <Card>
            <CardHeader>
              <CardTitle className="text-sm">{t("agents.explanation.title")}</CardTitle>
              <p className="text-xs text-muted-foreground">{t("agents.explanation.note")}</p>
            </CardHeader>
            <CardContent className="flex flex-col gap-2 text-xs">
              {explanation === null ? (
                <div className="text-muted-foreground">{t("agents.value.unavailable")}</div>
              ) : (
                <>
                  <div className="flex flex-wrap gap-2 text-[11px] text-muted-foreground">
                    <span>
                      {t("agents.explanation.source")}: {explanation.source}
                    </span>
                    <span>LLM: {String(explanation.llm_enabled)}</span>
                  </div>
                  <div>
                    <div className="font-medium">{t("agents.explanation.system")}</div>
                    <p className="mt-1 whitespace-pre-wrap">{explanation.system}</p>
                  </div>
                  {(explanation.farms ?? []).length > 0 ? (
                    <div>
                      <div className="font-medium">{t("agents.explanation.farms")}</div>
                      <ul className="mt-1 list-disc space-y-1 pl-4">
                        {(explanation.farms ?? []).map((item, index) => (
                          <li key={index}>{String(item.text ?? compactJson(item))}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                  {(explanation.safety ?? []).length > 0 ? (
                    <div>
                      <div className="font-medium">{t("agents.explanation.safety")}</div>
                      <ul className="mt-1 list-disc space-y-1 pl-4">
                        {(explanation.safety ?? []).map((item, index) => (
                          <li key={index}>{String(item.text ?? compactJson(item))}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                  {(() => {
                    const context = (explanation.context ?? {}) as Record<string, unknown>;
                    const weatherIntel = context.weather_intelligence as Record<string, unknown> | undefined;
                    const weatherAdjustment = context.weather_adjustment as Record<string, unknown> | undefined;
                    if (!weatherIntel && !weatherAdjustment) {
                      return null;
                    }
                    const active = Array.isArray(weatherIntel?.active_insights)
                      ? (weatherIntel?.active_insights as Array<Record<string, unknown>>)
                      : [];
                    return (
                      <div className="rounded-md border border-line p-2" data-testid="weather-contribution">
                        <div className="font-medium">{t("agents.weather_contribution.title")}</div>
                        <p className="mt-1 text-[11px] text-muted-foreground">
                          {t("agents.weather_contribution.note")}
                        </p>
                        <dl className="mt-2 grid grid-cols-1 gap-1 text-[11px] sm:grid-cols-2">
                          <div>
                            <dt className="text-muted-foreground">{t("agents.weather_contribution.status")}</dt>
                            <dd>{valueText(weatherIntel?.status)}</dd>
                          </div>
                          <div>
                            <dt className="text-muted-foreground">{t("agents.weather_contribution.source")}</dt>
                            <dd>
                              {valueText(weatherIntel?.source)} · {valueText(weatherIntel?.provenance)}
                              {weatherIntel?.simulated === true ? ` · ${t("agents.climate_insights.simulated")}` : ""}
                            </dd>
                          </div>
                          <div>
                            <dt className="text-muted-foreground">{t("agents.weather_contribution.rain_outlook")}</dt>
                            <dd>{valueText(weatherIntel?.rainfall_outlook)}</dd>
                          </div>
                          <div>
                            <dt className="text-muted-foreground">{t("agents.weather_contribution.s10_adjustment")}</dt>
                            <dd>{valueText(weatherAdjustment?.status)}</dd>
                          </div>
                          <div className="sm:col-span-2">
                            <dt className="text-muted-foreground">{t("agents.weather_contribution.insights")}</dt>
                            <dd>
                              {active.length > 0
                                ? active
                                    .map((item) => `${valueText(item.type)} (${valueText(item.severity)})`)
                                    .join(", ")
                                : t("agents.climate_insights.none")}
                            </dd>
                          </div>
                        </dl>
                      </div>
                    );
                  })()}
                  <details>
                    <summary className="cursor-pointer text-muted-foreground">
                      {t("agents.explanation.context")}
                    </summary>
                    <pre className="mt-1 max-h-64 overflow-auto rounded bg-muted/50 p-2 text-[10px]">
                      {prettyJson(explanation.context)}
                    </pre>
                  </details>
                </>
              )}
            </CardContent>
          </Card>
        </>
      )}

      {/* History */}
      <Card>
        <CardHeader>
          <CardTitle className="text-sm">
            {t("agents.history.title")} ({decisions.length}/{total})
          </CardTitle>
        </CardHeader>
        <CardContent>
          {decisions.length === 0 ? (
            <div className="text-xs text-muted-foreground">{t("agents.history.empty")}</div>
          ) : (
            <ul className="flex flex-col gap-1.5">
              {decisions.map((item) => {
                const cycleId = item.cycle_id;
                if (!cycleId) return null;
                const isSelected = selected?.cycle_id === cycleId;
                return (
                  <li key={cycleId}>
                    <button
                      type="button"
                      onClick={() => void loadDecision(cycleId)}
                      className={cn(
                        "flex w-full flex-wrap items-center justify-between gap-2 rounded-md border px-2 py-1.5 text-left text-xs",
                        isSelected ? "border-brand bg-brand/5" : "border-line hover:bg-muted/40",
                      )}
                      title={t("agents.history.select")}
                    >
                      <span className="font-mono break-all">{cycleId}</span>
                      <span className="flex flex-wrap items-center gap-1.5">
                        <StatusBadge
                          tone={
                            item.status === "completed"
                              ? "good"
                              : item.status === "partial"
                                ? "warn"
                                : item.status === "failed"
                                  ? "danger"
                                  : "info"
                          }
                        >
                          {item.status ?? "—"}
                        </StatusBadge>
                        <span className="text-muted-foreground">{item.mode ?? "—"}</span>
                        <span className="text-muted-foreground">
                          {formatDuration(item.duration_ms)}
                        </span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
