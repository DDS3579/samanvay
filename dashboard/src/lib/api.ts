/**
 * REST client for the Samanvay backend.
 *
 * The base URL always comes from NEXT_PUBLIC_BACKEND_URL. There is no hardcoded
 * fallback host: when the variable is missing every call fails with a clear
 * error and the UI shows an honest unavailable state.
 */

import type {
  HealthResponse,
  NodeListResponse,
  ReadingRecord,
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
    throw new ApiError(`HTTP_${response.status}`, `Request failed with ${response.status}`, response.status);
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
