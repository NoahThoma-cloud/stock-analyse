"""Financial Modeling Prep – Fundamentaldaten, News, EOD- und (tarifabhängig) Intraday-Kurse."""

import asyncio
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.cache import Cache
from app.marketdata.hours import NEW_YORK
from app.marketdata.http import from_ts, get_json, num
from app.marketdata.types import (
    AssetClass,
    CandleSeries,
    Capability,
    FundamentalMetric,
    Fundamentals,
    Instrument,
    NewsItem,
    NotOffered,
    Provider,
    ProviderError,
    Quality,
    Quote,
    RateLimited,
    Timeframe,
)

_METRICS = [
    ("priceToEarningsRatioTTM", "KGV (TTM)", None),
    ("priceToSalesRatioTTM", "KUV (TTM)", None),
    ("priceToBookRatioTTM", "KBV", None),
    ("netProfitMarginTTM", "Nettomarge", "ratio"),
    ("operatingProfitMarginTTM", "Operative Marge", "ratio"),
    ("debtToEquityRatioTTM", "Verschuldung / Eigenkapital", None),
    ("currentRatioTTM", "Liquidität 3. Grades", None),
    ("dividendYieldTTM", "Dividendenrendite", "ratio"),
    ("netIncomePerShareTTM", "Gewinn je Aktie (TTM)", "currency"),
]


class FmpProvider(Provider):
    name = "fmp"
    label = "Financial Modeling Prep"
    metered = True
    deep_history = True
    news_ttl = 3600

    def __init__(self, client: httpx.AsyncClient, url: str, api_key: str, cache: Cache, per_day: int) -> None:
        self.client, self.url, self.cache, self.per_day = client, url, cache, per_day
        self.headers = {"apikey": api_key}

    def supports(self, inst: Instrument, cap: Capability) -> bool:
        if inst.at(self.name) is None:
            return False
        if cap is Capability.FUNDAMENTALS:
            return inst.asset_class is AssetClass.STOCK
        return cap in (Capability.QUOTE, Capability.CANDLES, Capability.NEWS)

    @property
    def has_market_news(self) -> bool:
        return True

    async def _get(self, path: str, params: dict[str, Any], cost: int = 1) -> Any:
        if not await self.cache.spend(self.name, cost, per_day=self.per_day):
            raise RateLimited(f"{self.label}: eigenes Tageskontingent ausgeschöpft.")
        data = await get_json(self.client, self.label, f"{self.url}/{path}", params=params, headers=self.headers)
        if isinstance(data, dict) and ("Error Message" in data or "error" in data):
            raise ProviderError(f"{self.label}: Abruf nicht möglich (Schlüssel oder Tarif prüfen).")
        return data

    async def quotes(self, instruments: list[Instrument]) -> dict[str, Quote]:
        async def one(inst: Instrument) -> Quote | None:
            rows = await self._get("quote", {"symbol": inst.at(self.name)})
            if not rows or num(rows[0].get("price")) is None:
                return None
            r = rows[0]
            return Quote(
                symbol=inst.symbol,
                price=float(r["price"]),
                currency=inst.currency,
                change=num(r.get("change")),
                change_pct=num(r.get("changePercentage")),
                open=num(r.get("open")),
                high=num(r.get("dayHigh")),
                low=num(r.get("dayLow")),
                volume=num(r.get("volume")),
                volume_unit="Stück",
                as_of=from_ts(r.get("timestamp") or time.time()),
                source=self.label,
                quality=Quality.DELAYED,
            )

        results = await asyncio.gather(*(one(i) for i in instruments), return_exceptions=True)
        out = {q.symbol: q for q in results if isinstance(q, Quote)}
        if not out:
            for r in results:
                if isinstance(r, Exception):
                    raise r
        return out

    async def candles(self, inst: Instrument, timeframe: Timeframe, limit: int) -> CandleSeries:
        if timeframe is not Timeframe.D1:
            raise NotOffered(f"{self.label} wird hier nur für Tageskurse verwendet.")
        start = (datetime.now(UTC) - timedelta(days=int(limit * 1.5) + 10)).date().isoformat()
        rows = await self._get("historical-price-eod/full", {"symbol": inst.at(self.name), "from": start})
        rows = sorted(rows or [], key=lambda r: r["date"])[-limit:]
        times = [int(datetime.fromisoformat(r["date"]).replace(tzinfo=UTC).timestamp()) for r in rows]
        return CandleSeries(
            symbol=inst.symbol,
            timeframe=timeframe,
            currency=inst.currency,
            time=times,
            open=[float(r["open"]) for r in rows],
            high=[float(r["high"]) for r in rows],
            low=[float(r["low"]) for r in rows],
            close=[float(r["close"]) for r in rows],
            volume=[num(r.get("volume")) or 0.0 for r in rows],
            last_closed=not times or times[-1] + 86400 <= time.time(),
            source=self.label,
            quality=Quality.EOD,
            as_of=from_ts(times[-1] + 86400 if times else time.time()),
        )

    async def fundamentals(self, inst: Instrument) -> Fundamentals:
        code = inst.at(self.name)
        profile, ratios = await asyncio.gather(
            self._get("profile", {"symbol": code}), self._get("ratios-ttm", {"symbol": code})
        )
        if not profile:
            raise ProviderError(f"{self.label} führt keine Fundamentaldaten zu {inst.symbol}.")
        p, r = profile[0], (ratios or [{}])[0]
        metrics = [
            FundamentalMetric(
                key="marketCap", label="Marktkapitalisierung", value=num(p.get("marketCap")), unit=p.get("currency")
            ),
            FundamentalMetric(key="beta", label="Beta", value=num(p.get("beta"))),
        ]
        metrics += [
            FundamentalMetric(key=k, label=label, value=num(r.get(k)), unit=p.get("currency") if u == "currency" else u)
            for k, label, u in _METRICS
        ]
        return Fundamentals(
            symbol=inst.symbol,
            name=p.get("companyName"),
            sector=p.get("sector"),
            industry=p.get("industry"),
            description=(p.get("description") or "")[:900] or None,
            metrics=[m for m in metrics if m.value is not None],
            source=self.label,
            as_of=datetime.now(UTC),
        )

    async def news(self, inst: Instrument | None, limit: int) -> list[NewsItem]:
        if inst is None:
            rows = await self._get("news/general-latest", {"page": 0, "limit": limit})
        else:
            rows = await self._get("news/stock", {"symbols": inst.at(self.name), "limit": limit})
        return [
            NewsItem(
                title=r["title"],
                url=r.get("url"),
                summary=(r.get("text") or "")[:400] or None,
                source=r.get("publisher") or r.get("site") or self.label,
                # FMP liefert New Yorker Ortszeit ohne Offset.
                published_at=datetime.fromisoformat(r["publishedDate"]).replace(tzinfo=NEW_YORK.zone).astimezone(UTC),
                symbols=[inst.symbol] if inst else [],
            )
            for r in rows or []
            if r.get("title") and r.get("publishedDate")
        ]
