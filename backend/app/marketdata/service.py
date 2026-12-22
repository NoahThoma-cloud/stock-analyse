"""Routing zwischen Anbietern, Cache mit Frische-Regeln und Währungsumrechnung.

Grundregel: Fällt ein echter Anbieter aus, wird der letzte bekannte Stand als `stale` gezeigt oder ein
Fehler gemeldet. Demo-Daten springen niemals für einen ausgefallenen echten Anbieter ein.
"""

import asyncio
import contextlib
import random
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
from sqlalchemy import select

from app.cache import Cache
from app.config import Settings
from app.db import Database
from app.logging import log
from app.marketdata.bars import BUILT_FROM, DEEP_BARS, combine, current, extend, tail
from app.marketdata.hours import (
    bar_end,
    closed_since,
    is_open,
    last_open,
    seconds_to_close,
    traded_since,
)
from app.marketdata.http import make_client
from app.marketdata.instruments import UNIVERSE, _fx
from app.marketdata.newsdesk import arrange
from app.marketdata.providers.alphavantage import AlphaVantageProvider
from app.marketdata.providers.binance import BinanceProvider
from app.marketdata.providers.coingecko import CoinGeckoProvider
from app.marketdata.providers.demo import DemoProvider
from app.marketdata.providers.fmp import FmpProvider
from app.marketdata.providers.frankfurter import FrankfurterProvider
from app.marketdata.providers.rss import RssProvider
from app.marketdata.providers.sec import SecProvider
from app.marketdata.providers.twelvedata import TwelveDataProvider
from app.marketdata.types import (
    AssetClass,
    CandleSeries,
    Capability,
    CompanyEvents,
    DataError,
    DataUnavailable,
    FundamentalMetric,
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
LONGEST_PACE = 1500.0
"""Sekunden. Länger wird der Abstand zwischen zwei Kursen im Handel nicht, sonst lösen Stops zu spät aus."""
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
    if settings.enable_sec:
        providers.append(SecProvider(client, cache, settings.sec_contact))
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
            return [p for p in real if p.denied(inst) is None] or real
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

    async def _pace(self, provider: Provider, instruments: list[Instrument]) -> float:
        """Abstand zwischen zwei Kursabrufen, mit dem das Tageskontingent bis Handelsschluss reicht."""
        now, key = time.time(), f"active:{provider.name}"
        active = [i for i in instruments if i.asset_class in (AssetClass.STOCK, AssetClass.ETF) and is_open(i)]
        if not active:
            return self.settings.twelvedata_quote_ttl
        async with self.cache.redis.pipeline() as pipe:
            pipe.zadd(key, {i.symbol: now for i in active})
            pipe.zremrangebyscore(key, 0, now - 600)
            pipe.zcard(key)
            pipe.expire(key, 1200)
            count = int((await pipe.execute())[2])
        per_day = getattr(provider, "per_day", None) or 800
        per_minute = getattr(provider, "per_minute", None) or 60
        # Drei Viertel für Kurse, der Rest bleibt für Kerzen und neue Werte.
        left = max(1.0, 0.75 * (per_day - await self.cache.budget_used(provider.name)))
        remaining = max(seconds_to_close(i) for i in active)
        pace = max(remaining * count / left, 60 * count / (0.75 * per_minute))
        return min(LONGEST_PACE, max(pace, self.settings.twelvedata_quote_ttl))

    def _quote_fresh(self, inst: Instrument, provider: Provider | None, age: float, pace: float) -> bool:
        name = provider.name if provider else ""
        if provider is None or not provider.metered:
            ttl = {"binance": 5, "demo": 2, "coingecko": 60, "frankfurter": 1800}.get(name, 60)
            return age <= ttl
        fetched = datetime.now(UTC) - timedelta(seconds=age)
        if name == "alphavantage":  # Nur Schlusskurse
            return not closed_since(inst, fetched)
        if inst.asset_class is AssetClass.FOREX:
            return age <= max(pace, 1800) or not is_open(inst)
        return age <= pace or not traded_since(inst, fetched)

    async def store_quote(self, quote: Quote) -> None:
        await self.cache.put(f"q:{quote.symbol}", quote.model_dump(mode="json"), KEEP)

    async def quotes(
        self, symbols: list[str], *, lazy: bool = False, max_age: float | None = None
    ) -> tuple[dict[str, Quote], dict[str, str]]:
        """Liefert (Kurse, Fehler je Symbol).

        `lazy`: Übersichten über viele Werte. Bei Anbietern mit engem Kontingent wird nichts abgerufen, sondern der
        letzte bekannte Kurs gezeigt; der Hintergrunddienst füllt die Lücken. `max_age`: für Orders, höchstens so alt.
        """
        symbols = list(dict.fromkeys(symbols))
        instruments, errors = {}, {}
        for s in symbols:
            try:
                instruments[s] = await self.instrument(s)
            except DataError as err:
                errors[s] = str(err)
        names = list(instruments)
        chains = {s: self.route(i, Capability.QUOTE) for s, i in instruments.items()}
        first = {s: chain[0] if chain else None for s, chain in chains.items()}
        pace: dict[str, float] = {}
        if not lazy:
            for source in {p.name: p for p in first.values() if p and p.metered}.values():
                pace[source.name] = await self._pace(source, [instruments[s] for s in names if first[s] is source])
        result: dict[str, Quote] = {}
        old: dict[str, Quote] = {}
        ages: dict[str, float] = {}
        for s, hit in zip(names, await self.cache.get_many([f"q:{s}" for s in names]), strict=True):
            if hit is None:
                continue
            quote = Quote.model_validate(hit[0])
            if (quote.quality is Quality.DEMO) != self.uses_demo(instruments[s]):
                continue  # Datenmodus wurde gewechselt; alter Stand gehört zur anderen Welt.
            inst, provider = instruments[s], first[s]
            if lazy and provider and provider.metered:
                if quote.as_of < last_open(inst) and quote.quality is not Quality.DEMO:
                    quote = quote.model_copy(update={"quality": Quality.EOD})
                result[s] = quote
                continue
            limit = pace.get(provider.name, 0) if provider else 0
            if max_age is not None:
                limit = min(limit, max_age)
            if self._quote_fresh(inst, provider, hit[1], limit):
                result[s] = quote
            else:
                old[s], ages[s] = quote, hit[1]
        missing = [s for s in names if s not in result]
        waiting = [s for s in missing if lazy and (p := first[s]) and p.metered]
        for s in waiting:
            errors[s] = "Noch kein Kurs geladen. Atlas holt ihn im Hintergrund nach."
        # Reicht das Minutenkontingent nicht für alle, kommen die ältesten Kurse zuerst dran.
        missing = sorted((s for s in missing if s not in waiting), key=lambda s: -ages.get(s, float("inf")))
        level = 0
        while missing:
            groups: dict[str, tuple[Provider, list[Instrument]]] = {}
            for s in missing:
                chain = chains[s]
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
                # Wartet ein Wert nur auf den nächsten freien Abruf, ist das noch keine Störung.
                waiting_turn = (p := first[s]) is not None and p.metered and ages[s] <= LONGEST_PACE
                result[s] = old[s].model_copy(update={"stale": not waiting_turn})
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
        missing = [i for i in items if i.symbol not in got]
        return got, {i.symbol: provider.denied(i) or f"{provider.label} liefert keinen Kurs." for i in missing}

    async def quote(self, symbol: str, max_age: float | None = None) -> Quote:
        quotes, errors = await self.quotes([symbol], max_age=max_age)
        if symbol not in quotes:
            raise DataUnavailable(errors.get(symbol, "Kein Kurs verfügbar."))
        return quotes[symbol]

    async def fill_closes(self) -> None:
        """Holt nach und nach Schlusskurse für Übersichten, solange das Kontingent des Anbieters das zulässt."""
        due: dict[str, tuple[Provider, list[Instrument]]] = {}
        known = [i for i in await self.instruments() if i.asset_class in (AssetClass.STOCK, AssetClass.ETF)]
        hits = await self.cache.get_many([f"q:{i.symbol}" for i in known])
        for inst, hit in zip(known, hits, strict=True):
            provider = next(iter(self.route(inst, Capability.QUOTE)), None)
            if provider is None or not provider.metered or provider.denied(inst):
                continue
            fetched = datetime.now(UTC) - timedelta(seconds=hit[1]) if hit and hit[0]["quality"] != "demo" else None
            if fetched is None or closed_since(inst, fetched):
                due.setdefault(provider.name, (provider, []))[1].append(inst)
        for provider, items in due.values():
            per_day = getattr(provider, "per_day", None) or 800
            if await self.cache.budget_used(provider.name) < 0.6 * per_day:
                await self._fetch_quotes(provider, random.sample(items, min(3, len(items))))

    # --- Kerzen ----------------------------------------------------------------

    async def candles(self, symbol: str, timeframe: Timeframe, limit: int = 500) -> CandleSeries:
        inst = await self.instrument(symbol)
        chain = self.route(inst, Capability.CANDLES)
        if not chain:
            raise DataUnavailable("Kein Datenanbieter für dieses Instrument konfiguriert.")
        demo, metered = chain == [self.demo], chain[0].metered
        key = f"c:{'demo:' if demo else ''}{symbol}:{timeframe.value}"
        base = BUILT_FROM.get(timeframe)
        if metered and base and any(p.deep_history for p in chain):
            with contextlib.suppress(DataError):
                source = await self.candles(symbol, base, 1)  # Füllt auch den Speicher der höheren Zeiteinheit.
                if (hit := await self.cache.get(key)) and hit[0]["source"] == source.source:
                    series = CandleSeries.model_validate(hit[0]).model_copy(update={"stale": source.stale})
                    return tail(await self._live(inst, series, hit[1]), limit)

        async def cached(any_age: bool = False) -> CandleSeries | None:
            hit = await self.cache.get(key)
            if hit is None:
                return None
            series = CandleSeries.model_validate(hit[0])
            if not metered:
                return series if any_age or hit[1] <= (3 if demo else CANDLE_TTL[timeframe]) else None
            fetched = datetime.now(UTC) - timedelta(seconds=hit[1])
            if any_age or current(inst, series, fetched, CANDLE_TTL[timeframe]):
                return await self._live(inst, series, hit[1])
            return None

        if known := await cached():
            return tail(known, limit)
        async with self._locks[key]:
            if known := await cached():
                return tail(known, limit)
            messages, offered = [], False
            for provider in chain:
                deep = provider.deep_history and timeframe in DEEP_BARS
                try:
                    series = await provider.candles(inst, timeframe, DEEP_BARS[timeframe] if deep else FETCH_BARS)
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
                if deep:
                    higher = Timeframe.H4 if timeframe is Timeframe.H1 else Timeframe.W1
                    built = tail(combine(inst, series, higher), FETCH_BARS)
                    target = f"c:{symbol}:{higher.value}"
                    await self.cache.put(target, built.model_dump(mode="json"), KEEP)
                    series = tail(series, FETCH_BARS)
                await self.cache.put(key, series.model_dump(mode="json"), KEEP)
                return tail(await self._live(inst, series, 0) if metered else series, limit)
            if stale := await cached(any_age=True):
                return tail(stale.model_copy(update={"stale": True}), limit)
        text = " ".join(dict.fromkeys(messages))
        raise DataUnavailable(text) if offered else NotOffered(text)

    async def _live(self, inst: Instrument, series: CandleSeries, age: float) -> CandleSeries:
        """Schreibt die laufende Kerze mit dem letzten Kurs fort. Das ersetzt teure Kerzenabrufe."""
        fetched = datetime.now(UTC) - timedelta(seconds=age)
        hit = await self.cache.get(f"q:{inst.symbol}")
        quote = Quote.model_validate(hit[0]) if hit else None
        if quote and quote.quality is not Quality.DEMO and quote.as_of > series.as_of and not series.stale:
            series = extend(inst, series, quote)
        # Fertig ist eine Kerze nur, wenn sie nach ihrem Ende geladen wurde. Signale rechnen nur mit fertigen.
        return series.model_copy(update={"last_closed": fetched >= bar_end(inst, series.timeframe, series.time[-1])})

    async def forget(self, symbol: str) -> None:
        """Verwirft gespeicherte Kurse, z. B. nach einem Aktiensplit."""
        await self.cache.redis.delete(f"q:{symbol}", *(f"c:{symbol}:{tf.value}" for tf in Timeframe))

    # --- Fundamentaldaten und News ----------------------------------------------

    async def fundamentals(self, symbol: str) -> Fundamentals:
        inst = await self.instrument(symbol)
        if inst.asset_class is not AssetClass.STOCK:
            raise DataUnavailable("Fundamentaldaten gibt es nur für Aktien.")
        key = f"f:{symbol}"
        hit = await self.cache.get(key)
        if hit and hit[1] < 86400:
            return Fundamentals.model_validate(hit[0])
        message = (
            "Zu diesem Wert gibt es keine kostenlosen Bilanzzahlen. US-Firmen kommen direkt von der Börsenaufsicht."
        )
        for provider in self.route(inst, Capability.FUNDAMENTALS):
            try:
                data = await provider.fundamentals(inst)
            except (DataError, KeyError, ValueError, TypeError) as err:
                message = str(err) if isinstance(err, DataError) else f"{provider.label}: unerwartetes Antwortformat."
                self._note(provider, message)
                continue
            self._note(provider, None)
            data = await self._valued(data)
            await self.cache.put(key, data.model_dump(mode="json"), KEEP)
            return data
        if hit:
            return Fundamentals.model_validate(hit[0])
        raise DataUnavailable(message)

    async def _valued(self, data: Fundamentals) -> Fundamentals:
        """Ergänzt Kennzahlen, die einen Kurs brauchen, wenn die Quelle nur Bilanzzahlen liefert."""
        have = {m.key: m for m in data.metrics}
        eps, shares = have.get("eps"), have.get("shares")
        if eps is None or not isinstance(eps.value, float):
            return data
        try:
            quote = await self.quote(data.symbol)
        except DataError:
            return data
        if quote.quality is Quality.DEMO or eps.unit != quote.currency:
            return data
        extra = []
        if shares and isinstance(shares.value, float):
            value = quote.price * shares.value
            extra.append(FundamentalMetric(key="cap", label="Börsenwert", value=value, unit=quote.currency))
        if eps.value > 0:
            extra.append(FundamentalMetric(key="pe", label="KGV (12 Monate)", value=quote.price / eps.value))
        paid = have.get("dividend")
        if paid and isinstance(paid.value, float):
            extra.append(
                FundamentalMetric(key="yield", label="Dividendenrendite", value=paid.value / quote.price, unit="ratio")
            )
        return data.model_copy(update={"metrics": [*extra, *data.metrics]})

    async def news(self, symbol: str | None = None, limit: int = 12) -> list[NewsItem]:
        """Meldungen aller verbundenen Quellen, zusammengefasst und nach Bedeutung geordnet."""
        inst = await self.instrument(symbol) if symbol else None
        chain = [p for p in self.providers if (p.supports(inst, Capability.NEWS) if inst else p.has_market_news)]
        if not chain:
            if not self.providers and self.settings.data_mode != "live":
                return arrange(await self.demo.news(inst, limit), inst)
            raise DataUnavailable("Für diesen Wert ist keine Nachrichtenquelle verbunden.")
        results = await asyncio.gather(*(self._news_from(p, inst) for p in chain))
        items = [n for found, _ in results for n in found]
        if not items:
            errors = [e for _, e in results if e]
            if len(errors) == len(chain):
                raise DataUnavailable(" ".join(dict.fromkeys(errors)))
            return []
        return arrange(items, inst)[:limit]

    async def _news_from(self, provider: Provider, inst: Instrument | None) -> tuple[list[NewsItem], str | None]:
        """(Meldungen, Fehler) einer Quelle. Fällt sie aus, bleiben die anderen und ihr letzter Stand sichtbar."""
        key = f"n:{provider.name}:{inst.symbol if inst else '*'}"
        async with self._locks[key]:
            hit = await self.cache.get(key)
            doc = hit[0] if hit else {"items": [], "error": None}
            # Nach einem Fehler kurz warten, statt eine gestörte Quelle zu bedrängen.
            if not hit or hit[1] > (300 if doc["error"] else provider.news_ttl):
                try:
                    found = await provider.news(inst, 40)
                    doc = {"items": [n.model_dump(mode="json") for n in found], "error": None}
                except DataUnavailable:  # Die Quelle antwortet, führt aber nichts zu diesem Wert.
                    doc = {"items": [], "error": None}
                except (DataError, KeyError, ValueError, TypeError) as err:
                    known = isinstance(err, DataError)
                    doc["error"] = str(err) if known else f"{provider.label}: unerwartetes Antwortformat."
                self._note(provider, doc["error"])
                await self.cache.put(key, doc, KEEP)
        return [NewsItem.model_validate(n) for n in doc["items"]], doc["error"]

    async def events(self, symbol: str) -> CompanyEvents:
        """Nächster Berichtstermin. Ein bestätigter Termin schlägt die Schätzung aus den Vorjahren."""
        inst = await self.instrument(symbol)
        if inst.asset_class is not AssetClass.STOCK:
            raise DataUnavailable("Berichtstermine gibt es nur für Aktien.")
        key = f"e:{symbol}"
        if (hit := await self.cache.get(key)) and hit[1] < 6 * 3600:
            return CompanyEvents.model_validate(hit[0])
        found: list[CompanyEvents] = []
        message = "Zu diesem Wert ist kein Berichtstermin bekannt."
        for provider in self.providers:
            if not provider.supports(inst, Capability.EVENTS):
                continue
            try:
                found.append(await provider.events(inst))
            except (DataError, KeyError, ValueError, TypeError) as err:
                message = str(err) if isinstance(err, DataError) else f"{provider.label}: unerwartetes Antwortformat."
        if not found:
            raise DataUnavailable(message)
        best = next((e for e in found if e.next_report and not e.estimated), None) or found[0]
        last = next((e.last_report for e in found if e.last_report), None)
        best = best.model_copy(update={"last_report": last})
        await self.cache.put(key, best.model_dump(mode="json"), KEEP)
        return best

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
