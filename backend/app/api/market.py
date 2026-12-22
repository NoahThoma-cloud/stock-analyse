import asyncio
from datetime import datetime
from typing import Annotated, Any, Literal

import numpy as np
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import delete, func, select

from app.api.deps import CacheDep, Md
from app.marketdata.hours import is_open
from app.marketdata.types import (
    CandleSeries,
    CompanyEvents,
    DataError,
    Fundamentals,
    Instrument,
    NewsItem,
    Quote,
    Timeframe,
)
from app.models import WatchlistItem
from app.quant.technicals import Technicals
from app.security import AppSettings, CurrentUser, Session
from app.services.news import MyNews, my_news, own_symbols
from app.services.scanner import technicals
from app.services.sentiment import Sentiment, market_sentiment

router = APIRouter(tags=["market"])
BARS = 500


class MarketRow(BaseModel):
    instrument: Instrument
    quote: Quote | None
    error: str | None
    market_open: bool


class WatchlistRow(MarketRow):
    spark: list[float]
    """Schlusskurse der letzten 30 Tage."""


class Overlay(BaseModel):
    ema9: list[float | None]
    ema20: list[float | None]
    ema50: list[float | None]
    ema200: list[float | None]
    rsi: list[float | None]
    macd: list[float | None]
    macd_signal: list[float | None]
    macd_hist: list[float | None]
    bb_upper: list[float | None]
    bb_middle: list[float | None]
    bb_lower: list[float | None]
    vwap: list[float | None]
    atr: list[float | None]


class LevelOut(BaseModel):
    price: float
    kind: Literal["support", "resistance"]
    touches: int
    last_touch: int
    strength: int


class TrendLineOut(BaseModel):
    kind: Literal["support", "resistance"]
    t1: int
    p1: float
    t2: int
    p2: float
    touches: int


class FibOut(BaseModel):
    direction: Literal["up", "down"]
    start_time: int
    start_price: float
    end_time: int
    end_price: float
    levels: list[tuple[float, float]]


class TrendCheck(BaseModel):
    label: str
    met: bool


class Trend(BaseModel):
    score: int | None
    label: str
    checks: list[TrendCheck]
    rsi: float | None


class Chart(BaseModel):
    series: CandleSeries
    overlay: Overlay
    vwap_kind: Literal["session", "rolling20"]
    levels: list[LevelOut]
    trend_lines: list[TrendLineOut]
    fibonacci: FibOut | None
    trend: Trend


class FrameTrend(BaseModel):
    timeframe: Timeframe
    trend: Trend | None
    error: str | None


class ProviderStatus(BaseModel):
    name: str
    label: str
    error: str | None
    used: bool


class ScannerStatus(BaseModel):
    at: datetime
    symbols: int
    new_signals: int
    errors: list[str]


class SystemStatus(BaseModel):
    data_mode: Literal["auto", "live", "demo"]
    active: Literal["live", "mixed", "demo"]
    providers: list[ProviderStatus]
    worker_alive: bool
    scanner: ScannerStatus | None
    ai_enabled: bool
    ai_model: str | None
    paper_fee_pct: float
    paper_slippage_pct: float


class SymbolInput(BaseModel):
    symbol: str


def _clean(values: np.ndarray, limit: int) -> list[float | None]:
    return [float(v) if np.isfinite(v) else None for v in values[-limit:]]


async def _rows(md: Md, instruments: list[Instrument], lazy: bool = False) -> list[MarketRow]:
    quotes, errors = await md.quotes([i.symbol for i in instruments], lazy=lazy)
    return [
        MarketRow(instrument=i, quote=quotes.get(i.symbol), error=errors.get(i.symbol), market_open=is_open(i))
        for i in instruments
    ]


@router.get("/status")
async def system_status(_: CurrentUser, md: Md, cache: CacheDep, settings: AppSettings) -> SystemStatus:
    alive, scanner = await cache.get("worker:alive"), await cache.get("scanner:status")
    return SystemStatus(
        data_mode=settings.data_mode,
        active=md.mode(),
        providers=[ProviderStatus(**p) for p in md.provider_status()],
        worker_alive=alive is not None,
        scanner=ScannerStatus.model_validate(scanner[0]) if scanner else None,
        ai_enabled=settings.anthropic_api_key is not None,
        ai_model=settings.anthropic_model,
        paper_fee_pct=settings.paper_fee_pct,
        paper_slippage_pct=settings.paper_slippage_pct,
    )


@router.get("/markets")
async def markets(_: CurrentUser, md: Md) -> list[MarketRow]:
    return await _rows(md, await md.instruments(), lazy=True)


@router.get("/search")
async def search(_: CurrentUser, md: Md, q: Annotated[str, Query(min_length=1, max_length=60)]) -> list[Instrument]:
    return await md.search(q)


@router.get("/instruments/{symbol}")
async def instrument(symbol: str, _: CurrentUser, md: Md) -> MarketRow:
    return (await _rows(md, [await md.instrument(symbol)]))[0]


