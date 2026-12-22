"""Routing zwischen Anbietern, Cache mit Frische-Regeln und Währungsumrechnung.

Grundregel: Fällt ein echter Anbieter aus, wird der letzte bekannte Stand als `stale` gezeigt oder ein
Fehler gemeldet. Demo-Daten springen niemals für einen ausgefallenen echten Anbieter ein.
"""

import asyncio
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import httpx
from sqlalchemy import select

from app.cache import Cache
from app.config import Settings
from app.db import Database
from app.logging import log
from app.marketdata.hours import is_open
from app.marketdata.http import make_client
from app.marketdata.instruments import UNIVERSE, _fx
from app.marketdata.providers.alphavantage import AlphaVantageProvider
from app.marketdata.providers.binance import BinanceProvider
from app.marketdata.providers.coingecko import CoinGeckoProvider
from app.marketdata.providers.demo import DemoProvider
from app.marketdata.providers.fmp import FmpProvider
from app.marketdata.providers.frankfurter import FrankfurterProvider
from app.marketdata.providers.rss import RssProvider
from app.marketdata.providers.twelvedata import TwelveDataProvider
from app.marketdata.types import (
    AssetClass,
    CandleSeries,
    Capability,
    DataError,
    DataUnavailable,
    Fundamentals,
    Instrument,
    NewsItem,
    NotOffered,
    Provider,
    Quality,
    Quote,
    Timeframe,
)
from app.models import Instrument as InstrumentRow

KEEP = 7 * 86400
FETCH_BARS = 700
"""Genug Vorlauf, damit EMA 200 über 500 angezeigte Kerzen definiert ist."""
METERED = {"twelvedata", "fmp", "alphavantage"}
"""Anbieter mit engem Abrufkontingent."""
CANDLE_TTL = {
    Timeframe.M1: 20,
    Timeframe.M5: 60,
    Timeframe.M15: 120,
    Timeframe.H1: 300,
    Timeframe.H4: 900,
    Timeframe.D1: 1800,
    Timeframe.W1: 3600,
}
_MINOR_UNITS = {"GBp": ("GBP", 0.01), "GBX": ("GBP", 0.01), "ZAc": ("ZAR", 0.01), "ILA": ("ILS", 0.01)}


@dataclass(frozen=True)
class FxRate:
    rate: float
    source: str
    quality: Quality | None
    as_of: datetime | None
    stale: bool = False


def build_providers(settings: Settings, cache: Cache, client: httpx.AsyncClient) -> list[Provider]:
    """Reihenfolge = Priorität."""
    if settings.data_mode == "demo":
        return []
    providers: list[Provider] = []
    if settings.enable_binance:
        providers.append(BinanceProvider(client, settings.binance_rest_url, settings.binance_ws_url))
    if settings.twelvedata_api_key:
        providers.append(
            TwelveDataProvider(
                client,
                settings.twelvedata_url,
                settings.twelvedata_api_key.get_secret_value(),
                cache,
                settings.twelvedata_per_minute,
                settings.twelvedata_per_day,
                settings.twelvedata_realtime,
            )
        )
    if settings.fmp_api_key:
        providers.append(
            FmpProvider(client, settings.fmp_url, settings.fmp_api_key.get_secret_value(), cache, settings.fmp_per_day)
        )
    if settings.alphavantage_api_key:
        providers.append(
            AlphaVantageProvider(
                client,
                settings.alphavantage_url,
                settings.alphavantage_api_key.get_secret_value(),
                cache,
                settings.alphavantage_per_day,
            )
        )
    if settings.enable_coingecko:
        key = settings.coingecko_api_key.get_secret_value() if settings.coingecko_api_key else None
        providers.append(CoinGeckoProvider(client, settings.coingecko_url, key))
    if settings.enable_frankfurter:
        providers.append(FrankfurterProvider(client, settings.frankfurter_url))
    if settings.rss_feeds:
        providers.append(RssProvider(client, settings.rss_feeds))
    return providers


