"""Gestor de conexiones WebSocket para sincronizar múltiples navegadores en vivo."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
import logging
import math

from fastapi import WebSocket

from app.schemas import WSMessage

logger = logging.getLogger(__name__)

QUEUE_LIMIT = 8
SEND_TIMEOUT_SECONDS = 10.0
CLOSE_TIMEOUT_SECONDS = 1.0
SNAPSHOT_REQUEST_INTERVAL_SECONDS = 5.0
FULL_CLOSE_CODE = 1013


class Client:
    """Un navegador conectado: cola corta de salida y una única tarea que envía."""

    def __init__(self, websocket: WebSocket) -> None:
        self.websocket = websocket
        self.queue: deque[str] = deque()
        self.wake = asyncio.Event()
        # El snapshot no se encola: se genera al enviarlo, para que nunca llegue viejo
        self.wants_snapshot = True
        # Ya se le ha generado el primer snapshot
        self.synced = False
        self.last_snapshot_request = -math.inf
        self.sender: asyncio.Task[None]


class ConnectionManager:
    """Hub WebSocket: difundir solo encola, así que ningún cliente frena la simulación."""

    def __init__(self, snapshot: Callable[[], str], max_clients: int = 0) -> None:
        self._snapshot = snapshot
        self._max_clients = max_clients
        self._clients: set[Client] = set()

    @property
    def connection_count(self) -> int:
        return len(self._clients)

    async def connect(self, websocket: WebSocket) -> Client | None:
        await websocket.accept()
        if self._max_clients and len(self._clients) >= self._max_clients:
            await self._close(websocket, FULL_CLOSE_CODE)
            return None
        client = Client(websocket)
        self._clients.add(client)
        client.sender = asyncio.create_task(self._send_loop(client), name="aldea-ws-emisor")
        return client

    async def disconnect(self, client: Client) -> None:
        self._clients.discard(client)
        client.sender.cancel()
        # wait y no gather: gather sustituiría la cancelación de quien espera por la del hijo
        await asyncio.wait({client.sender})

    async def broadcast(self, message: WSMessage) -> None:
        self.publish(message)

    def publish(self, message: WSMessage) -> None:
        """Encola un mensaje para todos sin esperar a la red."""
        # Quien espera un snapshot ya recibirá en él lo que cuentan los deltas
        delta = message.type == "tick_update"
        targets = [
            c for c in self._clients if c.synced and not (delta and c.wants_snapshot)
        ]
        if not targets:
            return
        text = message.model_dump_json()
        for client in targets:
            if len(client.queue) >= QUEUE_LIMIT:
                # Un delta perdido no se puede saltar: se empieza de cero
                client.queue.clear()
                client.wants_snapshot = True
            else:
                client.queue.append(text)
            client.wake.set()

    def reply(self, client: Client, message: WSMessage) -> None:
        # Con la cola llena se descarta: insistir no debe forzar snapshots
        if len(client.queue) < QUEUE_LIMIT:
            client.queue.append(message.model_dump_json())
            client.wake.set()

    def request_snapshot(self, client: Client) -> None:
        now = asyncio.get_running_loop().time()
        if now - client.last_snapshot_request >= SNAPSHOT_REQUEST_INTERVAL_SECONDS:
            client.last_snapshot_request = now
            client.wants_snapshot = True
            client.wake.set()

    def resync_all(self) -> None:
        """El mundo ha cambiado entero: lo encolado sobra y todos reciben un snapshot."""
        for client in self._clients:
            client.queue.clear()
            client.wants_snapshot = True
            client.wake.set()

    async def close_all(self) -> None:
        clients = list(self._clients)

        async def _drop(client: Client) -> None:
            await self.disconnect(client)
            await self._close(client.websocket)

        await asyncio.gather(*(_drop(c) for c in clients))

    async def _send_loop(self, client: Client) -> None:
        try:
            while True:
                if client.queue and client.synced:
                    text = client.queue.popleft()
                elif client.wants_snapshot:
                    text = self._snapshot()
                    client.wants_snapshot = False
                    client.synced = True
                else:
                    client.wake.clear()
                    await client.wake.wait()
                    continue
                await asyncio.wait_for(
                    client.websocket.send_text(text), SEND_TIMEOUT_SECONDS
                )
        except Exception:
            logger.info("Cliente WebSocket descartado al enviar", exc_info=True)
            self._clients.discard(client)
            await self._close(client.websocket)

    @staticmethod
    async def _close(websocket: WebSocket, code: int = 1000) -> None:
        try:
            await asyncio.wait_for(websocket.close(code), CLOSE_TIMEOUT_SECONDS)
        except Exception:
            pass
