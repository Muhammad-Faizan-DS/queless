"""In-process async Server-Sent Events (SSE) event bus for live queue updates."""

import asyncio
import json
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Dict, Optional, Set


class QueueEventBus:
    """Lightweight async pub/sub event bus broadcasting live queue and token updates."""

    def __init__(self) -> None:
        self._subscribers: Set[asyncio.Queue[Dict[str, Any]]] = set()

    def publish(
        self,
        event_type: str,
        *,
        branch_id: Optional[int] = None,
        queue_id: Optional[int] = None,
        token_id: Optional[int] = None,
        payload: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Broadcast an event to all active SSE subscribers without blocking."""
        message: Dict[str, Any] = {
            "event": event_type,
            "branch_id": branch_id,
            "queue_id": queue_id,
            "token_id": token_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": payload or {},
        }
        stale: list[asyncio.Queue[Dict[str, Any]]] = []
        for q in list(self._subscribers):
            try:
                q.put_nowait(message)
            except asyncio.QueueFull:
                stale.append(q)
        for q in stale:
            self._subscribers.discard(q)

    async def subscribe(
        self,
        *,
        branch_id: Optional[int] = None,
        queue_id: Optional[int] = None,
        keepalive_seconds: int = 25,
    ) -> AsyncGenerator[str, None]:
        """Yield SSE-formatted frames filtered by optional branch_id or queue_id."""
        subscriber_queue: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(maxsize=100)
        self._subscribers.add(subscriber_queue)
        try:
            # Initial connection handshake frame
            yield f"event: connected\ndata: {json.dumps({'status': 'live', 'branch_id': branch_id, 'queue_id': queue_id})}\n\n"
            while True:
                try:
                    msg = await asyncio.wait_for(subscriber_queue.get(), timeout=keepalive_seconds)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue

                if branch_id is not None and msg.get("branch_id") != branch_id:
                    continue
                if queue_id is not None and msg.get("queue_id") != queue_id:
                    continue

                yield f"event: {msg['event']}\ndata: {json.dumps(msg)}\n\n"
        finally:
            self._subscribers.discard(subscriber_queue)


queue_event_bus = QueueEventBus()
