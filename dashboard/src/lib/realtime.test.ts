import { describe, expect, it, vi } from "vitest";

import { createWorldStream, MAX_BACKOFF_MS, nextBackoffMs, parseEnvelope } from "@/lib/realtime";

describe("parseEnvelope", () => {
  it("accepts an implemented event with a valid envelope", () => {
    const raw = JSON.stringify({
      event_id: 7,
      event: "reading",
      timestamp: 1797060000,
      data: { node_id: "farm_a", metric: "soil_raw", value: 2310, unit: "adc", quality: "raw" },
    });

    expect(parseEnvelope(raw)?.event).toBe("reading");
  });

  it("ignores events that are not implemented", () => {
    const raw = JSON.stringify({
      event_id: 1,
      event: "bench_progress",
      timestamp: 1,
      data: { percent: 10 },
    });

    expect(parseEnvelope(raw)).toBeNull();
  });

  it("ignores malformed payloads without throwing", () => {
    expect(parseEnvelope("not json")).toBeNull();
    expect(parseEnvelope("null")).toBeNull();
    expect(parseEnvelope(JSON.stringify({ event: "reading" }))).toBeNull();
    expect(parseEnvelope(JSON.stringify({ event: "reading", timestamp: "x", data: {} }))).toBeNull();
    expect(parseEnvelope(JSON.stringify({ event_id: 1, event: "reading", timestamp: 1, data: null }))).toBeNull();
    expect(parseEnvelope(JSON.stringify({ event_id: 1, event: "reading", timestamp: 1, data: [] }))).toBeNull();
    expect(parseEnvelope(JSON.stringify([]))).toBeNull();
    expect(parseEnvelope(undefined)).toBeNull();
  });
});

describe("backoff", () => {
  it("doubles and caps", () => {
    expect(nextBackoffMs(0)).toBe(1000);
    expect(nextBackoffMs(1)).toBe(2000);
    expect(nextBackoffMs(3)).toBe(8000);
    expect(nextBackoffMs(10)).toBe(MAX_BACKOFF_MS);
  });
});

class FakeSocket {
  static instances: FakeSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: ((event: unknown) => void) | null = null;
  closed = false;

  constructor(readonly url: string) {
    FakeSocket.instances.push(this);
  }

  open() {
    this.onopen?.();
  }

  message(data: string) {
    this.onmessage?.({ data });
  }

  drop() {
    this.onclose?.();
  }

  close() {
    this.closed = true;
  }
}

describe("createWorldStream", () => {
  it("reconnects with backoff and refetches on every open", () => {
    FakeSocket.instances = [];
    const timers: Array<() => void> = [];
    const onOpen = vi.fn();
    const onClose = vi.fn();
    const onEvent = vi.fn();

    const stream = createWorldStream(
      "ws://127.0.0.1:8000/ws",
      { onOpen, onClose, onEvent },
      {
        WebSocketImpl: FakeSocket as unknown as typeof WebSocket,
        setTimeoutImpl: (handler) => {
          timers.push(handler);
          return 0 as unknown as ReturnType<typeof setTimeout>;
        },
        clearTimeoutImpl: () => {},
      },
    );

    expect(FakeSocket.instances).toHaveLength(1);
    FakeSocket.instances[0].open();
    expect(onOpen).toHaveBeenCalledTimes(1);

    FakeSocket.instances[0].drop();
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(timers).toHaveLength(1);

    timers[0]();
    expect(FakeSocket.instances).toHaveLength(2);

    FakeSocket.instances[1].open();
    expect(onOpen).toHaveBeenCalledTimes(2);

    FakeSocket.instances[1].message(
      JSON.stringify({
        event_id: 2,
        event: "state_update",
        timestamp: 1797060000,
        data: { timestamp: 1797060000, farms: [] },
      }),
    );
    expect(onEvent).toHaveBeenCalledTimes(1);

    // Unknown and malformed events are dropped, not thrown.
    FakeSocket.instances[1].message(JSON.stringify({ event_id: 3, event: "unknown_event", timestamp: 1, data: {} }));
    FakeSocket.instances[1].message("{broken");
    expect(onEvent).toHaveBeenCalledTimes(1);

    stream.close();
    expect(FakeSocket.instances[1].closed).toBe(true);
  });

  it("stops reconnecting after close", () => {
    FakeSocket.instances = [];
    const timers: Array<() => void> = [];

    const stream = createWorldStream(
      "ws://127.0.0.1:8000/ws",
      { onEvent: vi.fn() },
      {
        WebSocketImpl: FakeSocket as unknown as typeof WebSocket,
        setTimeoutImpl: (handler) => {
          timers.push(handler);
          return 0 as unknown as ReturnType<typeof setTimeout>;
        },
        clearTimeoutImpl: () => {},
      },
    );

    stream.close();
    FakeSocket.instances[0].drop();
    expect(timers).toHaveLength(0);
  });
});
