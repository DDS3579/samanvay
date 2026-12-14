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
  CommandsResponse,
  AnalyticsEventsResponse,
  HealthResponse,
  NodeListResponse,
  NodeStatusResponse,
  ReadingRecord,
  SeriesResponse,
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
