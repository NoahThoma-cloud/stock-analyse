"""Marktstimmung aus eigenen Kursdaten – transparent berechnet, kein eingekaufter Index."""

import asyncio
from datetime import UTC, datetime

import numpy as np
from pydantic import BaseModel

from app.cache import Cache
from app.marketdata.instruments import UNIVERSE
from app.marketdata.service import MarketData
from app.marketdata.types import AssetClass, DataError, Quality, Timeframe
from app.quant.technicals import Technicals, last
from app.quant.text import num
from app.services.scanner import technicals


class SentimentPart(BaseModel):
    label: str
    value: float
    """0–100"""
    detail: str


class Sentiment(BaseModel):
    group: str
    score: int | None
    label: str
    parts: list[SentimentPart]
    instruments: int
    is_demo: bool
    as_of: datetime


GROUPS = {
    "Aktien & ETFs": (AssetClass.STOCK, AssetClass.ETF),
    "Krypto": (AssetClass.CRYPTO,),
}


def label_for(score: float) -> str:
    return (
        "sehr negativ"
        if score < 25
        else "negativ"
        if score < 45
        else "neutral"
        if score <= 55
        else "positiv"
        if score <= 75
        else "sehr positiv"
    )


def compute(group: str, items: list[Technicals]) -> Sentiment:
    now = datetime.now(UTC)
    usable = [t for t in items if last(t.ema[50]) is not None]
    if not usable:
        return Sentiment(
            group=group, score=None, label="keine Daten", parts=[], instruments=0, is_demo=False, as_of=now
        )
    n = len(usable)
    above = sum(t.c[-1] > t.ema[50][-1] for t in usable)
    rising = sum(t.c[-1] > t.c[-6] for t in usable)
    rsi = float(np.mean([t.rsi[-1] for t in usable]))
    trend = float(np.mean([t.trend["score"] or 0 for t in usable]))
    parts = [
        SentimentPart(
            label="Marktbreite", value=100 * above / n, detail=f"{above} von {n} über der EMA 50 (Tageskerzen)"
        ),
        SentimentPart(
            label="Trend",
            value=(trend + 100) / 2,
            detail=f"Mittlerer Trendwert {num(trend, 0, sign=True)} auf der Skala -100 bis +100",
        ),
        SentimentPart(
            label="Momentum", value=float(np.clip((rsi - 30) / 40 * 100, 0, 100)), detail=f"Mittlerer RSI {rsi:.0f}"
        ),
        SentimentPart(label="Letzte 5 Tage", value=100 * rising / n, detail=f"{rising} von {n} höher als vor 5 Tagen"),
    ]
    score = float(np.mean([p.value for p in parts]))
    return Sentiment(
        group=group,
        score=round(score),
        label=label_for(score),
        parts=parts,
        instruments=n,
        is_demo=any(t.series.quality is Quality.DEMO for t in usable),
        as_of=now,
    )


async def market_sentiment(md: MarketData, cache: Cache) -> list[Sentiment]:
    key = f"sentiment:{md.mode()}"
    hit = await cache.get(key)
    if hit and hit[1] < 900:
        return [Sentiment.model_validate(x) for x in hit[0]]

    async def load(symbol: str) -> Technicals | None:
        try:
            return await technicals(md, symbol, Timeframe.D1)
        except DataError:
            return None

    out = []
    for group, classes in GROUPS.items():
        loaded = await asyncio.gather(*(load(s) for s, i in UNIVERSE.items() if i.asset_class in classes))
        out.append(await asyncio.to_thread(compute, group, [t for t in loaded if t]))
    await cache.put(key, [s.model_dump(mode="json") for s in out], 86400)
    return out
