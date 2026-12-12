/**
 * WebSocket client for /ws with automatic reconnect and backoff.
 *
 * Only the events CP0 confirmed as implemented are handled. Malformed or
 * unknown payloads are dropped and logged, never thrown.
 */

import {
  IMPLEMENTED_EVENTS,
  type EventEnvelope,
  type ImplementedEventName,
} from "@/lib/types";

export const MAX_BACKOFF_MS = 15_000;
export const BASE_BACKOFF_MS = 1_000;

export function nextBackoffMs(attempt: number): number {
  const value = BASE_BACKOFF_MS * 2 ** Math.max(0, attempt);
  return Math.min(MAX_BACKOFF_MS, value);
}

function isImplementedEvent(name: unknown): name is ImplementedEventName {
  return typeof name === "string" && (IMPLEMENTED_EVENTS as readonly string[]).includes(name);
}

export function parseEnvelope(raw: unknown): EventEnvelope | null {
  if (typeof raw !== "string") {
    return null;
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return null;
  }

  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    return null;
  }

  const candidate = parsed as Partial<EventEnvelope>;
  if (!isImplementedEvent(candidate.event)) {
    return null;
  }
  if (typeof candidate.timestamp !== "number" || !Number.isFinite(candidate.timestamp)) {
    return null;
  }
  if (
    typeof candidate.data !== "object" ||
    candidate.data === null ||
    Array.isArray(candidate.data)
  ) {
    return null;
  }
  if (typeof candidate.event_id !== "number" || !Number.isSafeInteger(candidate.event_id)) {
    return null;
  }

  return {
    event_id: candidate.event_id,
    event: candidate.event,
    timestamp: candidate.timestamp,
    data: candidate.data,
  };
}

export interface StreamHandlers {
  onEvent: (envelope: EventEnvelope) => void;
  /** Called on every successful open, including reconnects: refetch here. */
  onOpen?: () => void;
  onClose?: () => void;
  onError?: (error: unknown) => void;
}

export interface StreamDeps {
  WebSocketImpl?: typeof WebSocket;
  setTimeoutImpl?: (handler: () => void, ms: number) => ReturnType<typeof setTimeout>;
  clearTimeoutImpl?: (handle: ReturnType<typeof setTimeout>) => void;
  onLog?: (message: string, detail?: unknown) => void;
}

export interface WorldStream {
  close: () => void;
  /** Current attempt counter, for tests and diagnostics. */
  attempts: () => number;
}

export function createWorldStream(
  url: string,
  handlers: StreamHandlers,
  deps: StreamDeps = {},
): WorldStream {
  const WebSocketImpl = deps.WebSocketImpl ?? (typeof WebSocket === "undefined" ? null : WebSocket);
  const setTimeoutImpl = deps.setTimeoutImpl ?? ((handler, ms) => setTimeout(handler, ms));
  const clearTimeoutImpl = deps.clearTimeoutImpl ?? ((handle) => clearTimeout(handle));
  const log = deps.onLog ?? (() => {});

  let socket: WebSocket | null = null;
  let attempt = 0;
  let closed = false;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;

  if (!WebSocketImpl) {
    log("WebSocket is not available in this environment");
    return { close: () => {}, attempts: () => attempt };
  }

  const clearRetry = () => {
    if (retryTimer !== null) {
      clearTimeoutImpl(retryTimer);
      retryTimer = null;
    }
  };

  const connect = () => {
    if (closed) {
      return;
    }

    let next: WebSocket;
    try {
      next = new WebSocketImpl(url);
    } catch (error) {
      log("WebSocket construction failed", error);
      handlers.onError?.(error);
      scheduleReconnect();
      return;
    }

    socket = next;

    next.onopen = () => {
      attempt = 0;
      log("WebSocket connected");
      handlers.onOpen?.();
    };

    next.onmessage = (message: MessageEvent) => {
      const envelope = parseEnvelope(message.data);
      if (envelope === null) {
        log("Ignored unsupported or malformed event");
        return;
      }
      try {
        handlers.onEvent(envelope);
      } catch (error) {
        log("Event handler failed", error);
      }
    };

    next.onerror = (event: Event) => {
      handlers.onError?.(event);
    };

    next.onclose = () => {
      socket = null;
      handlers.onClose?.();
      scheduleReconnect();
    };
  };

  const scheduleReconnect = () => {
    if (closed) {
      return;
    }
    const delay = nextBackoffMs(attempt);
    attempt += 1;
    log(`Reconnecting in ${delay} ms`, { attempt });
    clearRetry();
    retryTimer = setTimeoutImpl(() => {
      retryTimer = null;
      connect();
    }, delay);
  };

  connect();

  return {
    close: () => {
      closed = true;
      clearRetry();
      if (socket) {
        socket.onclose = null;
        socket.onmessage = null;
        socket.onerror = null;
        socket.onopen = null;
        try {
          socket.close();
        } catch (error) {
          log("WebSocket close failed", error);
        }
        socket = null;
      }
    },
    attempts: () => attempt,
  };
}
