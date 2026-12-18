"""Central asynchronous WebSocket event manager.

One manager instance per application broadcasts events to every connected
dashboard client. Producers (MQTT ingest, the state broadcaster, future
engines) call `publish()`, which is safe from any thread.

Event envelope (separate from the frozen MQTT contract v1.0):

    {"event_id": 42, "event": "reading", "timestamp": 1797060000.0, "data": {...}}

`event_id` counts from 1 for this running backend instance and resets on
restart. `timestamp` is UTC Unix epoch seconds.

Client delivery: every client has its own bounded queue and one sender task.
A client whose queue is full is removed and closed, so it cannot slow down
other clients or the MQTT network thread.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket
from pydantic import BaseModel, ConfigDict

from backend.app.api.models import MqttSnapshot, WorldSnapshot
from backend.app.state import WorldState

LOG = logging.getLogger("samanvay.events")

QUEUE_SIZE = 100
STATE_INTERVAL_S = 2.0

CLOSE_GOING_AWAY = 1001
CLOSE_TRY_AGAIN_LATER = 1013

#: Exact event names this backend may broadcast. Future milestones publish
#: these names through the same manager; none are generated today.
EVENT_TYPES: frozenset[str] = frozenset(
    {
        "state_update",
        "reading",
        "decision",
        "command",
        "ack",
        "command_update",
        "advice_new",
        "advice_update",
        "alert",
        "alert_update",
        "urgency_update",
        "allocation_preview",
        "node_status",
        "mode_change",
        "pack_change",
        "bench_progress",
        "sim_state",
        "sim_started",
        "sim_paused",
        "sim_resumed",
        "sim_stopped",
        "sim_fault",
        "sim_reset",
        "safety_result",
        "safety_alert",
        "control_mode_changed",
        "drought_mode_changed",
        "reservoir_forecast_update",
        "weather_update",
        "kill_switch_activated",
        "kill_switch_released",
        "kill_switch_stop_update",
    }
)


class EventEnvelope(BaseModel):
    """One broadcast event. JSON-compatible on purpose."""

    model_config = ConfigDict(frozen=True)

    event_id: int
    event: str
    timestamp: float
    data: dict[str, Any]


@dataclass
class _Client:
    client_id: int
    websocket: WebSocket
    queue: asyncio.Queue[EventEnvelope]
    sender: asyncio.Task | None = field(default=None)


class EventManager:
    """Owns WebSocket clients, their queues and the state broadcaster."""

    def __init__(
        self,
        state: WorldState,
        *,
        mqtt_provider: Callable[[], MqttSnapshot] | None = None,
        clock: Callable[[], float] = time.time,
        queue_size: int = QUEUE_SIZE,
        state_interval_s: float = STATE_INTERVAL_S,
    ) -> None:
        if queue_size < 1:
            raise ValueError("queue_size must be at least 1")
        if state_interval_s <= 0:
            raise ValueError("state_interval_s must be positive")
        self.state = state
        self.mqtt_provider = mqtt_provider or (lambda: MqttSnapshot(connected=False))
        self.clock = clock
        self.queue_size = queue_size
        self.state_interval_s = state_interval_s

        self._loop: asyncio.AbstractEventLoop | None = None
        self._clients: dict[int, _Client] = {}
        self._client_seq = 0
        self._event_id = 0
        self._state_task: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()
        self._stopping = False
        self._publish_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------
    @property
    def client_count(self) -> int:
        return len(self._clients)

    @property
    def running(self) -> bool:
        return self._loop is not None and not self._stopping

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    async def start(self) -> None:
        """Register the loop and start the two-second state broadcaster."""
        self._loop = asyncio.get_running_loop()
        self._stopping = False
        if self._state_task is not None and not self._state_task.done():
            LOG.debug("State broadcaster is already running")
            return
        self._state_task = asyncio.create_task(
            self._state_loop(), name="samanvay-state-broadcast"
        )
        LOG.info(
            "WebSocket event manager started (state interval %.2fs, queue %s)",
            self.state_interval_s,
            self.queue_size,
        )

    async def stop(self) -> None:
        """Stop the broadcaster and close every client cleanly."""
        self._stopping = True
        task, self._state_task = self._state_task, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

        clients = list(self._clients.values())
        self._clients.clear()
        for client in clients:
            self._cancel_sender(client)
            with contextlib.suppress(Exception):
                await client.websocket.close(code=CLOSE_GOING_AWAY)

        pending = list(self._tasks)
        self._tasks.clear()
        for extra in pending:
            extra.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

        self._loop = None
        LOG.info("WebSocket event manager stopped (connections closed: %s)", len(clients))

    # ------------------------------------------------------------------
    # Connection handling
    # ------------------------------------------------------------------
    async def connect(self, websocket: WebSocket) -> _Client:
        """Accept one client, queue its snapshot, then start its sender."""
        loop = asyncio.get_running_loop()
        if self._loop is not None and self._loop is not loop:
            LOG.warning("Event manager loop changed; using the current running loop")
        self._loop = loop

        await websocket.accept()
        self._client_seq += 1
        client = _Client(
            client_id=self._client_seq,
            websocket=websocket,
            queue=asyncio.Queue(maxsize=self.queue_size),
        )
        # Queue the snapshot before the client can receive broadcasts, so it
        # is always first, and without holding any lock over network I/O.
        client.queue.put_nowait(self._snapshot_envelope())
        client.sender = asyncio.create_task(
            self._sender(client), name=f"samanvay-ws-sender-{client.client_id}"
        )
        self._clients[client.client_id] = client
        LOG.info(
            "WebSocket client connected: id=%s count=%s", client.client_id, self.client_count
        )
        return client

    async def disconnect(self, client: _Client) -> None:
        """Remove one client. Safe to call more than once."""
        if self._clients.pop(client.client_id, None) is None:
            return
        sender = client.sender
        self._cancel_sender(client)
        if sender is not None and not sender.done():
            with contextlib.suppress(asyncio.CancelledError):
                await sender
        LOG.info(
            "WebSocket client disconnected: id=%s count=%s",
            client.client_id,
            self.client_count,
        )

    async def _sender(self, client: _Client) -> None:
        """Deliver queued envelopes in order. One task per client."""
        try:
            while True:
                envelope = await client.queue.get()
                await client.websocket.send_json(envelope.model_dump())
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a broken client must not stop others
            LOG.info("WebSocket send failed for client %s; removing it", client.client_id)
            self._clients.pop(client.client_id, None)
            client.sender = None
            with contextlib.suppress(Exception):
                await client.websocket.close()

    def _cancel_sender(self, client: _Client) -> None:
        sender, client.sender = client.sender, None
        if sender is None or sender.done():
            return
        try:
            current = asyncio.current_task()
        except RuntimeError:
            current = None
        if sender is not current:
            sender.cancel()

    # ------------------------------------------------------------------
    # Publishing
    # ------------------------------------------------------------------
    def publish(self, event: str, data: Mapping[str, Any]) -> bool:
        """Queue one event for every client. Thread-safe.

        May be called from the Paho network thread or any other thread. The
        payload is copied, and the event is delivered on the event loop.
        Returns False when the event name is not supported or the manager is
        not running.
        """
        if event not in EVENT_TYPES:
            LOG.error("Invalid event payload: unsupported event name %r", event)
            return False
        payload = dict(data)
        with self._publish_lock:
            loop = self._loop
            if loop is None or loop.is_closed() or self._stopping:
                LOG.debug("Event %s dropped: event manager is not running", event)
                return False
            try:
                loop.call_soon_threadsafe(self._dispatch, event, payload)
            except RuntimeError:
                LOG.debug("Event %s dropped: event loop is closed", event)
                return False
        return True

    def _dispatch(self, event: str, data: dict[str, Any]) -> None:
        """Runs on the event loop. One consistent order for all clients."""
        if self._stopping:
            return
        self._event_id += 1
        envelope = EventEnvelope(
            event_id=self._event_id,
            event=event,
            timestamp=float(self.clock()),
            data=data,
        )
        slow: list[_Client] = []
        for client in list(self._clients.values()):
            try:
                client.queue.put_nowait(envelope)
            except asyncio.QueueFull:
                slow.append(client)
        for client in slow:
            LOG.warning(
                "Queue overflow for WebSocket client %s (size %s); removing slow client",
                client.client_id,
                self.queue_size,
            )
            self._remove_slow_client(client)
        LOG.debug(
            "Broadcast %s event %s to %s clients",
            event,
            envelope.event_id,
            self.client_count,
        )

    def _remove_slow_client(self, client: _Client) -> None:
        self._clients.pop(client.client_id, None)
        self._cancel_sender(client)
        loop = self._loop
        if loop is None:
            return
        task = loop.create_task(self._close_slow_client(client))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _close_slow_client(self, client: _Client) -> None:
        LOG.info("Closing slow WebSocket client %s", client.client_id)
        with contextlib.suppress(Exception):
            await client.websocket.close(code=CLOSE_TRY_AGAIN_LATER)

    # ------------------------------------------------------------------
    # Snapshots
    # ------------------------------------------------------------------
    def snapshot(self) -> WorldSnapshot:
        return self.state.snapshot(mqtt=self.mqtt_provider())

    def _snapshot_envelope(self) -> EventEnvelope:
        self._event_id += 1
        return EventEnvelope(
            event_id=self._event_id,
            event="state_update",
            timestamp=float(self.clock()),
            data=self.snapshot().model_dump(),
        )

    async def _state_loop(self) -> None:
        interval = self.state_interval_s
        LOG.info("State broadcaster started (interval %.2fs)", interval)
        try:
            while not self._stopping:
                await asyncio.sleep(interval)
                if self._stopping:
                    break
                self.publish("state_update", self.snapshot().model_dump())
        except asyncio.CancelledError:
            LOG.info("State broadcaster stopped")
            raise
