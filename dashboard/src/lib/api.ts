/**
 * REST client for the Samanvay backend.
 *
 * The base URL always comes from NEXT_PUBLIC_BACKEND_URL. There is no hardcoded
 * fallback host: when the variable is missing every call fails with a clear
 * error and the UI shows an honest unavailable state.
 */

import type {
  ActuationStatus,
  AlertCounts,
  AlertRecord,
  AllocationPreview,
  AlertsResponse,
  CommandRecord,
  ControlHistory,
  ControlManualResponse,
  ControlStatus,
  ForecastEvaluationResponse,
  ForecastExportKind,
  ForecastProvenance,
  ForecastResponse,
  ForecastSnapshotsResponse,
  ReservoirForecast,
  SafetyEvaluationQuery,
  CommandsResponse,
  AnalyticsEventsResponse,
  HealthResponse,
  NodeListResponse,
  NodeStatusResponse,
  ReadingRecord,
  SeriesResponse,
  SafetyEvaluation,
  SafetyEvaluationsResponse,
  SafetyStatus,
  SimScenariosResponse,
  SimStatus,
  UrgencyPayload,
  WorldSnapshot,
} from "@/lib/types";

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status?: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function backendBaseUrl(): string | null {
  const raw = process.env.NEXT_PUBLIC_BACKEND_URL?.trim();
  if (!raw) {
    return null;
  }
  return raw.replace(/\/+$/, "");
}

export function websocketUrl(): string | null {
  const base = backendBaseUrl();
  if (!base) {
    return null;
  }
  return `${base.replace(/^http/, "ws")}/ws`;
}

const TIMEOUT_MS = 8000;

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const base = backendBaseUrl();
  if (!base) {
    throw new ApiError(
      "BACKEND_URL_MISSING",
      "NEXT_PUBLIC_BACKEND_URL is not set, so the backend cannot be reached.",
    );
  }

  const timeout = AbortSignal.timeout(TIMEOUT_MS);
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout;

  let response: Response;
  try {
    response = await fetch(`${base}${path}`, {
      signal: combined,
      cache: "no-store",
      headers: { Accept: "application/json" },
    });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Network request failed";
    throw new ApiError("NETWORK_ERROR", message);
  }

  if (!response.ok) {
    throw await errorFromResponse(response);
  }

  return (await response.json()) as T;
}

async function errorFromResponse(response: Response): Promise<ApiError> {
  try {
    const body = (await response.json()) as { error?: unknown; code?: unknown };
    return new ApiError(
      typeof body.code === "string" ? body.code : `HTTP_${response.status}`,
      typeof body.error === "string" ? body.error : `Request failed with ${response.status}`,
      response.status,
    );
  } catch {
    return new ApiError(
      `HTTP_${response.status}`,
      `Request failed with ${response.status}`,
      response.status,
    );
  }
}

