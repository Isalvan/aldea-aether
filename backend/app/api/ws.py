"""Gestor de conexiones WebSocket para sincronizar múltiples navegadores en vivo."""

from __future__ import annotations

import asyncio
from fastapi import WebSocket

from app.schemas import WSMessage


class ConnectionManager:
    """Hub WebSocket que difunde el estado autoritativo del mundo a todos los clientes."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    @property
    def connection_count(self) -> int:
        return len(self._connections)

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections.add(websocket)

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(websocket)

    async def send_message(self, websocket: WebSocket, message: WSMessage) -> bool:
        try:
            await websocket.send_text(message.model_dump_json())
            return True
        except Exception:
            await self.disconnect(websocket)
            return False

    async def broadcast(self, message: WSMessage) -> None:
        async with self._lock:
            clients = list(self._connections)
        if not clients:
            return

        payload = message.model_dump_json()

        async def _send(ws: WebSocket) -> WebSocket | None:
            try:
                await ws.send_text(payload)
                return None
            except Exception:
                return ws

        results = await asyncio.gather(*(_send(ws) for ws in clients), return_exceptions=False)
        stale = [ws for ws in results if ws is not None]
        if stale:
            async with self._lock:
                for ws in stale:
                    self._connections.discard(ws)

    async def close_all(self) -> None:
        async with self._lock:
            clients = list(self._connections)
            self._connections.clear()
        for ws in clients:
            try:
                await ws.close()
            except Exception:
                pass
