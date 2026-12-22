"""Opportunity Scanner: prüft Watchlist und unterstützte Märkte auf abgeschlossenen Kerzen."""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import Cache
from app.config import Settings
from app.db import Database
from app.logging import log
from app.marketdata.instruments import UNIVERSE
from app.marketdata.service import METERED, MarketData
from app.marketdata.types import Capability, DataError, NotOffered, Quality, Timeframe
from app.models import Position, Signal, WatchlistItem
from app.quant.signals import SignalResult, detect
from app.quant.technicals import Technicals

HIGHER = {
    Timeframe.M1: [Timeframe.M15, Timeframe.H1],
    Timeframe.M5: [Timeframe.H1, Timeframe.H4],
    Timeframe.M15: [Timeframe.H1, Timeframe.H4],
    Timeframe.H1: [Timeframe.H4, Timeframe.D1],
    Timeframe.H4: [Timeframe.D1],
    Timeframe.D1: [Timeframe.W1],
    Timeframe.W1: [],
}


async def technicals(md: MarketData, symbol: str, timeframe: Timeframe, limit: int = 500) -> Technicals:
    return Technicals((await md.candles(symbol, timeframe, limit)).closed())


async def scan_symbol(md: MarketData, symbol: str, timeframes: list[Timeframe]) -> tuple[list[SignalResult], list[str]]:
    needed = list(dict.fromkeys([*timeframes, *(h for t in timeframes for h in HIGHER[t])]))
    loaded: dict[Timeframe, Technicals] = {}
    errors = []
    for tf in needed:
        try:
            loaded[tf] = await technicals(md, symbol, tf)
        except NotOffered:
            continue
        except DataError as err:
            if tf in timeframes:
                errors.append(f"{symbol} {tf.value}: {err}")
    out: list[SignalResult] = []
    for tf in timeframes:
        if tf not in loaded:
            continue
        higher = {h.value: float(s) for h in HIGHER[tf] if h in loaded and (s := loaded[h].trend["score"]) is not None}
        out += await asyncio.to_thread(detect, loaded[tf], higher)
    return out, errors


async def scan_universe(session: AsyncSession, md: MarketData) -> list[str]:
    """Watchlists und Bestände immer; der restliche Markt nur, wenn der Anbieter keine Kontingente zählt."""
    watched = set(await session.scalars(select(WatchlistItem.symbol).distinct()))
    watched |= set(await session.scalars(select(Position.symbol).distinct()))
    free = {
        s
        for s, inst in UNIVERSE.items()
        if (chain := md.route(inst, Capability.CANDLES)) and chain[0].name not in METERED
    }
    return sorted(watched | free, key=lambda s: (s not in watched, s))


async def store(session: AsyncSession, results: list[SignalResult]) -> list[Signal]:
    """Speichert nur neue Signale; dieselbe Kerze löst nie zweimal aus."""
    if not results:
        return []
    rows = [
        {
            "symbol": r.symbol,
            "timeframe": r.timeframe.value,
            "kind": r.kind,
            "direction": r.direction,
            "bar_time": datetime.fromtimestamp(r.bar_time, UTC),
            "quality": r.quality,
            "source": r.source,
            "is_demo": r.data_quality is Quality.DEMO,
            "data": r.model_dump(mode="json"),
        }
        for r in results
    ]
    statement = insert(Signal).values(rows).on_conflict_do_nothing().returning(Signal)
    return list((await session.scalars(statement)).all())


async def run_scan(db: Database, md: MarketData, cache: Cache, settings: Settings) -> list[Signal]:
    timeframes = [Timeframe(t) for t in settings.scan_timeframes]
    async with db.session() as session:
        symbols = await scan_universe(session, md)
    gate = asyncio.Semaphore(4)

    async def one(symbol: str) -> tuple[list[SignalResult], list[str]]:
        async with gate:
            return await scan_symbol(md, symbol, timeframes)

    found, errors = [], []
    for results, failed in await asyncio.gather(*(one(s) for s in symbols)):
        found += results
        errors += failed
    async with db.session() as session:
        fresh = await store(session, found)
        await session.execute(delete(Signal).where(Signal.created_at < datetime.now(UTC) - timedelta(days=30)))
        await session.commit()
    status = {
        "at": datetime.now(UTC).isoformat(),
        "symbols": len(symbols),
        "new_signals": len(fresh),
        "errors": errors[:20],
    }
    await cache.put("scanner:status", status, 7 * 86400)
    if fresh:
        await cache.publish({"type": "signals", "data": {"count": len(fresh)}})
    log.info("scan_done", symbols=len(symbols), new_signals=len(fresh), errors=len(errors))
    return fresh
