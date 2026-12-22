"""Alpha Vantage – Reserve für Aktien/ETFs (Tageskurse), Fundamentaldaten und News. 25 Abrufe/Tag im Gratistarif."""

import csv
import io
import time
from datetime import UTC, date, datetime
from typing import Any

import httpx

from app.cache import Cache
from app.marketdata.hours import exchange_of, session
from app.marketdata.http import from_ts, get_json, num
from app.marketdata.types import (
    AssetClass,
    CandleSeries,
    Capability,
    CompanyEvents,
    DataUnavailable,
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


_MOMENT = {"pre-market": ", vor Börsenbeginn", "post-market": ", nach Börsenschluss"}


class AlphaVantageProvider(Provider):
    name = "alphavantage"
    label = "Alpha Vantage"
    metered = True
    news_ttl = 6 * 3600

    def __init__(self, client: httpx.AsyncClient, url: str, api_key: str, cache: Cache, per_day: int) -> None:
        self.client, self.url, self.cache, self.per_day = client, url, cache, per_day
        self._key = api_key

    def supports(self, inst: Instrument, cap: Capability) -> bool:
        if inst.at(self.name) is None:
            return False
        if cap is Capability.FUNDAMENTALS:
            return inst.asset_class is AssetClass.STOCK
        if cap is Capability.EVENTS:
            return inst.asset_class is AssetClass.STOCK and self._us_ticker(inst) is not None
        return cap in (Capability.QUOTE, Capability.CANDLES, Capability.NEWS)

    def _us_ticker(self, inst: Instrument) -> str | None:
        """Der Terminkalender kennt nur US-Notierungen. SAP etwa ist auch in New York gelistet."""
        return inst.at(self.name) if inst.currency == "USD" else inst.at("sec")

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

    async def _daily(self, inst: Instrument) -> dict[str, dict[str, str]]:
        """Tageskerzen, kurz zwischengespeichert: Kurs und Chart teilen sich so einen Abruf."""
        key = f"av:daily:{inst.symbol}"
        if (hit := await self.cache.get(key)) and hit[1] < 900:
            return hit[0]
        # `compact` = letzte 100 Tage; `full` ist im Gratistarif nicht enthalten.
        data = await self._get(function="TIME_SERIES_DAILY", symbol=inst.at(self.name), outputsize="compact")
        rows = data.get("Time Series (Daily)") or {}
        if rows:
            await self.cache.put(key, rows, 900)
        return rows

    async def quotes(self, instruments: list[Instrument]) -> dict[str, Quote]:
        out: dict[str, Quote] = {}
        for inst in instruments:
            try:
                rows = sorted((await self._daily(inst)).items())[-2:]
            except ProviderError:
                if out:  # Kontingent mitten in der Liste erschöpft: Das bisher Geladene bleibt.
                    break
                raise
            if not rows:
                continue
            day, r = rows[-1]
            price, before = float(r["4. close"]), float(rows[0][1]["4. close"]) if len(rows) == 2 else None
            closed = session(exchange_of(inst), date.fromisoformat(day))
            out[inst.symbol] = Quote(
                symbol=inst.symbol,
                price=price,
                currency=inst.currency,
                change=price - before if before else None,
                change_pct=(price / before - 1) * 100 if before else None,
                open=num(r.get("1. open")),
                high=num(r.get("2. high")),
                low=num(r.get("3. low")),
                volume=num(r.get("5. volume")),
                volume_unit="Stück",
                as_of=min(closed[1].astimezone(UTC), datetime.now(UTC)) if closed else datetime.now(UTC),
                source=self.label,
                quality=Quality.EOD,
            )
        return out

    async def candles(self, inst: Instrument, timeframe: Timeframe, limit: int) -> CandleSeries:
        if timeframe not in (Timeframe.D1, Timeframe.W1):
            raise NotOffered(f"{self.label} wird hier nur für Tages- und Wochenkurse verwendet.")
        if timeframe is Timeframe.D1:
            found = await self._daily(inst)
        else:
            data = await self._get(function="TIME_SERIES_WEEKLY", symbol=inst.at(self.name))
            found = data.get("Weekly Time Series") or {}
        rows = sorted(found.items())[-limit:]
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

    async def _calendar(self) -> dict[str, list[str]]:
        """Berichtstermine aller US-Firmen für drei Monate; ein Abruf pro Tag genügt für alle Aktien."""
        if (hit := await self.cache.get("av:calendar")) and hit[1] < 86400:
            return hit[0]
        if not await self.cache.spend(self.name, 1, per_day=self.per_day):
            raise RateLimited(f"{self.label}: eigenes Tageskontingent ausgeschöpft.")
        params = {"function": "EARNINGS_CALENDAR", "horizon": "3month", "apikey": self._key}
        try:
            response = await self.client.get(self.url, params=params)
            response.raise_for_status()
        except httpx.HTTPError as err:
            raise ProviderError(f"{self.label} ist nicht erreichbar.") from err
        rows = csv.DictReader(io.StringIO(response.text))
        if "reportDate" not in (rows.fieldnames or []):
            raise ProviderError(f"{self.label}: Terminkalender nicht verfügbar.")
        found: dict[str, list[str]] = {}
        for r in rows:
            found.setdefault(r["symbol"], [r["reportDate"], r.get("timeOfTheDay") or ""])
        await self.cache.put("av:calendar", found, 7 * 86400)
        return found

    async def events(self, inst: Instrument) -> CompanyEvents:
        entry = (await self._calendar()).get(self._us_ticker(inst) or "")
        if entry is None:
            raise DataUnavailable(f"{self.label} kennt keinen Berichtstermin in den nächsten drei Monaten.")
        return CompanyEvents(
            symbol=inst.symbol,
            next_report=date.fromisoformat(entry[0]),
            estimated=False,
            basis=f"laut {self.label}" + _MOMENT.get(entry[1], ""),
            source=self.label,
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
