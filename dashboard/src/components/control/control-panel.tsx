"use client";

import { useMemo, useState } from "react";
import { AlertTriangle, Droplets, Gauge, Power, ShieldAlert } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useT, type TranslationKey } from "@/i18n";
import type { ControlStopRequest, OperatingModeName } from "@/lib/types";
import { cn } from "@/lib/utils";
import {
  selectControlBusy,
  selectControlError,
  selectControlPhase,
  selectControlStatus,
  selectLastManual,
  useControlStore,
} from "@/store/useControlStore";

const MODES: OperatingModeName[] = ["AUTO", "MANUAL", "OBSERVE"];

function modeKey(mode: string): TranslationKey {
  if (mode === "AUTO") return "control.mode.auto";
  if (mode === "MANUAL") return "control.mode.manual";
  return "control.mode.observe";
}

function modeDescriptionKey(mode: string): TranslationKey {
  if (mode === "AUTO") return "control.mode.auto_desc";
  if (mode === "MANUAL") return "control.mode.manual_desc";
  return "control.mode.observe_desc";
}

function stopStatusKey(status: string): TranslationKey {
  if (status === "CONFIRMED_STOPPED") return "control.kill.stop.confirmed";
  if (status === "ACKNOWLEDGED") return "control.kill.stop.acknowledged";
  if (status === "FAILED") return "control.kill.stop.failed";
  return "control.kill.stop.unconfirmed";
}

function stopStatusClass(status: string): string {
  if (status === "CONFIRMED_STOPPED") {
    return "border-status-healthy-border bg-status-healthy-bg text-status-healthy-ink";
  }
  if (status === "ACKNOWLEDGED") {
    return "border-status-warning-border bg-status-warning-bg text-status-warning-ink";
  }
  return "border-status-critical-border bg-status-critical-bg text-status-critical-ink";
}

function formatTime(epoch: number | null): string {
  if (epoch === null) return "—";
  return new Date(epoch * 1000).toISOString().replace("T", " ").slice(0, 19) + "Z";
}

