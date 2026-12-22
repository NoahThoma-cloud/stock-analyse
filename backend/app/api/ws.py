"""WebSocket: Kurse, Signale, Benachrichtigungen, Analysefortschritt."""

import asyncio
import contextlib
import json
import time
from dataclasses import dataclass, field

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.cache import EVENTS_CHANNEL, SYMBOLS_KEY, Cache
from app.config import get_settings
from app.db import get_db
from app.logging import log
from app.security import COOKIE, user_from_token

router = APIRouter()
MAX_SYMBOLS = 80
LEASE = 45


@dataclass(eq=False)
class Client:
    socket: WebSocket
    user_id: str
    symbols: set[str] = field(default_factory=set)
    queue: asyncio.Queue[str] = field(default_factory=lambda: asyncio.Queue(maxsize=500))


class Hub:
    """Ein Redis-Abonnement je Prozess, verteilt an alle verbundenen Browser."""

    def __init__(self, cache: Cache) -> None:
        self.cache = cache
        self.clients: set[Client] = set()

    async def run(self) -> None:
        while True:
            try:
                async with self.cache.redis.pubsub() as pubsub:
                    await pubsub.subscribe(EVENTS_CHANNEL)
                    async for message in pubsub.listen():
                        if message["type"] == "message":
                            self.dispatch(message["data"])
            except asyncio.CancelledError:
                raise
            except Exception as err:
                log.warning("hub_reconnect", error=repr(err))
                await asyncio.sleep(2)

    def dispatch(self, raw: str) -> None:
        event = json.loads(raw)
        owner = event.get("user_id")
        symbol = event["data"].get("symbol") if event["type"] == "quote" else None
        for client in self.clients:
            if (owner and owner != client.user_id) or (symbol and symbol not in client.symbols):
                continue
            # Langsame Verbindungen verlieren einzelne Kurs-Ticks statt alle anderen aufzuhalten.
            with contextlib.suppress(asyncio.QueueFull):
                client.queue.put_nowait(raw)

    async def lease(self, symbols: set[str]) -> None:
        if symbols:
            until = time.time() + LEASE
            await self.cache.redis.zadd(SYMBOLS_KEY, dict.fromkeys(symbols, until), gt=True)


@router.websocket("/ws")
async def websocket(ws: WebSocket) -> None:
    settings = get_settings()
    # Browser senden Origin immer mit; so kann keine fremde Seite die Sitzung mitbenutzen.
    if (ws.headers.get("origin") or "").rstrip("/") not in settings.origins:
        await ws.close(code=4403)
        return
    async with get_db().session() as session:
        user = await user_from_token(ws.cookies.get(COOKIE), session, settings)
    if user is None:
        await ws.accept()
        await ws.close(code=4401)
        return
    await ws.accept()
    hub: Hub = ws.app.state.hub
    client = Client(ws, str(user.id))
    hub.clients.add(client)

    async def send() -> None:
        while True:
            try:
                await ws.send_text(await asyncio.wait_for(client.queue.get(), timeout=20))
            except TimeoutError:
                await ws.send_text('{"type":"ping"}')
                await hub.lease(client.symbols)

    async def receive() -> None:
        while True:
            message = json.loads(await ws.receive_text())
            if message.get("type") == "subscribe" and isinstance(message.get("symbols"), list):
                client.symbols = {str(s)[:32] for s in message["symbols"][:MAX_SYMBOLS]}
                await hub.lease(client.symbols)

    async def renew() -> None:
        while True:
            await asyncio.sleep(LEASE / 3)
            await hub.lease(client.symbols)

    tasks = [asyncio.create_task(job()) for job in (send, receive, renew)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            err = task.exception()
            if err and not isinstance(err, WebSocketDisconnect | RuntimeError | ValueError):
                log.warning("ws_error", error=repr(err))
    finally:
        hub.clients.discard(client)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):
            await ws.close()