@router.get("/instruments/{symbol}/chart")
async def chart(symbol: str, _: CurrentUser, md: Md, timeframe: Timeframe = Timeframe.D1) -> Chart:
    series = await md.candles(symbol, timeframe, 700)
    return await asyncio.to_thread(_chart, series)


def _chart(series: CandleSeries) -> Chart:
    t = Technicals(series)
    up, mid, low = t.bands
    line, signal, hist = t.macd
    arrays = {
        "ema9": t.ema[9], "ema20": t.ema[20], "ema50": t.ema[50], "ema200": t.ema[200], "rsi": t.rsi, "macd": line,
        "macd_signal": signal, "macd_hist": hist, "bb_upper": up, "bb_middle": mid, "bb_lower": low, "vwap": t.vwap, "atr": t.atr,
    }  # fmt: skip
    shown = {k: getattr(series, k)[-BARS:] for k in ("time", "open", "high", "low", "close", "volume")}
    return Chart(
        series=series.model_copy(update=shown),
        overlay=Overlay(**{k: _clean(v, BARS) for k, v in arrays.items()}),
        vwap_kind="session" if series.timeframe.intraday else "rolling20",
        levels=[LevelOut(**vars(x)) for x in t.levels],
        trend_lines=[TrendLineOut(**vars(x)) for x in t.trend_lines],
        fibonacci=FibOut(**vars(t.fib)) if t.fib else None,
        trend=Trend.model_validate(t.trend),
    )


@router.get("/instruments/{symbol}/timeframes")
async def timeframes(symbol: str, _: CurrentUser, md: Md) -> list[FrameTrend]:
    """Multi-Timeframe-Analyse auf abgeschlossenen Kerzen."""

    async def one(tf: Timeframe) -> FrameTrend:
        try:
            t = await technicals(md, symbol, tf)
            return FrameTrend(timeframe=tf, trend=Trend.model_validate(t.trend), error=None)
        except DataError as err:
            return FrameTrend(timeframe=tf, trend=None, error=str(err))

    return list(
        await asyncio.gather(
            *(one(tf) for tf in (Timeframe.M15, Timeframe.H1, Timeframe.H4, Timeframe.D1, Timeframe.W1))
        )
    )


@router.get("/instruments/{symbol}/fundamentals")
async def fundamentals(symbol: str, _: CurrentUser, md: Md) -> Fundamentals:
    return await md.fundamentals(symbol)


@router.get("/instruments/{symbol}/events")
async def events(symbol: str, _: CurrentUser, md: Md) -> CompanyEvents:
    """Letzter und nächster Berichtstermin. Schätzungen sind als solche gekennzeichnet."""
    return await md.events(symbol)


@router.get("/news/mine")
async def mine(user: CurrentUser, session: Session, md: Md) -> MyNews:
    """Meldungen zu Beständen und Watchlist, nach Bedeutung geordnet."""
    return await my_news(md, *await own_symbols(session, user.id))


@router.get("/news")
async def news(_: CurrentUser, md: Md, symbol: str | None = None) -> list[NewsItem]:
    return await md.news(symbol)


@router.get("/sentiment")
async def sentiment(_: CurrentUser, md: Md, cache: CacheDep) -> list[Sentiment]:
    return await market_sentiment(md, cache)


@router.get("/watchlist")
async def watchlist(user: CurrentUser, session: Session, md: Md) -> list[WatchlistRow]:
    symbols = list(
        await session.scalars(
            select(WatchlistItem.symbol)
            .where(WatchlistItem.user_id == user.id)
            .order_by(WatchlistItem.position, WatchlistItem.created_at)
        )
    )

    async def spark(symbol: str) -> list[float]:
        try:
            return (await md.candles(symbol, Timeframe.D1, 30)).close
        except DataError:
            return []

    rows = await _rows(md, [await md.instrument(s) for s in symbols])
    sparks: list[Any] = await asyncio.gather(*(spark(s) for s in symbols))
    return [WatchlistRow(**r.model_dump(), spark=s) for r, s in zip(rows, sparks, strict=True)]


@router.post("/watchlist", status_code=201)
async def add_watchlist(body: SymbolInput, user: CurrentUser, session: Session, md: Md) -> Instrument:
    inst = await md.register(body.symbol)
    count = (
        await session.scalar(select(func.count()).select_from(WatchlistItem).where(WatchlistItem.user_id == user.id))
        or 0
    )
    if count >= 50:
        raise HTTPException(409, "Die Watchlist ist auf 50 Werte begrenzt.")
    exists = await session.scalar(
        select(WatchlistItem.id).where(WatchlistItem.user_id == user.id, WatchlistItem.symbol == inst.symbol)
    )
    if exists is None:
        session.add(WatchlistItem(user_id=user.id, symbol=inst.symbol, position=count))
        await session.commit()
    return inst


@router.delete("/watchlist/{symbol}", status_code=204)
async def remove_watchlist(symbol: str, user: CurrentUser, session: Session) -> None:
    await session.execute(delete(WatchlistItem).where(WatchlistItem.user_id == user.id, WatchlistItem.symbol == symbol))
    await session.commit()
