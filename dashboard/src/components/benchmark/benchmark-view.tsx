"use client";

import { useEffect, useState } from "react";
import { FlaskConical, Play, RefreshCw } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useT, type TranslationKey } from "@/i18n";
import { cn } from "@/lib/utils";
import type {
  BenchMetricStat,
  BenchPredictionAggregate,
  BenchScenarioPolicyAggregate,
} from "@/lib/types";
import { useBenchStore } from "@/store/useBenchStore";

const SCENARIOS = [
  "normal_week",
  "drought",
  "heatwave",
  "rain_forecast",
  "sensor_failure",
] as const;

const POLICIES = ["fixed_timer", "equal_split", "threshold_only", "samanvay"] as const;
const DEFAULT_SEEDS = [101, 202, 303, 404, 505];
const NA = "—";

type Translate = ReturnType<typeof useT>["t"];

function policyLabel(policy: string, t: Translate): string {
  const key = `benchmark.policy.${policy}` as TranslationKey;
  return t(key);
}

function scenarioLabel(scenario: string, t: Translate): string {
  const key = `benchmark.scenario.${scenario}` as TranslationKey;
  return t(key);
}

function statusKey(status: string): TranslationKey {
  switch (status) {
    case "completed":
    case "partial":
    case "failed":
    case "running":
      return `benchmark.status.${status}` as TranslationKey;
    default:
      return "benchmark.status.unavailable";
  }
}

function statusTone(status: string): string {
  switch (status) {
    case "completed":
      return "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300";
    case "partial":
      return "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300";
    case "failed":
      return "border-destructive/40 bg-destructive/10 text-destructive";
    case "running":
      return "border-brand/40 bg-brand-soft text-brand";
    default:
      return "border-muted-foreground/30 bg-muted/40 text-muted-foreground";
  }
}

function numberText(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return NA;
  return value.toFixed(digits);
}

function spreadText(stat: BenchMetricStat | undefined, digits = 2): string {
  if (!stat || !stat.available || stat.mean === null || stat.mean === undefined) {
    return "N/A";
  }
  return `${numberText(stat.mean, digits)} ± ${numberText(stat.std, digits)}`;
}

function statText(stat: BenchMetricStat | undefined, digits = 2): string {
  if (!stat || !stat.available || stat.mean === null || stat.mean === undefined) {
    return "N/A";
  }
  return `${spreadText(stat, digits)} (n=${stat.n})`;
}

function responseText(stat: BenchMetricStat | undefined): string {
  if (!stat || !stat.available || stat.mean === null || stat.mean === undefined) {
    return "N/A";
  }
  return `${numberText(stat.mean / 60, 2)} ± ${numberText((stat.std ?? 0) / 60, 2)} min (n=${stat.n})`;
}

function responseCoverage(stat: BenchMetricStat | undefined, t: Translate): string | null {
  if (!stat) return null;
  const eligible = Number(stat.eligible_episodes ?? 0);
  const responded = Number(stat.responded_episodes ?? 0);
  if (eligible === 0) return t("benchmark.metric.no_response");
  return t("benchmark.metric.coverage", {
    responded: String(responded),
    eligible: String(eligible),
  });
}

function horizonText(
  prediction: BenchPredictionAggregate | undefined,
  horizon: "1800" | "3600",
  t: Translate,
): { value: string; detail: string } {
  const node = prediction?.horizons_s?.[horizon];
  if (!prediction?.available || !node?.available || node.mae === null) {
    return { value: "N/A", detail: t("benchmark.unavailable.metric") };
  }
  return {
    value: `${numberText(node.mae, 3)} ± ${numberText(node.std, 3)} pp (n=${node.n_seeds})`,
    detail: t("benchmark.metric.matched", {
      matched: String(node.matched_samples),
      unmatched: String(node.unmatched_samples),
    }),
  };
}