async function sendJson<T>(
  method: "POST",
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const base = backendBaseUrl();
  if (!base) {
    throw new ApiError(
      "BACKEND_URL_MISSING",
      "NEXT_PUBLIC_BACKEND_URL is not set, so the backend cannot be reached.",
    );
  }

  const timeout = AbortSignal.timeout(TIMEOUT_MS);
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout;

  let response: Response;
  try {
    response = await fetch(`${base}${path}`, {
      method,
      signal: combined,
      cache: "no-store",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Network request failed";
    throw new ApiError("NETWORK_ERROR", message);
  }

  if (!response.ok) {
    throw await errorFromResponse(response);
  }
  return (await response.json()) as T;
}

export function fetchHealth(signal?: AbortSignal) {
  return getJson<HealthResponse>("/api/health", signal);
}

export function fetchState(signal?: AbortSignal) {
  return getJson<WorldSnapshot>("/api/state", signal);
}

export function fetchNodes(signal?: AbortSignal) {
  return getJson<NodeListResponse>("/api/nodes", signal);
}

export interface ReadingsQuery {
  nodeId?: string;
  metric?: string;
  limit?: number;
  since?: number;
}

export interface SeriesQuery {
  nodeId: string;
  metric: string;
  start: number;
  end: number;
  bucketSeconds?: number;
  limit?: number;
}

export function fetchSeries(query: SeriesQuery, signal?: AbortSignal) {
  const params = new URLSearchParams({
    node_id: query.nodeId,
    metric: query.metric,
    start: String(Math.round(query.start)),
    end: String(Math.round(query.end)),
    limit: String(query.limit ?? 1200),
  });
  params.set("bucket_seconds", String(query.bucketSeconds ?? 0));
  return getJson<SeriesResponse>(`/api/analytics/series?${params.toString()}`, signal);
}

export interface EventQuery {
  start: number;
  end: number;
  nodeId?: string;
  limit?: number;
}

export function fetchAnalyticsEvents(query: EventQuery, signal?: AbortSignal) {
  const params = new URLSearchParams({
    start: String(Math.round(query.start)),
    end: String(Math.round(query.end)),
    limit: String(query.limit ?? 200),
  });
  if (query.nodeId) {
    params.set("node_id", query.nodeId);
  }
  return getJson<AnalyticsEventsResponse>(`/api/analytics/events?${params.toString()}`, signal);
}

export interface AlertQuery {
  status?: "active" | "acknowledged" | "resolved" | "open";
  severity?: "critical" | "warning" | "info";
  nodeId?: string;
  limit?: number;
}

export function fetchAlerts(query: AlertQuery = {}, signal?: AbortSignal) {
  const params = new URLSearchParams({ limit: String(query.limit ?? 100) });
  if (query.status) {
    params.set("status", query.status);
  }
  if (query.severity) {
    params.set("severity", query.severity);
  }
  if (query.nodeId) {
    params.set("node_id", query.nodeId);
  }
  return getJson<AlertsResponse>(`/api/alerts?${params.toString()}`, signal);
}

export function fetchAlertCounts(signal?: AbortSignal) {
  return getJson<AlertCounts>("/api/alerts/counts", signal);
}

export function fetchNodeStatus(signal?: AbortSignal) {
  return getJson<NodeStatusResponse>("/api/nodes/status", signal);
}

export function fetchUrgency(signal?: AbortSignal) {
  return getJson<UrgencyPayload>("/api/urgency", signal);
}

export function fetchAllocationPreview(signal?: AbortSignal) {
  return getJson<AllocationPreview>("/api/allocation/preview", signal);
}

export interface CommandQuery {
  nodeId?: string;
  lifecycleStatus?: string;
  limit?: number;
}

export function fetchCommands(query: CommandQuery = {}, signal?: AbortSignal) {
  const params = new URLSearchParams({ limit: String(query.limit ?? 50) });
  if (query.nodeId) {
    params.set("node_id", query.nodeId);
  }
  if (query.lifecycleStatus) {
    params.set("lifecycle_status", query.lifecycleStatus);
  }
  return getJson<CommandsResponse>(`/api/commands?${params.toString()}`, signal);
}

export function fetchCommand(cmdId: string, signal?: AbortSignal) {
  return getJson<CommandRecord>(`/api/commands/${encodeURIComponent(cmdId)}`, signal);
}

export function fetchActuationStatus(signal?: AbortSignal) {
  return getJson<ActuationStatus>("/api/actuation/status", signal);
}

export function acknowledgeAlert(alertId: string, actor?: string, signal?: AbortSignal) {
  return sendJson<AlertRecord>(
    "POST",
    `/api/alerts/${encodeURIComponent(alertId)}/acknowledge`,
    actor ? { actor } : {},
    signal,
  );
}

// =====================================
// SAFETY ENGINE (S-14, read-only)
// =====================================

export function fetchSafetyStatus(signal?: AbortSignal) {
  return getJson<SafetyStatus>("/api/safety/status", signal);
}

export function fetchSafetyEvaluations(
  query: SafetyEvaluationQuery = {},
  signal?: AbortSignal,
) {
  const params = new URLSearchParams({ limit: String(query.limit ?? 50) });
  if (query.nodeId) {
    params.set("node_id", query.nodeId);
  }
  if (query.outcome) {
    params.set("outcome", query.outcome);
  }
  if (query.commandId) {
    params.set("command_id", query.commandId);
  }
  return getJson<SafetyEvaluationsResponse>(
    `/api/safety/evaluations?${params.toString()}`,
    signal,
  );
}

export function fetchSafetyEvaluation(evaluationId: string, signal?: AbortSignal) {
  return getJson<SafetyEvaluation>(
    `/api/safety/evaluations/${encodeURIComponent(evaluationId)}`,
    signal,
  );
}

// =====================================
// SIMULATION CONTROL (S-13)
// =====================================

export function fetchSimStatus(signal?: AbortSignal) {
  return getJson<SimStatus>("/api/sim/status", signal);
}

export function fetchSimScenarios(signal?: AbortSignal) {
  return getJson<SimScenariosResponse>("/api/sim/scenarios", signal);
}

export function startSimulation(
  body: { scenario_id: string; seed?: number; speed?: number },
  signal?: AbortSignal,
) {
  return sendJson<SimStatus>("POST", "/api/sim/start", body, signal);
}

export function pauseSimulation(signal?: AbortSignal) {
  return sendJson<SimStatus>("POST", "/api/sim/pause", undefined, signal);
}

export function resumeSimulation(signal?: AbortSignal) {
  return sendJson<SimStatus>("POST", "/api/sim/resume", undefined, signal);
}

export function stopSimulation(signal?: AbortSignal) {
  return sendJson<SimStatus>("POST", "/api/sim/stop", undefined, signal);
}

export function resetSimulation(signal?: AbortSignal) {
  return sendJson<SimStatus>("POST", "/api/sim/reset", undefined, signal);
}

export function setSimulationSpeed(speed: number, signal?: AbortSignal) {
  return sendJson<SimStatus>("POST", "/api/sim/speed", { speed }, signal);
}

// =====================================
// CONTROL PLANE (S-15)
// =====================================

export function fetchForecastProvenance(signal?: AbortSignal) {
  return getJson<ForecastProvenance>("/api/forecast/provenance", signal);
}

export function fetchForecast(signal?: AbortSignal) {
  return getJson<ForecastResponse>("/api/forecast", signal);
}

export function fetchReservoirForecast(signal?: AbortSignal) {
  return getJson<ReservoirForecast>("/api/forecast/reservoir", signal);
}

export function fetchWeather(signal?: AbortSignal) {
  return getJson<import("@/lib/types").WeatherData>("/api/weather", signal);
}

export interface ForecastEvaluationQuery {
  farmId?: string;
  horizonMinutes?: 30 | 60;
  start?: number;
  end?: number;
  limit?: number;
}

export function fetchForecastSnapshots(
  query: ForecastEvaluationQuery = {},
  signal?: AbortSignal,
) {
  const params = new URLSearchParams();
  if (query.farmId) params.set("farm_id", query.farmId);
  if (query.horizonMinutes) params.set("horizon_minutes", String(query.horizonMinutes));
  if (query.start !== undefined) params.set("start", String(Math.round(query.start)));
  if (query.end !== undefined) params.set("end", String(Math.round(query.end)));
  params.set("limit", String(query.limit ?? 500));
  return getJson<ForecastSnapshotsResponse>(
    `/api/forecast/snapshots?${params.toString()}`,
    signal,
  );
}

export function fetchForecastEvaluation(
  query: ForecastEvaluationQuery = {},
  signal?: AbortSignal,
) {
  const params = new URLSearchParams();
  if (query.farmId) params.set("farm_id", query.farmId);
  if (query.horizonMinutes) params.set("horizon_minutes", String(query.horizonMinutes));
  if (query.start !== undefined) params.set("start", String(Math.round(query.start)));
  if (query.end !== undefined) params.set("end", String(Math.round(query.end)));
  params.set("limit", String(query.limit ?? 1000));
  return getJson<ForecastEvaluationResponse>(
    `/api/forecast/evaluation?${params.toString()}`,
    signal,
  );
}

export interface ForecastExportQuery {
  kind: ForecastExportKind;
  farmId: string;
  horizonMinutes?: 30 | 60;
  rangeMinutes?: number;
}

export async function fetchForecastExport(
  query: ForecastExportQuery,
  signal?: AbortSignal,
): Promise<{ blob: Blob; filename: string }> {
  const base = backendBaseUrl();
  if (!base) {
    throw new ApiError(
      "BACKEND_URL_MISSING",
      "NEXT_PUBLIC_BACKEND_URL is not set, so the backend cannot be reached.",
    );
  }
  const params = new URLSearchParams({ kind: query.kind, farm_id: query.farmId });
  if (query.horizonMinutes) params.set("horizon_minutes", String(query.horizonMinutes));
  if (query.rangeMinutes) params.set("range_minutes", String(query.rangeMinutes));
  const timeout = AbortSignal.timeout(TIMEOUT_MS);
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout;
  let response: Response;
  try {
    response = await fetch(`${base}/api/forecast/export?${params.toString()}`, {
      signal: combined,
      cache: "no-store",
      headers: { Accept: "image/png" },
    });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Network request failed";
    throw new ApiError("NETWORK_ERROR", message);
  }
  if (!response.ok) {
    throw await errorFromResponse(response);
  }
  const blob = await response.blob();
  const headerName = response.headers.get("X-Export-Filename");
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = disposition.match(/filename="?([^";]+)"?/);
  const filename =
    headerName ?? match?.[1] ?? `s18_${query.kind}_${query.farmId}.png`;
  return { blob, filename };
}

export async function downloadForecastExport(query: ForecastExportQuery) {
  const result = await fetchForecastExport(query);
  if (
    typeof window !== "undefined" &&
    typeof URL.createObjectURL === "function"
  ) {
    const url = URL.createObjectURL(result.blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = result.filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return result;
}

export function fetchControlState(signal?: AbortSignal) {
  return getJson<ControlStatus>("/api/control/state", signal);
}

export function fetchControlHistory(signal?: AbortSignal) {
  return getJson<ControlHistory>("/api/control/history", signal);
}

export function changeOperatingMode(
  body: { mode: string; reason?: string; actor?: string },
  signal?: AbortSignal,
) {
  return sendJson<ControlStatus>("POST", "/api/control/mode", body, signal);
}

export function requestManualCommand(
  body: { node_id: string; duration_s: number; request_id: string; actor?: string; reason?: string },
  signal?: AbortSignal,
) {
  return sendJson<ControlManualResponse>("POST", "/api/control/manual", body, signal);
}

export function activateKillSwitch(
  body: { confirm: boolean; reason?: string; actor?: string },
  signal?: AbortSignal,
) {
  return sendJson<ControlStatus>("POST", "/api/control/kill-switch/activate", body, signal);
}

export function releaseKillSwitch(
  body: { confirm: boolean; reason?: string; actor?: string },
  signal?: AbortSignal,
) {
  return sendJson<ControlStatus>("POST", "/api/control/kill-switch/release", body, signal);
}

export function deactivateDrought(
  body: { confirm: boolean; reason?: string; actor?: string },
  signal?: AbortSignal,
) {
  return sendJson<ControlStatus>("POST", "/api/control/drought/deactivate", body, signal);
}

// =====================================
// BENCHMARK (S-21)
// =====================================

export interface BenchResultsQuery {
  experimentId?: string;
  scenario?: string;
  policy?: string;
  seed?: number;
}

export function fetchBenchResults(query: BenchResultsQuery = {}, signal?: AbortSignal) {
  const params = new URLSearchParams();
  if (query.experimentId) params.set("experiment_id", query.experimentId);
  if (query.scenario) params.set("scenario", query.scenario);
  if (query.policy) params.set("policy", query.policy);
  if (query.seed !== undefined) params.set("seed", String(query.seed));
  const suffix = params.toString();
  return getJson<import("@/lib/types").BenchResultsResponse>(
    `/api/bench/results${suffix ? `?${suffix}` : ""}`,
    signal,
  );
}

export interface BenchRunBody {
  scenarios?: string[];
  scenario?: string;
  policies?: string[];
  policy?: string;
  seeds?: number[];
  seed?: number;
  duration_s?: number;
  speed?: number;
  rerun?: boolean;
  experiment_id?: string;
}

export function startBenchRun(body: BenchRunBody, signal?: AbortSignal) {
  return sendJson<import("@/lib/types").BenchRunStartResponse>(
    "POST",
    "/api/bench/run",
    body,
    signal,
  );
}

// =====================================
// AGENT GRAPH (S-22)
// =====================================

export function fetchAgentStatus(signal?: AbortSignal) {
  return getJson<import("@/lib/types").AgentGraphStatus>("/api/agents/status", signal);
}

export interface AgentDecisionsQuery {
  limit?: number;
  status?: string;
  mode?: string;
}

export function fetchAgentDecisions(query: AgentDecisionsQuery = {}, signal?: AbortSignal) {
  const params = new URLSearchParams();
  params.set("limit", String(query.limit ?? 50));
  if (query.status) params.set("status", query.status);
  if (query.mode) params.set("mode", query.mode);
  return getJson<import("@/lib/types").AgentDecisionListResponse>(
    `/api/agents/decisions?${params.toString()}`,
    signal,
  );
}

export function fetchAgentDecision(cycleId: string, signal?: AbortSignal) {
  return getJson<import("@/lib/types").AgentDecisionRecord>(
    `/api/agents/decisions/${encodeURIComponent(cycleId)}`,
    signal,
  );
}

export function runAgentCycle(
  body: { trigger?: string; cycle_id?: string } = {},
  signal?: AbortSignal,
) {
  return sendJson<import("@/lib/types").AgentDecisionRecord>(
    "POST",
    "/api/agents/run",
    body,
    signal,
  );
}

export function fetchReadings(query: ReadingsQuery = {}, signal?: AbortSignal) {
  const params = new URLSearchParams();
  if (query.nodeId) {
    params.set("node_id", query.nodeId);
  }
  if (query.metric) {
    params.set("metric", query.metric);
  }
  if (query.since !== undefined) {
    params.set("since", String(query.since));
  }
  params.set("limit", String(query.limit ?? 100));

  return getJson<ReadingRecord[]>(`/api/readings?${params.toString()}`, signal);
}
