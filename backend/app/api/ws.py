"""Read-only WebSocket event stream at /ws.

Clients receive event envelopes only. The server ignores incoming client
messages; control operations stay on validated REST endpoints.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.app.event_bus import EventManager

LOG = logging.getLogger("samanvay.ws")

router = APIRouter()


@router.websocket("/ws")
async def websocket_stream(websocket: WebSocket) -> None:
    manager: EventManager | None = getattr(websocket.app.state, "event_manager", None)
    if manager is None:
        await websocket.close(code=1011)
        return

    client = await manager.connect(websocket)
    try:
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break
            LOG.debug("Ignored client message on read-only event stream")
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001 - one client must not affect the server
        LOG.exception("WebSocket receive failed")
    finally:
        await manager.disconnect(client)
