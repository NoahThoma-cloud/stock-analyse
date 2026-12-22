"""Alpha Vantage – Reserve für Aktien/ETFs (Tageskurse), Fundamentaldaten und News. 25 Abrufe/Tag im Gratistarif."""

import time
from datetime import UTC, datetime
from typing import Any

import httpx

from app.cache import Cache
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

_OVERVIEW = [
    ("MarketCapitalization", "Marktkapitalisierung", "currency"),
    ("PERatio", "KGV", None),
    ("ForwardPE", "KGV (erwartet)", None),
    ("PriceToSalesRatioTTM", "KUV (TTM)", None),
    ("PriceToBookRatio", "KBV", None),
    ("ProfitMargin", "Nettomarge", "ratio"),
    ("OperatingMarginTTM", "Operative Marge", "ratio"),
    ("ReturnOnEquityTTM", "Eigenkapitalrendite", "ratio"),
    ("QuarterlyRevenueGrowthYOY", "Umsatzwachstum (Quartal, J/J)", "ratio"),
    ("EPS", "Gewinn je Aktie", "currency"),
    ("DividendYield", "Dividendenrendite", "ratio"),
    ("Beta", "Beta", None),
]


class AlphaVantageProvider(Provider):
    name = "alphavantage"
    label = "Alpha Vantage"

    def __init__(self, client: httpx.AsyncClient, url: str, api_key: str, cache: Cache, per_day: int) -> None:
        self.client, self.url, self.cache, self.per_day = client, url, cache, per_day
        self._key = api_key

    def supports(self, inst: Instrument, cap: Capability) -> bool:
        if inst.at(self.name) is None:
            return False
        if cap is Capability.FUNDAMENTALS:
            return inst.asset_class is AssetClass.STOCK
        return cap in (Capability.QUOTE, Capability.CANDLES, Capability.NEWS)

    @property
    def has_market_news(self) -> bool:
        return True

    async def _get(self, **params: Any) -> dict[str, Any]:
        if not await self.cache.spend(self.name, 1, per_day=self.per_day):
            raise RateLimited(f"{self.label}: eigenes Tageskontingent ausgeschöpft.")
        data = await get_json(self.client, self.label, self.url, params={**params, "apikey": self._key})
        if "Note" in data or "Information" in data:
            raise RateLimited(f"{self.label}: Abruflimit erreicht oder Funktion nicht im Tarif enthalten.")
        if "Error Message" in data:
            raise ProviderError(f"{self.label}: Symbol nicht verfügbar.")
        return data

    async def quotes(self, instruments: list[Instrument]) -> dict[str, Quote]:
        out = {}
        for inst in instruments:
            r = (await self._get(function="GLOBAL_QUOTE", symbol=inst.at(self.name))).get("Global Quote") or {}
            price = num(r.get("05. price"))
            if price is None:
                continue
            day = datetime.fromisoformat(r["07. latest trading day"]).replace(tzinfo=UTC)
            out[inst.symbol] = Quote(
                symbol=inst.symbol,
                price=price,
                currency=inst.currency,
                change=num(r.get("09. change")),
                change_pct=num((r.get("10. change percent") or "").rstrip("%")),
                open=num(r.get("02. open")),
                high=num(r.get("03. high")),
                low=num(r.get("04. low")),
                volume=num(r.get("06. volume")),
                volume_unit="Stück",
                as_of=day,
                source=self.label,
                quality=Quality.EOD,
            )
        return out

    async def candles(self, inst: Instrument, timeframe: Timeframe, limit: int) -> CandleSeries:
        if timeframe not in (Timeframe.D1, Timeframe.W1):
            raise NotOffered(f"{self.label} wird hier nur für Tages- und Wochenkurse verwendet.")
        fn, key = (
            ("TIME_SERIES_DAILY", "Time Series (Daily)")
            if timeframe is Timeframe.D1
            else ("TIME_SERIES_WEEKLY", "Weekly Time Series")
        )
        # `compact` = letzte 100 Tage; `full` ist im Gratistarif nicht enthalten.
        data = await self._get(function=fn, symbol=inst.at(self.name), outputsize="compact")
        rows = sorted((data.get(key) or {}).items())[-limit:]
        times = [int(datetime.fromisoformat(d).replace(tzinfo=UTC).timestamp()) for d, _ in rows]
        if timeframe is Timeframe.W1:
            times = [t - datetime.fromtimestamp(t, UTC).weekday() * 86400 for t in times]
        return CandleSeries(
            symbol=inst.symbol,
            timeframe=timeframe,
            currency=inst.currency,
            time=times,
            open=[float(r["1. open"]) for _, r in rows],
            high=[float(r["2. high"]) for _, r in rows],
            low=[float(r["3. low"]) for _, r in rows],
            close=[float(r["4. close"]) for _, r in rows],
            volume=[float(r["5. volume"]) for _, r in rows],
            last_closed=not times or times[-1] + timeframe.seconds <= time.time(),
            source=self.label,
            quality=Quality.EOD,
            as_of=from_ts(times[-1] + 86400 if times else time.time()),
        )

    async def fundamentals(self, inst: Instrument) -> Fundamentals:
        d = await self._get(function="OVERVIEW", symbol=inst.at(self.name))
        if not d.get("Symbol"):
            raise ProviderError(f"{self.label} führt keine Fundamentaldaten zu {inst.symbol}.")
        metrics = [
            FundamentalMetric(key=k, label=label, value=num(d.get(k)), unit=d.get("Currency") if u == "currency" else u)
            for k, label, u in _OVERVIEW
        ]
        return Fundamentals(
            symbol=inst.symbol,
            name=d.get("Name"),
            sector=d.get("Sector"),
            industry=d.get("Industry"),
            description=(d.get("Description") or "")[:900] or None,
            metrics=[m for m in metrics if m.value is not None],
            source=self.label,
            as_of=datetime.now(UTC),
        )

    async def news(self, inst: Instrument | None, limit: int) -> list[NewsItem]:
        params = {"function": "NEWS_SENTIMENT", "limit": max(limit, 1), "sort": "LATEST"}
        if inst is not None:
            params["tickers"] = inst.at(self.name) or ""
        else:
            params["topics"] = "economy_macro,financial_markets"
        data = await self._get(**params)
        return [
            NewsItem(
                title=r["title"],
                url=r.get("url"),
                summary=(r.get("summary") or "")[:400] or None,
                source=r.get("source") or self.label,
                published_at=datetime.strptime(r["time_published"], "%Y%m%dT%H%M%S").replace(tzinfo=UTC),
                symbols=[inst.symbol] if inst else [],
            )
            for r in (data.get("feed") or [])[:limit]
        ]
