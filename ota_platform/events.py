from __future__ import annotations

import asyncio
from collections import deque
from typing import Any

from .models import utc_now


class EventBus:
    def __init__(self, history_limit: int = 500) -> None:
        self._history: deque[dict[str, Any]] = deque(maxlen=history_limit)
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def publish(self, event: dict[str, Any]) -> dict[str, Any]:
        payload = {"timestamp": utc_now().isoformat(), **event}
        self._history.append(payload)
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(payload)
            except Exception:
                self._subscribers.discard(queue)
        return payload

    def history(self) -> list[dict[str, Any]]:
        return list(self._history)

    async def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(queue)