function newRequestId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return `manual-${crypto.randomUUID()}`;
  }
  return `manual-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function StopRow({ item }: { item: ControlStopRequest }) {
  const { t } = useT();
  return (
    <li
      className="flex flex-wrap items-center gap-2 rounded border border-line bg-surface-muted/40 px-2 py-1 text-[11px]"
      data-stop-node={item.node_id}
      data-stop-status={item.status}
    >
      <span className="font-medium">{item.node_id}</span>
      <span className={cn("rounded border px-1.5 py-0.5 text-[10px] font-semibold", stopStatusClass(item.status))}>
        {t(stopStatusKey(item.status))}
      </span>
      {item.cmd_id ? <span className="font-mono text-[10px] text-muted-foreground">{item.cmd_id}</span> : null}
      {item.detail ? <span className="text-muted-foreground">{item.detail}</span> : null}
    </li>
  );
}

export function ControlPanel() {
  const { t } = useT();
  const status = useControlStore(selectControlStatus);
  const phase = useControlStore(selectControlPhase);
  const busy = useControlStore(selectControlBusy);
  const error = useControlStore(selectControlError);
  const lastManual = useControlStore(selectLastManual);
  const setMode = useControlStore((state) => state.setMode);
  const manual = useControlStore((state) => state.manual);
  const activate = useControlStore((state) => state.activate);
  const release = useControlStore((state) => state.release);
  const deactivateDrought = useControlStore((state) => state.deactivateDrought);

  const [confirmKill, setConfirmKill] = useState(false);
  const [confirmRelease, setConfirmRelease] = useState(false);
  const [confirmDrought, setConfirmDrought] = useState(false);
  const [selectedNode, setSelectedNode] = useState<string>("");
  const [durationText, setDurationText] = useState("20");
  const [requestId, setRequestId] = useState<string>("");

  const pumpNodes = useMemo(
    () => (status?.pumps ?? []).map((pump) => pump.node_id),
    [status],
  );
  const target = selectedNode || pumpNodes[0] || "";
  const duration = Number.parseInt(durationText, 10);
  const durationValid = Number.isInteger(duration) && duration >= 5 && duration <= 60;
  const mode = status?.mode.mode ?? "OBSERVE";
  const killActive = status?.kill_switch.active === true;
  const killUnknown = status?.kill_switch.state === "unknown";
  const manualAllowed = mode === "MANUAL" && !killActive && !killUnknown;

  if (status === null) {
    return (
      <Card data-slot="control-panel">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-sm">
            <Gauge aria-hidden="true" className="size-4" />
            {t("control.plane.title")}
          </CardTitle>
        </CardHeader>
        <CardContent>
          {phase === "error" || error ? (
            <p className="text-xs text-status-warning-ink">{t("control.plane.error")}</p>
          ) : (
            <Skeleton className="h-28 w-full" />
          )}
        </CardContent>
      </Card>
    );
  }

  const drought = status.drought;
  const kill = status.kill_switch;

  return (
    <Card data-slot="control-panel" data-simulation-only="true">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2 text-sm">
          <Gauge aria-hidden="true" className="size-4" />
          {t("control.plane.title")}
          <span className="rounded-full border border-status-warning-border bg-status-warning-bg px-2 py-0.5 text-[10px] font-semibold text-status-warning-ink">
            {t("control.plane.simulation_badge")}
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <p className="rounded-md border border-status-warning-border bg-status-warning-bg px-2.5 py-2 text-[11px] leading-relaxed text-status-warning-ink">
          {t("control.plane.simulation_note")}
        </p>
        {error ? (
          <p role="alert" className="rounded-md border border-status-critical-border bg-status-critical-bg px-2.5 py-2 text-[11px] text-status-critical-ink">
            {error}
          </p>
        ) : null}

        <section className="flex flex-col gap-2" aria-labelledby="control-mode-heading">
          <h3 id="control-mode-heading" className="text-xs font-semibold">
            {t("control.mode.title")}
          </h3>
          <div className="grid gap-2 sm:grid-cols-3" role="group" aria-label={t("control.mode.title")}>
            {MODES.map((item) => {
              const active = mode === item;
              return (
                <button
                  key={item}
                  type="button"
                  data-mode-option={item}
                  aria-pressed={active}
                  disabled={busy !== null}
                  onClick={() => {
                    if (!active) void setMode(item);
                  }}
                  className={cn(
                    "flex flex-col items-start gap-1 rounded-md border px-3 py-2 text-left text-xs transition-colors",
                    "focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
                    active
                      ? "border-brand bg-brand-soft font-semibold text-foreground"
                      : "border-line bg-surface-card hover:bg-surface-hover",
                  )}
                >
                  <span>{t(modeKey(item))}</span>
                  <span className="text-[10px] font-normal text-muted-foreground">
                    {t(modeDescriptionKey(item))}
                  </span>
                </button>
              );
            })}
          </div>
          <p className="text-[11px] text-muted-foreground" data-testid="control-mode-current">
            {t("control.mode.current", { mode: t(modeKey(mode)) })} ·{" "}
            {t("control.mode.changed", { time: formatTime(status.mode.changed_at) })}
          </p>
          <p className="text-[11px] text-muted-foreground">{t(modeDescriptionKey(mode))}</p>
        </section>

        <section
          className={cn(
            "flex flex-col gap-2 rounded-md border p-2.5",
            drought.active
              ? "border-status-warning-border bg-status-warning-bg/40"
              : "border-line",
          )}
          aria-labelledby="control-drought-heading"
          data-drought-active={drought.active ? "true" : "false"}
        >
          <h3 id="control-drought-heading" className="flex items-center gap-1.5 text-xs font-semibold">
            <Droplets aria-hidden="true" className="size-3.5" />
            {t("control.drought.title")}
            <span
              className={cn(
                "ml-auto rounded border px-1.5 py-0.5 text-[10px] font-semibold",
                drought.active
                  ? "border-status-warning-border bg-status-warning-bg text-status-warning-ink"
                  : "border-line bg-surface-muted text-muted-foreground",
              )}
            >
              {drought.active ? t("control.drought.active") : t("control.drought.inactive")}
            </span>
          </h3>
          <p className="text-[11px] text-muted-foreground">
            {drought.active
              ? t("control.drought.critical_only")
              : t("control.drought.inactive_note")}
          </p>
          {drought.active ? (
            <>
              <p className="text-[11px]">{drought.activation_reason}</p>
              <p className="text-[11px] text-muted-foreground">
                {t("control.drought.evidence", {
                  value:
                    typeof drought.evidence?.reservoir === "object" &&
                    drought.evidence?.reservoir !== null &&
                    "value" in (drought.evidence.reservoir as Record<string, unknown>)
                      ? String((drought.evidence.reservoir as Record<string, unknown>).value)
                      : "—",
                })}
              </p>
              <p className="text-[11px] text-muted-foreground">
                {t("control.drought.reserve", {
                  normal: drought.normal_reserve_floor_l ?? "—",
                  effective: drought.effective_reserve_floor_l ?? "—",
                })}
              </p>
              {!drought.configuration_complete ? (
                <p className="flex items-start gap-1.5 rounded border border-status-critical-border bg-status-critical-bg px-2 py-1 text-[11px] text-status-critical-ink">
                  <AlertTriangle aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
                  {t("control.drought.config_incomplete")}
                </p>
              ) : null}
              {confirmDrought ? (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={busy !== null}
                    onClick={() => {
                      void deactivateDrought("Operator deactivated drought mode");
                      setConfirmDrought(false);
                    }}
                    className="rounded-md border border-status-warning-border bg-status-warning-bg px-2.5 py-1 text-[11px] font-semibold text-status-warning-ink"
                  >
                    {t("control.drought.confirm_deactivate")}
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmDrought(false)}
                    className="rounded-md border border-line px-2.5 py-1 text-[11px]"
                  >
                    {t("common.close")}
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  disabled={busy !== null}
                  onClick={() => setConfirmDrought(true)}
                  className="self-start rounded-md border border-line px-2.5 py-1 text-[11px]"
                >
                  {t("control.drought.deactivate")}
                </button>
              )}
            </>
          ) : null}
        </section>

        <section
          id="kill-switch"
          className={cn(
            "flex flex-col gap-2 rounded-md border p-2.5",
            killActive
              ? "border-status-critical-border bg-status-critical-bg"
              : "border-line",
          )}
          aria-labelledby="control-kill-heading"
          data-kill-switch-state={kill.state}
        >
          <h3 id="control-kill-heading" className="flex items-center gap-1.5 text-xs font-semibold">
            <Power aria-hidden="true" className="size-3.5" />
            {t("control.kill.title")}
            <span
              className={cn(
                "ml-auto rounded border px-1.5 py-0.5 text-[10px] font-semibold",
                killActive
                  ? "border-status-critical-border bg-status-critical-bg text-status-critical-ink"
                  : killUnknown
                    ? "border-status-warning-border bg-status-warning-bg text-status-warning-ink"
                    : "border-status-healthy-border bg-status-healthy-bg text-status-healthy-ink",
              )}
            >
              {t(
                killActive
                  ? "control.kill.state.active"
                  : killUnknown
                    ? "control.kill.state.unknown"
                    : "control.kill.state.off",
              )}
            </span>
          </h3>
          <p className="text-[11px] leading-relaxed text-muted-foreground">
            {t("control.kill.software_note")}
          </p>
          {killActive ? (
            <>
              <p role="alert" className="flex items-start gap-1.5 text-[11px] font-semibold text-status-critical-ink">
                <ShieldAlert aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
                {t("control.kill.active_banner")}
              </p>
              <p className="text-[11px] text-muted-foreground">
                {t("control.kill.event", {
                  event: kill.event_id ?? "—",
                  time: formatTime(kill.activated_at),
                })}
              </p>
              <ul className="flex flex-col gap-1" aria-label={t("control.kill.stop_list")}>
                {kill.stop_requests.length === 0 ? (
                  <li className="text-[11px] text-status-critical-ink">
                    {t("control.kill.no_stop_requests")}
                  </li>
                ) : (
                  kill.stop_requests.map((item) => (
                    <StopRow key={`${item.node_id}-${item.request_id}`} item={item} />
                  ))
                )}
              </ul>
              <p className="text-[11px] text-muted-foreground">
                {kill.all_confirmed
                  ? t("control.kill.all_confirmed")
                  : t("control.kill.not_all_confirmed")}
              </p>
              {confirmRelease ? (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={busy !== null}
                    onClick={() => {
                      void release("Operator released the kill switch");
                      setConfirmRelease(false);
                    }}
                    className="rounded-md border border-status-critical-border bg-surface-card px-2.5 py-1 text-[11px] font-semibold"
                  >
                    {t("control.kill.confirm_release")}
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmRelease(false)}
                    className="rounded-md border border-line px-2.5 py-1 text-[11px]"
                  >
                    {t("common.close")}
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  disabled={busy !== null}
                  onClick={() => setConfirmRelease(true)}
                  className="self-start rounded-md border border-line px-2.5 py-1 text-[11px]"
                >
                  {t("control.kill.release")}
                </button>
              )}
            </>
          ) : (
            <>
              {killUnknown ? (
                <p className="text-[11px] text-status-warning-ink">
                  {t("control.kill.unknown_note")}
                </p>
              ) : null}
              {confirmKill ? (
                <div className="flex flex-col gap-2 rounded border border-status-critical-border bg-surface-card p-2">
                  <p className="text-[11px] font-medium">{t("control.kill.confirm_prompt")}</p>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={busy !== null}
                      onClick={() => {
                        void activate("Operator activated the software kill switch");
                        setConfirmKill(false);
                      }}
                      className="rounded-md border border-status-critical-border bg-status-critical-bg px-3 py-1.5 text-xs font-semibold text-status-critical-ink"
                    >
                      {t("control.kill.confirm_activate")}
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmKill(false)}
                      className="rounded-md border border-line px-3 py-1.5 text-xs"
                    >
                      {t("common.close")}
                    </button>
                  </div>
                </div>
              ) : (
                <button
                  type="button"
                  disabled={busy !== null}
                  onClick={() => setConfirmKill(true)}
                  className="inline-flex h-11 items-center justify-center gap-2 self-start rounded-md border border-status-critical-border bg-status-critical-bg px-4 text-sm font-semibold text-status-critical-ink focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
                >
                  <Power aria-hidden="true" className="size-4" />
                  {t("control.kill.activate")}
                </button>
              )}
            </>
          )}
        </section>

        <section className="flex flex-col gap-2" aria-labelledby="control-manual-heading">
          <h3 id="control-manual-heading" className="text-xs font-semibold">
            {t("control.manual.title")}
          </h3>
          <p className="text-[11px] text-muted-foreground">
            {manualAllowed ? t("control.manual.ready") : t("control.manual.blocked")}
          </p>
          <div className="grid gap-2 sm:grid-cols-2">
            <label className="flex flex-col gap-1 text-[11px]">
              <span className="text-muted-foreground">{t("control.manual.target")}</span>
              <select
                aria-label={t("control.manual.target")}
                value={target}
                disabled={!manualAllowed || busy !== null}
                onChange={(event) => setSelectedNode(event.target.value)}
                className="h-9 rounded-md border border-line bg-surface-card px-2 text-sm"
              >
                {pumpNodes.map((node) => (
                  <option key={node} value={node}>
                    {node}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-[11px]">
              <span className="text-muted-foreground">{t("control.manual.duration")}</span>
              <Input
                type="number"
                min={5}
                max={60}
                step={1}
                value={durationText}
                disabled={!manualAllowed || busy !== null}
                onChange={(event) => setDurationText(event.target.value)}
                aria-invalid={durationValid ? undefined : "true"}
                className="h-9 w-full font-mono tabular-nums"
              />
            </label>
          </div>
          <p className="text-[11px] text-muted-foreground">
            {t("control.manual.confirm_summary", {
              target: target || "—",
              seconds: durationValid ? duration : "—",
            })}
          </p>
          <button
            type="button"
            disabled={!manualAllowed || !durationValid || !target || busy !== null}
            onClick={() => {
              const id = requestId || newRequestId();
              setRequestId(id);
              void manual(target, duration, id).then((ok) => {
                if (ok) setRequestId("");
              });
            }}
            className="inline-flex h-10 items-center justify-center gap-2 self-start rounded-md border border-brand bg-brand px-4 text-sm font-medium text-white disabled:opacity-50"
          >
            {t("control.manual.submit")}
          </button>
          {lastManual ? (
            <div
              role="status"
              className="rounded-md border border-line bg-surface-muted/40 p-2 text-[11px]"
              data-manual-outcome={lastManual.safety_outcome ?? "NONE"}
            >
              <p className="font-medium">
                {t("control.manual.result", {
                  outcome: lastManual.safety_outcome ?? "—",
                  lifecycle: lastManual.lifecycle_status ?? "—",
                })}
              </p>
              {lastManual.blocked_reason ? (
                <p className="text-status-critical-ink">{lastManual.blocked_reason}</p>
              ) : null}
              <p className="text-muted-foreground">
                {t("control.manual.result_note")}
              </p>
            </div>
          ) : null}
        </section>
      </CardContent>
    </Card>
  );
}