class MarketData:
    def __init__(self, settings: Settings, cache: Cache, db: Database, providers: list[Provider] | None = None) -> None:
        self.settings, self.cache, self.db = settings, cache, db
        self.client = make_client()
        self.providers = build_providers(settings, cache, self.client) if providers is None else providers
        self.demo = DemoProvider()
        self._custom: dict[str, Instrument] = {}
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._health: dict[str, str | None] = {}

    async def close(self) -> None:
        await self.client.aclose()

    # --- Instrumente -----------------------------------------------------------

    async def instrument(self, symbol: str) -> Instrument:
        if inst := UNIVERSE.get(symbol) or self._custom.get(symbol):
            return inst
        async with self.db.session() as session:
            row = await session.get(InstrumentRow, symbol)
        if row is None:
            raise DataUnavailable(f"Unbekanntes Instrument: {symbol}")
        self._custom[symbol] = Instrument.model_validate(row.data)
        return self._custom[symbol]

    async def instruments(self) -> list[Instrument]:
        async with self.db.session() as session:
            rows = (await session.scalars(select(InstrumentRow))).all()
        for row in rows:
            self._custom.setdefault(row.symbol, Instrument.model_validate(row.data))
        return [*UNIVERSE.values(), *self._custom.values()]

    async def search(self, query: str) -> list[Instrument]:
        q = query.strip().lower()
        known = await self.instruments()
        hits = [i for i in known if q in i.symbol.lower() or q in i.name.lower()]
        seen = {i.symbol for i in known}
        for provider in self.providers:
            if not provider.can_search or len(q) < 2:
                continue
            cached = await self.cache.get(f"search:{provider.name}:{q}")
            try:
                if cached:
                    found = [Instrument.model_validate(x) for x in cached[0]]
                else:
                    found = await provider.search(query.strip())
                    await self.cache.put(f"search:{provider.name}:{q}", [i.model_dump() for i in found], 86400)
            except DataError as err:
                log.info("search_failed", provider=provider.name, error=str(err))
                continue
            for inst in found:
                if inst.symbol not in seen:
                    seen.add(inst.symbol)
                    hits.append(inst)
                    # Nur Treffer aus einer echten Anbieterantwort dürfen später registriert werden.
                    await self.cache.put(f"candidate:{inst.symbol}", inst.model_dump(), 86400)
        return hits[:25]

    async def register(self, symbol: str) -> Instrument:
        """Übernimmt einen Suchtreffer dauerhaft in das Universum."""
        try:
            return await self.instrument(symbol)
        except DataUnavailable:
            candidate = await self.cache.get(f"candidate:{symbol}")
            if candidate is None:
                raise
        inst = Instrument.model_validate(candidate[0])
        async with self.db.session() as session:
            await session.merge(InstrumentRow(symbol=inst.symbol, data=inst.model_dump(mode="json")))
            await session.commit()
        self._custom[inst.symbol] = inst
        return inst

    # --- Routing ---------------------------------------------------------------

    def route(self, inst: Instrument, cap: Capability) -> list[Provider]:
        real = [p for p in self.providers if p.supports(inst, cap)]
        if real or self.settings.data_mode == "live":
            return real
        return [self.demo] if self.demo.supports(inst, cap) else []

    def uses_demo(self, inst: Instrument) -> bool:
        return self.demo in self.route(inst, Capability.QUOTE)

    def _note(self, provider: Provider, error: str | None) -> None:
        self._health[provider.name] = error

    def provider_status(self) -> list[dict[str, Any]]:
        return [
            {"name": p.name, "label": p.label, "error": self._health.get(p.name), "used": p.name in self._health}
            for p in [*self.providers, *([] if self.settings.data_mode == "live" else [self.demo])]
        ]

    # --- Kurse -----------------------------------------------------------------

    def _quote_ttl(self, inst: Instrument) -> int:
        chain = self.route(inst, Capability.QUOTE)
        first = chain[0].name if chain else ""
        if first in METERED and not is_open(inst):
            return 7200
        return {"binance": 5, "demo": 2, "coingecko": 60, "frankfurter": 1800, "fmp": 300, "alphavantage": 7200}.get(
            first, self.settings.twelvedata_quote_ttl
        )

    async def store_quote(self, quote: Quote) -> None:
        await self.cache.put(f"q:{quote.symbol}", quote.model_dump(mode="json"), KEEP)

    async def quotes(self, symbols: list[str]) -> tuple[dict[str, Quote], dict[str, str]]:
        """Liefert (Kurse, Fehler je Symbol)."""
        symbols = list(dict.fromkeys(symbols))
        instruments, errors = {}, {}
        for s in symbols:
            try:
                instruments[s] = await self.instrument(s)
            except DataError as err:
                errors[s] = str(err)
        names = list(instruments)
        result: dict[str, Quote] = {}
        old: dict[str, Quote] = {}
        for s, hit in zip(names, await self.cache.get_many([f"q:{s}" for s in names]), strict=True):
            if hit is None:
                continue
            quote = Quote.model_validate(hit[0])
            if (quote.quality is Quality.DEMO) != self.uses_demo(instruments[s]):
                continue  # Datenmodus wurde gewechselt; alter Stand gehört zur anderen Welt.
            if hit[1] <= self._quote_ttl(instruments[s]):
                result[s] = quote
            else:
                old[s] = quote
        missing = [s for s in names if s not in result]
        level = 0
        while missing:
            groups: dict[str, tuple[Provider, list[Instrument]]] = {}
            for s in missing:
                chain = self.route(instruments[s], Capability.QUOTE)
                if level < len(chain):
                    groups.setdefault(chain[level].name, (chain[level], []))[1].append(instruments[s])
                elif not chain:
                    errors.setdefault(s, "Kein Datenanbieter für dieses Instrument konfiguriert.")
            if not groups:
                break
            fetched = await asyncio.gather(*(self._fetch_quotes(p, items) for p, items in groups.values()))
            for got, failed in fetched:
                result.update(got)
                errors.update(failed)
            missing = [s for s in missing if s not in result]
            level += 1
        for s in missing:
            if s in old:
                result[s] = old[s].model_copy(update={"stale": True})
        for s in result:
            errors.pop(s, None)
        return result, errors

    async def _fetch_quotes(
        self, provider: Provider, items: list[Instrument]
    ) -> tuple[dict[str, Quote], dict[str, str]]:
        async with self._locks[f"quotes:{provider.name}"]:
            try:
                got = await provider.quotes(items)
            except DataError as err:
                self._note(provider, str(err))
                return {}, {i.symbol: str(err) for i in items}
            except (KeyError, ValueError, TypeError, IndexError) as err:
                log.error("provider_format", provider=provider.name, error=repr(err))
                self._note(provider, "Unerwartetes Antwortformat.")
                return {}, {i.symbol: f"{provider.label}: unerwartetes Antwortformat." for i in items}
        self._note(provider, None)
        for quote in got.values():
            await self.store_quote(quote)
        return got, {i.symbol: f"{provider.label} liefert keinen Kurs." for i in items if i.symbol not in got}

    async def quote(self, symbol: str) -> Quote:
        quotes, errors = await self.quotes([symbol])
        if symbol not in quotes:
            raise DataUnavailable(errors.get(symbol, "Kein Kurs verfügbar."))
        return quotes[symbol]

    # --- Kerzen ----------------------------------------------------------------

    async def candles(self, symbol: str, timeframe: Timeframe, limit: int = 500) -> CandleSeries:
        inst = await self.instrument(symbol)
        chain = self.route(inst, Capability.CANDLES)
        if not chain:
            raise DataUnavailable("Kein Datenanbieter für dieses Instrument konfiguriert.")
        demo = chain == [self.demo]
        key = f"c:{'demo:' if demo else ''}{symbol}:{timeframe.value}"

        async def cached(max_age: float) -> CandleSeries | None:
            hit = await self.cache.get(key)
            return CandleSeries.model_validate(hit[0]) if hit and hit[1] <= max_age else None

        ttl = 3 if demo else CANDLE_TTL[timeframe]
        if chain[0].name in METERED:
            ttl = max(ttl, min(timeframe.seconds // 2, 6 * 3600))
        if series := await cached(ttl):
            return _tail(series, limit)
        async with self._locks[key]:
            if series := await cached(ttl):
                return _tail(series, limit)
            messages, offered = [], False
            for provider in chain:
                try:
                    series = await provider.candles(inst, timeframe, FETCH_BARS)
                    if not series.time:
                        raise DataUnavailable(f"{provider.label} liefert keine Kursdaten.")
                except DataError as err:
                    messages.append(str(err))
                    if not isinstance(err, NotOffered):
                        offered = True
                        self._note(provider, str(err))
                    continue
                except (KeyError, ValueError, TypeError, IndexError) as err:
                    log.error("provider_format", provider=provider.name, error=repr(err))
                    messages.append(f"{provider.label}: unerwartetes Antwortformat.")
                    offered = True
                    self._note(provider, "Unerwartetes Antwortformat.")
                    continue
                self._note(provider, None)
                await self.cache.put(key, series.model_dump(mode="json"), KEEP)
                return _tail(series, limit)
            if stale := await cached(KEEP):
                return _tail(stale.model_copy(update={"stale": True}), limit)
        text = " · ".join(dict.fromkeys(messages))
        raise DataUnavailable(text) if offered else NotOffered(text)

    # --- Fundamentaldaten und News ----------------------------------------------

    async def fundamentals(self, symbol: str) -> Fundamentals:
        inst = await self.instrument(symbol)
        if inst.asset_class is not AssetClass.STOCK:
            raise DataUnavailable("Fundamentaldaten gibt es nur für Aktien.")
        key = f"f:{symbol}"
        hit = await self.cache.get(key)
        if hit and hit[1] < 86400:
            return Fundamentals.model_validate(hit[0])
        message = "Keine Quelle für Fundamentaldaten verbunden (FMP oder Alpha Vantage)."
        for provider in self.route(inst, Capability.FUNDAMENTALS):
            try:
                data = await provider.fundamentals(inst)
            except (DataError, KeyError, ValueError, TypeError) as err:
                message = str(err) if isinstance(err, DataError) else f"{provider.label}: unerwartetes Antwortformat."
                self._note(provider, message)
                continue
            self._note(provider, None)
            await self.cache.put(key, data.model_dump(mode="json"), KEEP)
            return data
        if hit:
            return Fundamentals.model_validate(hit[0])
        raise DataUnavailable(message)

    async def news(self, symbol: str | None = None, limit: int = 12) -> list[NewsItem]:
        inst = await self.instrument(symbol) if symbol else None
        key = f"n:{self.settings.data_mode}:{symbol or '*'}"
        hit = await self.cache.get(key)
        if hit and hit[1] < 900:
            return [NewsItem.model_validate(n) for n in hit[0]][:limit]
        chain = (
            [p for p in self.providers if p.supports(inst, Capability.NEWS)]
            if inst
            else [p for p in self.providers if p.has_market_news]
        )
        if not chain and not self.providers and self.settings.data_mode != "live":
            return await self.demo.news(inst, limit)
        message = "Keine News-Quelle für dieses Instrument verbunden."
        for provider in chain:
            try:
                items = await provider.news(inst, 25)
            except (DataError, KeyError, ValueError, TypeError) as err:
                message = str(err) if isinstance(err, DataError) else f"{provider.label}: unerwartetes Antwortformat."
                self._note(provider, message)
                continue
            self._note(provider, None)
            await self.cache.put(key, [n.model_dump(mode="json") for n in items], KEEP)
            return items[:limit]
        if hit:
            return [NewsItem.model_validate(n) for n in hit[0]][:limit]
        raise DataUnavailable(message)

    # --- Währungen --------------------------------------------------------------

    async def fx(self, source: str, target: str) -> FxRate:
        """Wie viele Einheiten `target` ist eine Einheit `source` wert?"""
        source, factor = _MINOR_UNITS.get(source, (source, 1.0))
        if source == target:
            return FxRate(factor, "–", None, None)
        for symbol, invert in ((f"{source}-{target}", False), (f"{target}-{source}", True)):
            if symbol in UNIVERSE:
                q = await self.quote(symbol)
                return FxRate(factor * (1 / q.price if invert else q.price), q.source, q.quality, q.as_of, q.stale)
        if "EUR" not in (source, target):
            a, b = await self.fx(source, "EUR"), await self.fx("EUR", target)
            return FxRate(factor * a.rate * b.rate, a.source, a.quality, a.as_of, a.stale or b.stale)
        other = target if source == "EUR" else source
        self._custom.setdefault(f"EUR-{other}", _fx("EUR", other))
        if self.uses_demo(self._custom[f"EUR-{other}"]):
            raise DataUnavailable(f"Kein Umrechnungskurs EUR/{other} verfügbar.")
        q = await self.quote(f"EUR-{other}")
        return FxRate(factor * (q.price if source == "EUR" else 1 / q.price), q.source, q.quality, q.as_of, q.stale)

    def mode(self) -> Literal["live", "mixed", "demo"]:
        """Zusammenfassung für die Statusanzeige: Woher kommen Kurse aktuell?"""
        demo = {self.uses_demo(i) for i in UNIVERSE.values()}
        return "mixed" if len(demo) == 2 else ("demo" if True in demo else "live")


def _tail(series: CandleSeries, limit: int) -> CandleSeries:
    if len(series.time) <= limit:
        return series
    return series.model_copy(
        update={k: getattr(series, k)[-limit:] for k in ("time", "open", "high", "low", "close", "volume")}
    )
