"""WebSocket 连接管理。M0 只管理活动连接，房间绑定在 M1 实现。"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import WebSocket


class ConnectionManager:
    """管理当前连接，并提供单连接发送和广播能力。"""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections.add(websocket)

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(websocket)

    async def send_json(self, websocket: WebSocket, message: dict[str, Any]) -> None:
        await asyncio.wait_for(websocket.send_json(message), timeout=1.5)

    async def broadcast(self, message: dict[str, Any]) -> None:
        """向所有当前连接广播；发送失败的连接会被移除。"""
        async with self._lock:
            connections = tuple(self._connections)

        failed: list[WebSocket] = []
        for websocket in connections:
            try:
                await websocket.send_json(message)
            except Exception:
                failed.append(websocket)

        if failed:
            async with self._lock:
                for websocket in failed:
                    self._connections.discard(websocket)

    async def connection_count(self) -> int:
        async with self._lock:
            return len(self._connections)


manager = ConnectionManager()
