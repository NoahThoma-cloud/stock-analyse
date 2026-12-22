"""Gemeinsame Typen aller Anbieter. Jeder Wert trägt Quelle, Qualität und Zeitpunkt."""

from abc import ABC
from datetime import date, datetime
from enum import StrEnum
from typing import ClassVar

from pydantic import BaseModel, Field


class AssetClass(StrEnum):
    STOCK = "stock"
    ETF = "etf"
    CRYPTO = "crypto"
    FOREX = "forex"


class Timeframe(StrEnum):
    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    H1 = "1h"
    H4 = "4h"
    D1 = "1d"
    W1 = "1w"

    @property
    def seconds(self) -> int:
        return _TF_SECONDS[self]

    @property
    def intraday(self) -> bool:
        return self.seconds < 86400


_TF_SECONDS = {
    Timeframe.M1: 60,
    Timeframe.M5: 300,
    Timeframe.M15: 900,
    Timeframe.H1: 3600,
    Timeframe.H4: 14400,
    Timeframe.D1: 86400,
    Timeframe.W1: 604800,
}


class Quality(StrEnum):
    REALTIME = "realtime"
    DELAYED = "delayed"
    EOD = "eod"
    """Tagesschluss- oder Referenzkurse, z. B. EZB-Fixing."""
    DEMO = "demo"
    """Synthetisch erzeugt – kein realer Marktpreis."""


class Capability(StrEnum):
    QUOTE = "quote"
    CANDLES = "candles"
    FUNDAMENTALS = "fundamentals"
    NEWS = "news"
    EVENTS = "events"
    SEARCH = "search"


class Instrument(BaseModel):
    symbol: str
    name: str
    asset_class: AssetClass
    currency: str
    exchange: str | None = None
    sector: str | None = None
    provider_symbols: dict[str, str] = Field(default_factory=dict)

    def at(self, provider: str) -> str | None:
        return self.provider_symbols.get(provider)


class Quote(BaseModel):
    symbol: str
    price: float
    currency: str
    change: float | None = None
    change_pct: float | None = None
    change_basis: str = "prev_close"
    """prev_close = ggü. Vortagesschluss · 24h = rollierende 24 Stunden."""
    open: float | None = None
    high: float | None = None
    low: float | None = None
    volume: float | None = None
    volume_unit: str | None = None
    as_of: datetime
    source: str
    quality: Quality
    stale: bool = False
    """True, wenn der Anbieter gerade nicht erreichbar ist und ein älterer Stand gezeigt wird."""


class CandleSeries(BaseModel):
    symbol: str
    timeframe: Timeframe
    currency: str
    time: list[int]
    """Kerzenbeginn, Unix-Sekunden UTC, aufsteigend."""
    open: list[float]
    high: list[float]
    low: list[float]
    close: list[float]
    volume: list[float]
    has_ohlc: bool = True
    """False bei reinen Referenzkursen (nur Schlusswert); O/H/L sind dann ohne Aussage."""
    has_volume: bool = True
    last_closed: bool = True
    """False, wenn die letzte Kerze noch läuft."""
    source: str
    quality: Quality
    as_of: datetime
    stale: bool = False

    def closed(self) -> "CandleSeries":
        """Nur abgeschlossene Kerzen – Signale dürfen nie auf laufenden Kerzen beruhen."""
        if self.last_closed or not self.time:
            return self
        cut = {k: getattr(self, k)[:-1] for k in ("time", "open", "high", "low", "close", "volume")}
        return self.model_copy(update={**cut, "last_closed": True})


class FundamentalMetric(BaseModel):
    key: str
    label: str
    value: float | str | None
    unit: str | None = None


class Fundamentals(BaseModel):
    symbol: str
    name: str | None = None
    sector: str | None = None
    industry: str | None = None
    description: str | None = None
    metrics: list[FundamentalMetric]
    source: str
    as_of: datetime


class NewsItem(BaseModel):
    title: str
    url: str | None
    summary: str | None = None
    source: str
    published_at: datetime
    symbols: list[str] = Field(default_factory=list)
    is_demo: bool = False
    official: bool = False
    """Pflichtmeldung oder Mitteilung einer Behörde, keine Presse."""
    outlets: int = 1
    """So viele Medien berichten dasselbe."""
    topic: str | None = None
    """Schlüssel aus `newsdesk.TOPICS`; der Anbieter setzt ihn, wenn er ihn sicher kennt."""
    topic_label: str | None = None
    importance: int = 0
    """0–100 nach festen Regeln, siehe `newsdesk.rate`."""
    note: str | None = None
    """Kurze Einordnung auf Deutsch."""


class CompanyEvents(BaseModel):
    """Termine eines Unternehmens. Schätzungen sind als solche gekennzeichnet."""

    symbol: str
    last_report: date | None = None
    next_report: date | None = None
    estimated: bool = True
    basis: str | None = None
    source: str


class DataError(Exception):
    """Basis aller Datenfehler; `str(err)` ist für Benutzer lesbar."""


class ProviderError(DataError):
    pass


class RateLimited(ProviderError):
    pass


class DataUnavailable(DataError):
    pass


class NotOffered(DataUnavailable):
    """Der Anbieter führt diese Zeiteinheit grundsätzlich nicht. Das ist keine Störung."""


class NotInPlan(NotOffered):
    """Der eigene Tarif des Anbieters enthält dieses Instrument nicht. Weitere Versuche kosten nur Kontingent."""


class Provider(ABC):
    """Ein Anbieter implementiert nur, was er wirklich kann, und meldet das über `supports`."""

    name: ClassVar[str]
    label: ClassVar[str]
    metered: ClassVar[bool] = False
    """Enges Abrufkontingent: Atlas fragt nur ab, wenn sich wirklich etwas geändert haben kann."""
    deep_history: ClassVar[bool] = False
    """Ein Abruf liefert genug Kerzen, um daraus auch die nächsthöhere Zeiteinheit zu bilden."""
    news_ttl: ClassVar[int] = 1200

    def supports(self, inst: Instrument, cap: Capability) -> bool:
        return False

    def denied(self, inst: Instrument) -> str | None:
        """Grund, warum der Anbieter dieses Instrument im eigenen Tarif nicht liefert."""
        return None

    async def quotes(self, instruments: list[Instrument]) -> dict[str, Quote]:
        raise NotImplementedError

    async def candles(self, inst: Instrument, timeframe: Timeframe, limit: int) -> CandleSeries:
        raise NotImplementedError

    async def fundamentals(self, inst: Instrument) -> Fundamentals:
        raise NotImplementedError

    async def news(self, inst: Instrument | None, limit: int) -> list[NewsItem]:
        raise NotImplementedError

    async def events(self, inst: Instrument) -> CompanyEvents:
        raise NotImplementedError

    async def search(self, query: str) -> list[Instrument]:
        return []

    @property
    def can_search(self) -> bool:
        return False

    @property
    def has_market_news(self) -> bool:
        return False
