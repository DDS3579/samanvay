"use client";

import { useEffect, useState } from "react";
import {
  FlaskConical,
  Pause,
  Play,
  RotateCcw,
  Square,
  TriangleAlert,
} from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { useSimStore } from "@/store/useSimStore";

const SPEED_CHOICES = [1, 5, 10, 30, 60];

function formatVirtualClock(epoch: number | null | undefined): string {
  if (epoch === null || epoch === undefined) {
    return "—";
  }
  return `${new Date(epoch * 1000).toISOString().replace("T", " ").slice(0, 19)}Z`;
}

function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) {
    return "—";
  }
  const total = Math.max(0, Math.round(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  return hours > 0 ? `${hours}h ${minutes}m ${secs}s` : `${minutes}m ${secs}s`;
}

/**
 * Engineer-only simulator panel (S-13).
 *
 * Every control here affects only the isolated simulation deployment. The
 * labels say "simulation" explicitly and never claim physical pump control.
 */
export function SimulationPanel() {
  const { t } = useT();
  const status = useSimStore((state) => state.status);
  const scenarios = useSimStore((state) => state.scenarios);
  const busy = useSimStore((state) => state.busy);
  const error = useSimStore((state) => state.error);
  const refresh = useSimStore((state) => state.refresh);
  const loadScenarios = useSimStore((state) => state.loadScenarios);
  const start = useSimStore((state) => state.start);
  const pause = useSimStore((state) => state.pause);
  const resume = useSimStore((state) => state.resume);
  const stop = useSimStore((state) => state.stop);
  const reset = useSimStore((state) => state.reset);
  const speed = useSimStore((state) => state.speed);

  const [scenarioId, setScenarioId] = useState("");
  const [seedText, setSeedText] = useState("");
  const [speedOverride, setSpeedOverride] = useState<number | null>(null);

  useEffect(() => {
    void refresh();
    void loadScenarios();
    const timer = window.setInterval(() => {
      void refresh();
    }, 1500);
    return () => window.clearInterval(timer);
  }, [refresh, loadScenarios]);

  const enabled = Boolean(status?.simulation_mode && status.available);
  const state = status?.state ?? "unavailable";
  const running = state === "running";
  const paused = state === "paused";
  const stopped = state === "stopped";
  const active = running || paused;
  const effectiveScenarioId = scenarioId || scenarios[0]?.id || "";
  const selected = scenarios.find((item) => item.id === effectiveScenarioId) ?? null;
  const speedValue = active && status ? status.speed : (speedOverride ?? selected?.default_speed ?? 10);
  const seedValue = seedText.trim() === "" ? undefined : Number.parseInt(seedText, 10);
  const seedValid = seedText.trim() === "" || Number.isFinite(seedValue);

  const onSpeedChange = (value: number) => {
    setSpeedOverride(value);
    if (enabled && active) {
      void speed(value);
    }
  };

  if (!enabled) {
    return (
      <Card data-slot="simulation-panel" data-simulation-only="true">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-sm">
            <FlaskConical aria-hidden="true" className="size-4" />
            {t("sim.title")}
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-2">
          <p className="text-xs text-muted-foreground">{t("sim.disabled_hardware")}</p>
          {status?.error ? (
            <p className="text-[11px] text-status-warning-ink">{status.error}</p>
          ) : null}
        </CardContent>
      </Card>
    );
  }

  return (
    <Card data-slot="simulation-panel" data-simulation-only="true">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2 text-sm">
          <FlaskConical aria-hidden="true" className="size-4" />
          {t("sim.title")}
          <span className="rounded-full border border-status-warning-border bg-status-warning-bg px-2 py-0.5 text-[10px] font-semibold text-status-warning-ink">
            {t("sim.badge")}
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <p className="text-[11px] leading-relaxed text-muted-foreground">
          {t("sim.isolation_note")}
        </p>

        {error ? (
          <p className="rounded-md border border-status-warning-border bg-status-warning-bg px-2 py-1.5 text-[11px] text-status-warning-ink">
            {error}
          </p>
        ) : null}

        <div className="grid gap-3 lg:grid-cols-2">
          <div className="flex flex-col gap-2 rounded-md border border-line p-2.5">
            <label htmlFor="sim-scenario" className="text-xs font-medium text-muted-foreground">
              {t("sim.scenario")}
            </label>
            <select
              id="sim-scenario"
              value={effectiveScenarioId}
              onChange={(event) => {
                setScenarioId(event.target.value);
                setSpeedOverride(null);
              }}
              disabled={active}
              className="h-9 rounded-md border border-line bg-surface-card px-2 text-sm"
            >
              {scenarios.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
            {selected ? (
              <div className="flex flex-col gap-1 text-[11px] text-muted-foreground">
                <p>{selected.description}</p>
                <p>
                  {t("sim.duration")}: {formatDuration(selected.duration_s)} ·{" "}
                  {t("sim.seed_default", { seed: selected.seed })} ·{" "}
                  {t("sim.provenance")}: {selected.provenance}
                </p>
                <p>{t("sim.active_nodes", { nodes: selected.active_nodes.join(", ") })}</p>
              </div>
            ) : null}
          </div>

          <div className="flex flex-col gap-2 rounded-md border border-line p-2.5">
            <label htmlFor="sim-seed" className="text-xs font-medium text-muted-foreground">
              {t("sim.seed")}
            </label>
            <Input
              id="sim-seed"
              type="number"
              value={seedText}
              onChange={(event) => setSeedText(event.target.value)}
              disabled={active}
              placeholder={selected ? String(selected.seed) : ""}
              aria-invalid={seedValid ? undefined : "true"}
              className="h-9 w-40 font-mono tabular-nums"
            />
            <label htmlFor="sim-speed" className="text-xs font-medium text-muted-foreground">
              {t("sim.speed")}: {speedValue}x
            </label>
            <input
              id="sim-speed"
              type="range"
              min={1}
              max={60}
              step={1}
              value={speedValue}
              onChange={(event) => onSpeedChange(Number(event.target.value))}
              className="w-full accent-[var(--brand)]"
            />
            <div className="flex flex-wrap gap-1">
              {SPEED_CHOICES.map((choice) => (
                <button
                  key={choice}
                  type="button"
                  onClick={() => onSpeedChange(choice)}
                  className={cn(
                    "rounded border px-2 py-0.5 text-[11px]",
                    speedValue === choice
                      ? "border-brand bg-brand-soft font-medium"
                      : "border-line bg-surface-card",
                  )}
                >
                  {choice}x
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => {
              if (effectiveScenarioId) {
                void start(effectiveScenarioId, seedValid ? seedValue : undefined, speedValue);
              }
            }}
            disabled={!selected || active || stopped || !seedValid || busy !== null}
            className="inline-flex h-9 items-center gap-1.5 rounded-md border border-brand bg-brand px-3 text-sm font-medium text-white disabled:opacity-50"
          >
            <Play aria-hidden="true" className="size-4" />
            {t("sim.start")}
          </button>
          <button
            type="button"
            onClick={() => void pause()}
            disabled={!running || busy !== null}
            className="inline-flex h-9 items-center gap-1.5 rounded-md border border-line px-3 text-sm disabled:opacity-50"
          >
            <Pause aria-hidden="true" className="size-4" />
            {t("sim.pause")}
          </button>
          <button
            type="button"
            onClick={() => void resume()}
            disabled={!paused || busy !== null}
            className="inline-flex h-9 items-center gap-1.5 rounded-md border border-line px-3 text-sm disabled:opacity-50"
          >
            <Play aria-hidden="true" className="size-4" />
            {t("sim.resume")}
          </button>
          <button
            type="button"
            onClick={() => void stop()}
            disabled={!active || busy !== null}
            className="inline-flex h-9 items-center gap-1.5 rounded-md border border-line px-3 text-sm disabled:opacity-50"
          >
            <Square aria-hidden="true" className="size-4" />
            {t("sim.stop")}
          </button>
          <button
            type="button"
            onClick={() => void reset()}
            disabled={active || busy !== null}
            className="inline-flex h-9 items-center gap-1.5 rounded-md border border-line px-3 text-sm disabled:opacity-50"
          >
            <RotateCcw aria-hidden="true" className="size-4" />
            {t("sim.reset")}
          </button>
        </div>

        {status ? (
          <div className="grid gap-3 lg:grid-cols-2" data-slot="simulation-status">
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
              <dt className="text-muted-foreground">{t("sim.state")}</dt>
              <dd className="font-medium capitalize" data-testid="sim-state">
                {state}
              </dd>
              <dt className="text-muted-foreground">{t("sim.run_id")}</dt>
              <dd className="font-mono text-[11px]" data-testid="sim-run-id">
                {status.run_id ?? "—"}
              </dd>
              <dt className="text-muted-foreground">{t("sim.scenario")}</dt>
              <dd>{status.scenario_id ?? "—"}</dd>
              <dt className="text-muted-foreground">{t("sim.virtual_clock")}</dt>
              <dd className="font-mono text-[11px]" data-testid="sim-clock">
                {formatVirtualClock(status.virtual_now)}
              </dd>
              <dt className="text-muted-foreground">{t("sim.speed")}</dt>
              <dd data-testid="sim-speed-value">{status.speed}x</dd>
              <dt className="text-muted-foreground">{t("sim.elapsed")}</dt>
              <dd>{formatDuration(status.elapsed_s)}</dd>
              <dt className="text-muted-foreground">{t("sim.nodes")}</dt>
              <dd>{status.active_nodes.join(", ") || "—"}</dd>
              <dt className="text-muted-foreground">{t("sim.provenance")}</dt>
              <dd>{status.provenance}</dd>
            </dl>

            <div className="flex flex-col gap-2 rounded-md border border-line p-2.5 text-xs">
              <div>
                <p className="mb-1 font-medium text-muted-foreground">{t("sim.pumps")}</p>
                <ul className="flex flex-col gap-1">
                  {Object.entries(status.pumps).map(([nodeId, pump]) => (
                    <li key={nodeId} className="flex items-center justify-between gap-2">
                      <span>{nodeId}</span>
                      <span className={pump.pump_on ? "text-status-warning-ink" : ""}>
                        {pump.pump_on ? t("sim.pump_on") : t("sim.pump_off")}
                        {pump.remaining_s !== null ? ` · ${Math.ceil(pump.remaining_s)}s` : ""}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
              {status.reservoir ? (
                <p>
                  {t("sim.reservoir")}: {status.reservoir.volume_l.toFixed(1)} L ·{" "}
                  {status.reservoir.level_pct.toFixed(1)}% · {t("sim.geometry")}:{" "}
                  {status.reservoir.geometry}
                </p>
              ) : null}
              {status.weather ? (
                <p>
                  {t("sim.weather")}: {status.weather.air_temp_c.toFixed(1)} °C ·{" "}
                  {status.weather.humidity_pct.toFixed(0)}% ·{" "}
                  {status.weather.rain_mm_per_hour.toFixed(1)} mm/h
                  {status.weather.heatwave ? ` · ${t("sim.heatwave")}` : ""}
                </p>
              ) : null}
            </div>
          </div>
        ) : null}

        <div className="flex flex-col gap-2" data-slot="simulation-faults">
          <p className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
            <TriangleAlert aria-hidden="true" className="size-3.5" />
            {t("sim.faults")}
          </p>
          {status && status.fault_timeline.length > 0 ? (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[11px]">
                <thead className="text-muted-foreground">
                  <tr>
                    <th className="py-1 pr-3">{t("sim.fault.type")}</th>
                    <th className="py-1 pr-3">{t("sim.fault.target")}</th>
                    <th className="py-1 pr-3">{t("sim.fault.start")}</th>
                    <th className="py-1 pr-3">{t("sim.fault.duration")}</th>
                    <th className="py-1 pr-3">{t("sim.fault.state")}</th>
                  </tr>
                </thead>
                <tbody>
                  {status.fault_timeline.map((fault) => (
                    <tr key={fault.id} className="border-t border-line">
                      <td className="py-1 pr-3 font-mono">{fault.type}</td>
                      <td className="py-1 pr-3">
                        {fault.node_id}
                        {fault.sensor ? ` / ${fault.sensor}` : ""}
                      </td>
                      <td className="py-1 pr-3 tabular-nums">{fault.start_s}s</td>
                      <td className="py-1 pr-3 tabular-nums">{fault.duration_s}s</td>
                      <td className="py-1 pr-3">
                        {fault.state ?? "scheduled"} · {t("sim.fault.simulated")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="text-[11px] text-muted-foreground">{t("sim.faults_none")}</p>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