function MetricBar({
  label,
  value,
  max,
  display,
  unit,
}: {
  label: string;
  value: number | null;
  max: number;
  display: string;
  unit: string;
}) {
  const width = value !== null && max > 0 ? Math.max(2, Math.min(100, (value / max) * 100)) : 0;
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-baseline justify-between gap-2 text-[11px]">
        <span className="text-muted-foreground">{label}</span>
        <span className="font-medium tabular-nums">
          {value === null ? "N/A" : `${display} ${unit}`}
        </span>
      </div>
      <div className="h-2 overflow-hidden rounded-full bg-muted" aria-hidden="true">
        {value === null ? (
          <div className="h-full w-full bg-[repeating-linear-gradient(45deg,transparent,transparent_4px,var(--border)_4px,var(--border)_6px)]" />
        ) : (
          <div className="h-full rounded-full bg-brand" style={{ width: `${width}%` }} />
        )}
      </div>
    </div>
  );
}

function PolicyCard({
  policy,
  row,
  maxWater,
  maxStress,
  maxResponse,
  t,
}: {
  row: BenchScenarioPolicyAggregate | undefined;
  policy: string;
  maxWater: number;
  maxStress: number;
  maxResponse: number;
  t: Translate;
}) {
  if (!row) {
    return (
      <div className="rounded-md border border-line p-3 text-xs text-muted-foreground">
        <div className="mb-1 font-medium">{policyLabel(policy, t)}</div>
        {t("benchmark.empty_body")}
      </div>
    );
  }
  const p30 = horizonText(row.prediction_error, "1800", t);
  const p60 = horizonText(row.prediction_error, "3600", t);
  const fair = row.jain_fairness;
  const response = row.response_time_to_critical;
  const responseDisplay =
    response.available && response.mean !== null && response.mean !== undefined
      ? `${numberText(response.mean / 60, 2)} ± ${numberText((response.std ?? 0) / 60, 2)}`
      : "N/A";
  const coverage = responseCoverage(response, t);
  return (
    <div className="flex flex-col gap-3 rounded-md border border-line p-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">{policyLabel(policy, t)}</h3>
        <span className="text-[11px] text-muted-foreground">{t("benchmark.metric.n", { n: row.completed_count })}</span>
      </div>
      <MetricBar
        label={t("benchmark.metric.water")}
        value={row.water_used_l.available ? row.water_used_l.mean : null}
        max={maxWater}
        display={spreadText(row.water_used_l, 2)}
        unit="L"
      />
      <MetricBar
        label={t("benchmark.metric.stress")}
        value={row.crop_stress_hours.available ? row.crop_stress_hours.mean : null}
        max={maxStress}
        display={spreadText(row.crop_stress_hours, 2)}
        unit="farm-h"
      />
      <MetricBar
        label={t("benchmark.metric.fairness")}
        value={fair.available ? fair.mean : null}
        max={1}
        display={spreadText(fair, 3)}
        unit=""
      />
      <MetricBar
        label={t("benchmark.metric.response")}
        value={
          response.available && response.mean !== null && response.mean !== undefined
            ? response.mean / 60
            : null
        }
        max={maxResponse}
        display={responseDisplay}
        unit="min"
      />
      <div className="flex flex-col gap-1 text-[11px]">
        {coverage ? <p className="text-muted-foreground">{coverage}</p> : null}
        <p title={p30.detail}>
          <span className="text-muted-foreground">{t("benchmark.metric.prediction30")}: </span>
          <span className="font-medium tabular-nums">{p30.value}</span>
        </p>
        <p className="text-[10px] text-muted-foreground">{p30.detail}</p>
        <p title={p60.detail}>
          <span className="text-muted-foreground">{t("benchmark.metric.prediction60")}: </span>
          <span className="font-medium tabular-nums">{p60.value}</span>
        </p>
        <p className="text-[10px] text-muted-foreground">{p60.detail}</p>
      </div>
    </div>
  );
}

