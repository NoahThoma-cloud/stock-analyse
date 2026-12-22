"""Hintergrundprozess: Kurs-Streaming, Scanner, Alarme, Paper-Orders, Depot-Schnappschüsse.

Start: `python -m app.worker` (oder RUN_WORKER_IN_API=true für die lokale Entwicklung).
Eine Redis-Sperre stellt sicher, dass nur ein Worker aktiv ist.
"""

import asyncio
import contextlib
import signal
import time
import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy import select

from app.cache import SYMBOLS_KEY, Cache, close_cache, get_cache
from app.config import Settings, get_settings
from app.db import Database, close_db, get_db
from app.logging import configure_logging, log
from app.marketdata.hours import is_open
from app.marketdata.instruments import UNIVERSE
from app.marketdata.providers.binance import BinanceProvider
from app.marketdata.service import MarketData
from app.marketdata.types import Quote
from app.models import AlertRule, Order, Portfolio, Position
from app.services.alerts import announce_signals, check_manual_stops, check_quotes
from app.services.news import announce_news
from app.services.orders import process_paper_accounts
from app.services.portfolio import load_portfolio, take_snapshot, value_portfolio
from app.services.scanner import run_scan
from app.services.sentiment import market_sentiment
from app.services.splits import check_splits

LOCK_KEY = "atlas:worker-lock"
LOCK_SECONDS = 30


class Worker:
    def __init__(self, settings: Settings, db: Database, cache: Cache, md: MarketData) -> None:
        self.settings, self.db, self.cache, self.md = settings, db, cache, md
        self.id = uuid.uuid4().hex
        self._sent: dict[str, float] = {}

    async def run(self) -> None:
        while not await self.cache.redis.set(LOCK_KEY, self.id, nx=True, ex=LOCK_SECONDS):
            await asyncio.sleep(5)
        log.info("worker_started", mode=self.md.mode())
        try:
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(self._hold_lock())
                tasks.create_task(self._loop("poll", 2, self._poll))
                tasks.create_task(self._loop("rules", 5, self._rules))
                tasks.create_task(self._loop("scan", self.settings.scanner_interval_minutes * 60, self._scan))
                tasks.create_task(self._loop("snapshot", 1800, self._snapshots))
                tasks.create_task(self._loop("splits", 900, self._splits))
                tasks.create_task(self._loop("news", 900, self._news))
                tasks.create_task(self._loop("closes", 60, self.md.fill_closes))
                if any(isinstance(p, BinanceProvider) for p in self.md.providers):
                    tasks.create_task(self._stream_binance())
        finally:
            with contextlib.suppress(Exception):
                if await self.cache.redis.get(LOCK_KEY) == self.id:
                    await self.cache.redis.delete(LOCK_KEY)

    async def _hold_lock(self) -> None:
        while True:
            await asyncio.sleep(LOCK_SECONDS / 3)
            if await self.cache.redis.get(LOCK_KEY) != self.id:
                raise RuntimeError("Worker-Sperre verloren.")
            await self.cache.redis.expire(LOCK_KEY, LOCK_SECONDS)
            await self.cache.put("worker:alive", True, 60)

    async def _loop(self, name: str, seconds: float, job: Callable[[], Awaitable[None]]) -> None:
        """Ein Fehler in einem Durchlauf beendet nie den ganzen Worker."""
        while True:
            started = time.monotonic()
            try:
                await job()
            except Exception as err:
                log.exception("job_failed", job=name, error=repr(err))
            await asyncio.sleep(max(0.5, seconds - (time.monotonic() - started)))

    async def publish_quote(self, quote: Quote) -> None:
        now = time.monotonic()
        if now - self._sent.get(quote.symbol, 0) < 0.9:
            return
        self._sent[quote.symbol] = now
        await self.cache.publish({"type": "quote", "data": quote.model_dump(mode="json")})

    async def _stream_binance(self) -> None:
        provider = next(p for p in self.md.providers if isinstance(p, BinanceProvider))
        symbols = [i for i in UNIVERSE.values() if i.at("binance")]
        delay = 2
        while True:
            try:
                stored: dict[str, float] = {}
                async for quote in provider.stream(symbols):
                    delay = 2
                    if time.monotonic() - stored.get(quote.symbol, 0) > 1:
                        stored[quote.symbol] = time.monotonic()
                        await self.md.store_quote(quote)
                        await self.publish_quote(quote)
            except Exception as err:
                log.warning("stream_disconnected", provider="Binance", error=type(err).__name__, retry_in=delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    async def _poll(self) -> None:
        """Hält die Kurse aktuell, die gerade jemand ansieht. Geschlossene Märkte werden nicht abgefragt."""
        now = time.time()
        await self.cache.redis.zremrangebyscore(SYMBOLS_KEY, 0, now)
        wanted = [str(s) for s in await self.cache.redis.zrange(SYMBOLS_KEY, 0, -1)]
        due = []
        for symbol in wanted:
            inst = await self.md.instrument(symbol)
            demo = self.md.uses_demo(inst)
            interval = 2 if demo else self.settings.quote_poll_seconds
            if is_open(inst) and time.monotonic() - self._sent.get(symbol, 0) >= interval - 0.5:
                due.append(symbol)
        if not due:
            return
        quotes, _ = await self.md.quotes(due)
        for symbol in due:
            if quote := quotes.get(symbol):
                await self.publish_quote(quote)
            else:
                self._sent[symbol] = time.monotonic()

    async def _rules(self) -> None:
        async with self.db.session() as session:
            if await session.scalar(select(AlertRule.id).where(AlertRule.active, AlertRule.kind != "signal").limit(1)):
                await check_quotes(session, self.md, self.cache)
            await check_manual_stops(session, self.md, self.cache)
            if await session.scalar(
                select(Order.id).where(Order.status.in_(("open", "pending_confirmation"))).limit(1)
            ) or (await session.scalar(select(Position.id).join(Portfolio).where(Portfolio.kind == "paper").limit(1))):
                await process_paper_accounts(self.md, self.cache, session, self.settings)

    async def _scan(self) -> None:
        fresh = await run_scan(self.db, self.md, self.cache, self.settings)
        async with self.db.session() as session:
            await announce_signals(session, self.cache, fresh)
        await market_sentiment(self.md, self.cache)

    async def _splits(self) -> None:
        await check_splits(self.db, self.md, self.cache)

    async def _news(self) -> None:
        await announce_news(self.db, self.md, self.cache)

    async def _snapshots(self) -> None:
        async with self.db.session() as session:
            for portfolio_id, user_id in list(await session.execute(select(Portfolio.id, Portfolio.user_id))):
                portfolio = await load_portfolio(session, user_id, portfolio_id)
                if portfolio:
                    await take_snapshot(session, await value_portfolio(self.md, session, portfolio))
            await session.commit()


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.app_env == "production")
    db, cache = get_db(), get_cache()
    md = MarketData(settings, cache, db)
    task = asyncio.create_task(Worker(settings, db, cache, md).run())
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, task.cancel)
    try:
        await task
    except asyncio.CancelledError:
        log.info("worker_stopped")
    finally:
        await md.close()
        await close_cache()
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