export function BenchmarkView() {
  const { t } = useT();
  const results = useBenchStore((state) => state.results);
  const phase = useBenchStore((state) => state.phase);
  const error = useBenchStore((state) => state.error);
  const busy = useBenchStore((state) => state.busy);
  const startError = useBenchStore((state) => state.startError);
  const load = useBenchStore((state) => state.load);
  const start = useBenchStore((state) => state.start);

  const [scenarioFilter, setScenarioFilter] = useState<string>("all");
  const [policyFilter, setPolicyFilter] = useState<string>("all");
  const [selectedSeeds, setSelectedSeeds] = useState<number[]>(DEFAULT_SEEDS);
  const [seedError, setSeedError] = useState<string | null>(null);
  const [inspectScenario, setInspectScenario] = useState<string>("normal_week");

  useEffect(() => {
    void load();
  }, [load]);

  const running = busy || results?.status === "running";

  useEffect(() => {
    if (results?.status !== "running" || !results.experiment_id) return;
    const experimentId = results.experiment_id;
    const timer = window.setInterval(() => {
      void load({ experimentId });
    }, 1200);
    return () => window.clearInterval(timer);
  }, [results?.status, results?.experiment_id, load]);

  const onRun = () => {
    if (selectedSeeds.length === 0) {
      setSeedError(t("benchmark.controls.seed_required"));
      return;
    }
    setSeedError(null);
    void start({
      scenarios: scenarioFilter === "all" ? undefined : [scenarioFilter],
      policies: policyFilter === "all" ? undefined : [policyFilter],
      seeds: selectedSeeds,
    });
  };

  const toggleSeed = (seed: number) => {
    setSeedError(null);
    setSelectedSeeds((current) =>
      current.includes(seed)
        ? current.filter((item) => item !== seed)
        : [...current, seed].sort((a, b) => a - b),
    );
  };

  const overall = [...(results?.aggregates.overall ?? [])].sort(
    (a, b) => POLICIES.indexOf(a.policy as (typeof POLICIES)[number]) - POLICIES.indexOf(b.policy as (typeof POLICIES)[number]),
  );
  const maxWater = Math.max(0, ...overall.map((row) => row.water_used_l.mean ?? 0));
  const maxStress = Math.max(0, ...overall.map((row) => row.crop_stress_hours.mean ?? 0));
  const maxResponse = Math.max(
    0,
    ...overall.map((row) =>
      row.response_time_to_critical.mean !== null ? row.response_time_to_critical.mean / 60 : 0,
    ),
  );
  const inspectRows = [...(results?.aggregates.by_scenario_policy ?? [])]
    .filter((row) => row.scenario === inspectScenario)
    .sort(
      (a, b) =>
        POLICIES.indexOf(a.policy as (typeof POLICIES)[number]) -
        POLICIES.indexOf(b.policy as (typeof POLICIES)[number]),
    );
  const config = results?.config;
  const experimentStatus = results?.status ?? "unavailable";
  const noExperiment = results !== null && results.experiment_id === null;

  if (phase === "loading" && results === null) {
    return (
      <Card>
        <CardContent className="py-4 text-xs text-muted-foreground">
          {t("benchmark.loading")}
        </CardContent>
      </Card>
    );
  }

  if (phase === "error" && results === null) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="text-sm">{t("benchmark.error")}</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-2 text-xs">
          <p className="text-destructive">{error ?? t("benchmark.error_hint")}</p>
          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex h-8 w-fit items-center gap-1.5 rounded-md border border-line px-2.5"
          >
            <RefreshCw aria-hidden="true" className="size-3.5" />
            {t("benchmark.controls.retry")}
          </button>
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="flex flex-col gap-3" data-testid="benchmark-view">
      <Card data-slot="benchmark-controls">
        <CardHeader className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-2 text-sm">
            <FlaskConical aria-hidden="true" className="size-4" />
            {t("benchmark.controls.title")}
            <span className="rounded-full border border-status-warning-border bg-status-warning-bg px-2 py-0.5 text-[10px] font-semibold text-status-warning-ink">
              SIMULATED
            </span>
          </CardTitle>
          {results?.experiment_id ? (
            <span
              className={cn(
                "rounded border px-2 py-0.5 text-[11px] font-medium",
                statusTone(experimentStatus),
              )}
              data-testid="benchmark-status-badge"
              data-status={experimentStatus}
            >
              {t(statusKey(experimentStatus))}
            </span>
          ) : null}
        </CardHeader>
        <CardContent className="flex flex-col gap-3 text-xs">
          <p className="text-[11px] text-muted-foreground">{t("benchmark.controls.note")}</p>
          <div className="grid gap-3 md:grid-cols-3">
            <div className="flex flex-col gap-1">
              <label htmlFor="bench-scenario-filter" className="font-medium text-muted-foreground">
                {t("benchmark.controls.scenario")}
              </label>
              <select
                id="bench-scenario-filter"
                value={scenarioFilter}
                onChange={(event) => setScenarioFilter(event.target.value)}
                disabled={running}
                className="h-9 rounded-md border border-line bg-surface-card px-2 text-sm"
              >
                <option value="all">{t("benchmark.controls.all_scenarios")}</option>
                {SCENARIOS.map((scenario) => (
                  <option key={scenario} value={scenario}>
                    {scenarioLabel(scenario, t)} ({scenario})
                  </option>
                ))}
              </select>
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="bench-policy-filter" className="font-medium text-muted-foreground">
                {t("benchmark.controls.policy")}
              </label>
              <select
                id="bench-policy-filter"
                value={policyFilter}
                onChange={(event) => setPolicyFilter(event.target.value)}
                disabled={running}
                className="h-9 rounded-md border border-line bg-surface-card px-2 text-sm"
              >
                <option value="all">{t("benchmark.controls.all_policies")}</option>
                {POLICIES.map((policy) => (
                  <option key={policy} value={policy}>
                    {policyLabel(policy, t)}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex flex-col gap-1">
              <span className="font-medium text-muted-foreground">{t("benchmark.controls.seeds")}</span>
              <div className="flex flex-wrap gap-2">
                {DEFAULT_SEEDS.map((seed) => (
                  <label key={seed} className="flex items-center gap-1 rounded border border-line px-2 py-1">
                    <input
                      type="checkbox"
                      checked={selectedSeeds.includes(seed)}
                      onChange={() => toggleSeed(seed)}
                      disabled={running}
                    />
                    <span className="font-mono tabular-nums">{seed}</span>
                  </label>
                ))}
              </div>
            </div>
          </div>
          {seedError ? <p className="text-destructive">{seedError}</p> : null}
          {startError ? <p className="text-destructive">{startError}</p> : null}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onRun}
              disabled={running || selectedSeeds.length === 0}
              data-testid="benchmark-run-button"
              className="inline-flex h-9 items-center gap-1.5 rounded-md border border-brand bg-brand px-3 text-sm font-medium text-white disabled:opacity-50"
            >
              <Play aria-hidden="true" className="size-4" />
              {running ? t("benchmark.controls.running") : t("benchmark.controls.run")}
            </button>
            <button
              type="button"
              onClick={() => void load(results?.experiment_id ? { experimentId: results.experiment_id } : {})}
              disabled={busy}
              className="inline-flex h-9 items-center gap-1.5 rounded-md border border-line px-3 text-sm disabled:opacity-50"
            >
              <RefreshCw aria-hidden="true" className="size-3.5" />
              {t("benchmark.controls.retry")}
            </button>
          </div>
        </CardContent>
      </Card>

      {results?.experiment_id && experimentStatus !== "completed" ? (
        <p
          className={cn("rounded-md border px-3 py-2 text-xs", statusTone(experimentStatus))}
          data-testid="benchmark-status-notice"
        >
          {t(statusKey(experimentStatus))}
          {results.failed_runs ? ` · ${results.failed_runs}` : ""}
        </p>
      ) : null}

      {noExperiment ? (
        <Card data-testid="benchmark-empty">
          <CardHeader>
            <CardTitle className="text-sm">{t("benchmark.empty_title")}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">{t("benchmark.empty_body")}</CardContent>
        </Card>
      ) : null}

      {results?.experiment_id ? (
        <>
          <Card data-slot="benchmark-details">
            <CardHeader>
              <CardTitle className="text-sm">{t("benchmark.details.title")}</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
              <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
                <dt className="text-muted-foreground">{t("benchmark.details.experiment")}</dt>
                <dd className="font-mono text-[11px]" data-testid="benchmark-experiment-id">{results.experiment_id}</dd>
                <dt className="text-muted-foreground">{t("benchmark.details.status")}</dt>
                <dd>{t(statusKey(experimentStatus))}</dd>
                <dt className="text-muted-foreground">{t("benchmark.details.scenarios")}</dt>
                <dd>{(config?.scenarios ?? results.scenarios ?? []).join(", ") || NA}</dd>
                <dt className="text-muted-foreground">{t("benchmark.details.policies")}</dt>
                <dd>{(config?.policies ?? results.policies ?? []).map((item) => policyLabel(item, t)).join(", ") || NA}</dd>
                <dt className="text-muted-foreground">{t("benchmark.details.seeds")}</dt>
                <dd>{(config?.seeds ?? results.seeds ?? []).join(", ") || NA}</dd>
              </dl>
              <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
                <dt className="text-muted-foreground">{t("benchmark.details.duration")}</dt>
                <dd>
                  {typeof config?.duration_s === "number"
                    ? `${Math.round(config.duration_s)} s`
                    : "scenario default"}
                </dd>
                <dt className="text-muted-foreground">{t("benchmark.details.provenance")}</dt>
                <dd>{results.provenance ?? "SIMULATED"}</dd>
                <dt className="text-muted-foreground">{t("benchmark.details.version")}</dt>
                <dd>{results.config_version ?? NA}</dd>
                <dt className="text-muted-foreground">{t("benchmark.details.coverage")}</dt>
                <dd>{results.completed_runs ?? 0}/{results.expected_runs ?? 0}</dd>
                <dt className="text-muted-foreground">{t("benchmark.details.started")}</dt>
                <dd>{results.started_at ?? NA}</dd>
                <dt className="text-muted-foreground">{t("benchmark.details.ended")}</dt>
                <dd>{results.ended_at ?? NA}</dd>
              </dl>
              <p className="mt-2 text-[11px] text-muted-foreground sm:col-span-2">
                {t("benchmark.details.isolation")}
              </p>
            </CardContent>
          </Card>

          <Card data-slot="benchmark-comparison">
            <CardHeader>
              <CardTitle className="text-sm">{t("benchmark.comparison.title")}</CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              <p className="text-[11px] text-muted-foreground">{t("benchmark.comparison.subtitle")}</p>
              <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4" data-testid="benchmark-policy-cards">
                {POLICIES.map((policy) => (
                  <PolicyCard
                    key={policy}
                    policy={policy}
                    row={
                      overall.find((row) => row.policy === policy) as
                        | BenchScenarioPolicyAggregate
                        | undefined
                    }
                    maxWater={maxWater}
                    maxStress={maxStress}
                    maxResponse={maxResponse}
                    t={t}
                  />
                ))}
              </div>
              <p className="text-[11px] text-muted-foreground">{t("benchmark.fairness.note")}</p>
              <p className="text-[11px] text-muted-foreground">{t("benchmark.prediction.note")}</p>
            </CardContent>
          </Card>

          <Card data-slot="benchmark-scenario">
            <CardHeader className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle className="text-sm">{t("benchmark.scenario.title")}</CardTitle>
              <select
                aria-label={t("benchmark.scenario.select")}
                value={inspectScenario}
                onChange={(event) => setInspectScenario(event.target.value)}
                className="h-8 rounded-md border border-line bg-surface-card px-2 text-xs"
                data-testid="benchmark-scenario-inspector"
              >
                {SCENARIOS.map((scenario) => (
                  <option key={scenario} value={scenario}>
                    {scenarioLabel(scenario, t)} ({scenario})
                  </option>
                ))}
              </select>
            </CardHeader>
            <CardContent>
              {inspectRows.length === 0 ? (
                <p className="text-xs text-muted-foreground">{t("benchmark.scenario.none")}</p>
              ) : (
                <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
                  {inspectRows.map((row) => (
                    <div key={row.policy} className="rounded-md border border-line p-3 text-xs">
                      <div className="mb-2 flex items-center justify-between gap-2">
                        <span className="font-semibold">{policyLabel(row.policy, t)}</span>
                        <span className="text-[10px] text-muted-foreground">
                          {t("benchmark.aggregate.samples")}: {row.completed_count}/{row.run_count}
                        </span>
                      </div>
                      <dl className="grid grid-cols-[1fr_auto] gap-x-2 gap-y-1">
                        <dt className="text-muted-foreground">{t("benchmark.metric.water")}</dt>
                        <dd className="text-right tabular-nums">{statText(row.water_used_l, 2)}</dd>
                        <dt className="text-muted-foreground">{t("benchmark.metric.stress")}</dt>
                        <dd className="text-right tabular-nums">{statText(row.crop_stress_hours, 2)}</dd>
                        <dt className="text-muted-foreground">{t("benchmark.metric.fairness")}</dt>
                        <dd className="text-right tabular-nums">{statText(row.jain_fairness, 3)}</dd>
                        <dt className="text-muted-foreground">{t("benchmark.metric.response")}</dt>
                        <dd className="text-right tabular-nums">{responseText(row.response_time_to_critical)}</dd>
                        <dt className="text-muted-foreground">{t("benchmark.metric.prediction30")}</dt>
                        <dd className="text-right tabular-nums">{horizonText(row.prediction_error, "1800", t).value}</dd>
                        <dt className="text-muted-foreground">{t("benchmark.metric.prediction60")}</dt>
                        <dd className="text-right tabular-nums">{horizonText(row.prediction_error, "3600", t).value}</dd>
                      </dl>
                      {responseCoverage(row.response_time_to_critical, t) ? (
                        <p className="mt-2 text-[10px] text-muted-foreground">
                          {responseCoverage(row.response_time_to_critical, t)}
                        </p>
                      ) : null}
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          <Card data-slot="benchmark-aggregates">
            <CardHeader>
              <CardTitle className="text-sm">{t("benchmark.aggregate.title")}</CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-2">
              <p className="text-[11px] text-muted-foreground">{t("benchmark.aggregate.subtitle")}</p>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[960px] text-left text-[11px]">
                  <thead className="text-muted-foreground">
                    <tr>
                      <th className="py-1 pr-3 font-medium">{t("benchmark.aggregate.scenario")}</th>
                      <th className="py-1 pr-3 font-medium">{t("benchmark.aggregate.policy")}</th>
                      <th className="py-1 pr-3 font-medium">{t("benchmark.aggregate.samples")}</th>
                      <th className="py-1 pr-3 font-medium">{t("benchmark.metric.water")}</th>
                      <th className="py-1 pr-3 font-medium">{t("benchmark.metric.stress")}</th>
                      <th className="py-1 pr-3 font-medium">{t("benchmark.metric.fairness")}</th>
                      <th className="py-1 pr-3 font-medium">{t("benchmark.metric.response")}</th>
                      <th className="py-1 pr-3 font-medium">{t("benchmark.metric.prediction30")}</th>
                      <th className="py-1 font-medium">{t("benchmark.metric.prediction60")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(results.aggregates.by_scenario_policy ?? []).map((row) => (
                      <tr key={`${row.scenario}:${row.policy}`} className="border-t border-line/60">
                        <td className="py-1 pr-3">{scenarioLabel(row.scenario, t)}</td>
                        <td className="py-1 pr-3">{policyLabel(row.policy, t)}</td>
                        <td className="py-1 pr-3 tabular-nums">{row.completed_count}/{row.run_count}</td>
                        <td className="py-1 pr-3 tabular-nums">{statText(row.water_used_l, 2)}</td>
                        <td className="py-1 pr-3 tabular-nums">{statText(row.crop_stress_hours, 2)}</td>
                        <td className="py-1 pr-3 tabular-nums">{statText(row.jain_fairness, 3)}</td>
                        <td className="py-1 pr-3 tabular-nums">
                          {responseText(row.response_time_to_critical)}
                          {responseCoverage(row.response_time_to_critical, t) ? (
                            <div className="text-[10px] text-muted-foreground">
                              {responseCoverage(row.response_time_to_critical, t)}
                            </div>
                          ) : null}
                        </td>
                        <td className="py-1 pr-3 tabular-nums" title={horizonText(row.prediction_error, "1800", t).detail}>
                          {horizonText(row.prediction_error, "1800", t).value}
                        </td>
                        <td className="py-1 tabular-nums" title={horizonText(row.prediction_error, "3600", t).detail}>
                          {horizonText(row.prediction_error, "3600", t).value}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </CardContent>
          </Card>
        </>
      ) : null}
    </div>
  );
}
