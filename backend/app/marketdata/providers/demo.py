"""Synthetische Kurse für Betrieb ohne Anbieter. Deterministisch, immer als `demo` gekennzeichnet.

Der Kurs ist eine reine Funktion der Zeit (fraktales Rauschen, Amplitude ∝ √Periode wie bei einer
Brownschen Bewegung). Dadurch passen alle Zeiteinheiten zueinander und „live“ entsteht ohne Zustand.
Die Werte haben keinen Bezug zu realen Marktpreisen.
"""

import time
import zlib
from datetime import UTC, datetime, timedelta

import numpy as np

from app.marketdata.http import from_ts
from app.marketdata.types import (
    AssetClass,
    CandleSeries,
    Capability,
    Instrument,
    NewsItem,
    Provider,
    Quality,
    Quote,
    Timeframe,
)

_BASE = {
    "AAPL": 200,
    "MSFT": 420,
    "NVDA": 130,
    "GOOGL": 170,
    "AMZN": 190,
    "META": 550,
    "TSLA": 250,
    "JPM": 210,
    "JNJ": 155,
    "XOM": 112,
    "AVGO": 230, "AMD": 160, "ORCL": 170, "CRM": 290, "ADBE": 480, "PLTR": 60, "NFLX": 700, "DIS": 105,
    "V": 290, "MA": 500, "BRK.B": 460, "GS": 520, "LLY": 850, "UNH": 540, "PFE": 28, "COST": 900,
    "WMT": 85, "KO": 65, "PG": 168, "MCD": 295, "NKE": 78, "CAT": 370, "BA": 165, "CVX": 155,
    "NVS": 110, "UBS": 31, "ALC": 88, "LOGI": 86, "ONON": 48, "SAP": 240, "DB": 17, "BNTX": 112, "VT": 118,
    "SAP.DE": 220,
    "SIE.DE": 185,
    "ALV.DE": 290,
    "VWCE.DE": 130,
    "EUNL.DE": 100,
    "SXR8.DE": 570,
    "SPY": 580,
    "QQQ": 490,
    "GLD": 240,
    "BTC-EUR": 60000,
    "ETH-EUR": 2600,
    "SOL-EUR": 150,
    "XRP-EUR": 0.9,
    "BNB-EUR": 560,
    "ADA-EUR": 0.5,
    "DOGE-EUR": 0.14,
    "EUR-USD": 1.08,
    "EUR-CHF": 0.95,
    "EUR-GBP": 0.85,
    "EUR-JPY": 163,
    "GBP-USD": 1.28,
    "USD-JPY": 151,
    "USD-CHF": 0.88,
}  # fmt: skip
_DAILY_VOL = {AssetClass.STOCK: 0.017, AssetClass.ETF: 0.009, AssetClass.CRYPTO: 0.032, AssetClass.FOREX: 0.0045}
_OCTAVES = [60.0 * 2**k for k in range(21)]
_SUB = 12


def _hash(seed: int, octave: int, k: np.ndarray) -> np.ndarray:
    """Reproduzierbare Pseudozufallswerte in [-1, 1) aus ganzzahligen Stützstellen."""
    x = (k.astype(np.int64) * 374761393 + seed * 668265263 + octave * 2147483647).astype(np.uint64)
    x ^= x >> np.uint64(33)
    x *= np.uint64(0xFF51AFD7ED558CCD)
    x ^= x >> np.uint64(33)
    x *= np.uint64(0xC4CEB9FE1A85EC53)
    x ^= x >> np.uint64(33)
    return (x >> np.uint64(11)).astype(np.float64) / 2**52 - 1.0


def _market_seed(cls: AssetClass) -> int:
    return zlib.crc32(cls.value.encode()) & 0xFFFF


def _path(inst: Instrument, t: np.ndarray) -> np.ndarray:
    seed = zlib.crc32(inst.symbol.encode()) & 0xFFFFFF
    vol = _DAILY_VOL[inst.asset_class]
    total = np.zeros_like(t, dtype=np.float64)
    for i, period in enumerate(_OCTAVES):
        pos = t / period
        k = np.floor(pos)
        f = pos - k
        w = f * f * (3 - 2 * f)
        # Ein gemeinsamer Marktfaktor je Anlageklasse sorgt für plausible Korrelationen.
        for s, share in ((seed, 0.8), (_market_seed(inst.asset_class), 0.6)):
            a, b = _hash(s, i, k), _hash(s, i, k + 1)
            total += share * (a + (b - a) * w) * vol * np.sqrt(period / 86400) * 0.62
    return _BASE.get(inst.symbol, 100) * np.exp(total)


def _hours(cls: AssetClass, exchange: str | None) -> tuple[int, int]:
    """Handelszeit in Minuten ab Mitternacht UTC."""
    if cls in (AssetClass.CRYPTO, AssetClass.FOREX):
        return 0, 1440
    return (420, 930) if exchange == "XETRA" else (810, 1200)


def _in_session(cls: AssetClass, exchange: str | None, t: np.ndarray) -> np.ndarray:
    if cls is AssetClass.CRYPTO:
        return np.ones_like(t, dtype=bool)
    weekday = (np.floor(t / 86400).astype(int) + 3) % 7  # 1970-01-01 war ein Donnerstag
    open_day = weekday < 5
    minute = (t % 86400) / 60
    start, end = _hours(cls, exchange)
    return open_day & (minute >= start) & (minute < end)


class DemoProvider(Provider):
    name = "demo"
    label = "Demo (synthetisch)"

    def supports(self, inst: Instrument, cap: Capability) -> bool:
        return cap in (Capability.QUOTE, Capability.CANDLES)

    @property
    def has_market_news(self) -> bool:
        return True

    def quote_at(self, inst: Instrument, now: float | None = None) -> Quote:
        now = now or time.time()
        grid = now - np.arange(0, 5 * 1440) * 60.0
        mask = _in_session(inst.asset_class, inst.exchange, grid)
        last = float(grid[mask][0]) if mask.any() else now
        day_start = np.floor(last / 86400) * 86400
        session = grid[mask & (grid >= day_start)]
        if inst.asset_class is AssetClass.CRYPTO:
            prev_t, basis = last - 86400, "24h"
            session = np.arange(last - 86400, last, 300.0)
        else:
            earlier = grid[mask & (grid < day_start)]
            prev_t, basis = float(earlier[0]) if len(earlier) else last - 86400, "prev_close"
        price, prev = _path(inst, np.array([last, prev_t]))
        path = _path(inst, session) if len(session) else np.array([price])
        return Quote(
            symbol=inst.symbol,
            price=float(price),
            currency=inst.currency,
            change=float(price - prev),
            change_pct=float((price / prev - 1) * 100),
            change_basis=basis,
            open=float(path[-1]),
            high=float(max(path.max(), price)),
            low=float(min(path.min(), price)),
            volume=None if inst.asset_class is AssetClass.FOREX else float(len(session) * 9000),
            volume_unit=None if inst.asset_class is AssetClass.FOREX else "Demo",
            as_of=from_ts(last),
            source=self.label,
            quality=Quality.DEMO,
        )

    async def quotes(self, instruments: list[Instrument]) -> dict[str, Quote]:
        return {i.symbol: self.quote_at(i) for i in instruments}

    async def candles(self, inst: Instrument, timeframe: Timeframe, limit: int) -> CandleSeries:
        step, now = timeframe.seconds, time.time()
        # Wochenkerzen beginnen montags; der Epochentag 0 ist ein Donnerstag.
        offset = 4 * 86400 if timeframe is Timeframe.W1 else 0
        last = int((now - offset) // step) * step + offset
        factor = (
            1
            if inst.asset_class is AssetClass.CRYPTO or timeframe is Timeframe.W1
            else (1.5 if not timeframe.intraday else 6)
        )
        starts = last - np.arange(int(limit * factor) + 8, -1, -1, dtype=np.float64) * step
        probe = starts if timeframe.intraday else starts + 50400  # Handelstag statt Mitternacht prüfen
        if timeframe is not Timeframe.W1:
            starts = starts[_in_session(inst.asset_class, inst.exchange, probe + (step / 2 if step == 14400 else 0))]
        starts = starts[-limit:]
        begin, finish = starts, starts + step
        if not timeframe.intraday and inst.asset_class is not AssetClass.CRYPTO:
            # Tages- und Wochenkerzen decken exakt die Handelszeit ab, damit Schlusskurs = letzter Kurs.
            open_min, close_min = _hours(inst.asset_class, inst.exchange)
            days = 4 if timeframe is Timeframe.W1 else 0
            begin, finish = starts + open_min * 60, starts + days * 86400 + close_min * 60 - 60
        keep = begin < now
        starts, begin, finish = starts[keep], begin[keep], finish[keep]
        ends = np.minimum(finish, now)
        sub = begin[:, None] + (ends - begin)[:, None] * np.linspace(0, 1, _SUB + 1)[None, :]
        prices = _path(inst, sub.ravel()).reshape(sub.shape)
        o, c = prices[:, 0], prices[:, -1]
        seed = zlib.crc32(inst.symbol.encode()) & 0xFFFFFF
        noise = _hash(seed, 77, starts / 60)
        move = np.abs(c / o - 1) / (_DAILY_VOL[inst.asset_class] * np.sqrt(step / 86400))
        volume = np.round(1_000_000 * step / 86400 * np.exp(noise * 0.55) * (0.6 + move))
        fx = inst.asset_class is AssetClass.FOREX
        return CandleSeries(
            symbol=inst.symbol,
            timeframe=timeframe,
            currency=inst.currency,
            time=[int(t) for t in starts],
            open=o.tolist(),
            high=prices.max(axis=1).tolist(),
            low=prices.min(axis=1).tolist(),
            close=c.tolist(),
            volume=[0.0] * len(starts) if fx else volume.tolist(),
            has_volume=not fx,
            last_closed=bool(len(starts) == 0 or finish[-1] <= now),
            source=self.label,
            quality=Quality.DEMO,
            as_of=from_ts(float(ends[-1]) if len(ends) else now),
        )

    async def news(self, inst: Instrument | None, limit: int) -> list[NewsItem]:
        hour = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        texts = [
            "Beispielmeldung: Hier erscheinen Nachrichten, sobald eine News-Quelle verbunden ist",
            "Beispielmeldung: Notenbank-Mitteilungen kommen aus den RSS-Feeds von EZB und Fed",
            "Beispielmeldung: Pflichtmeldungen kommen kostenlos von der US-Börsenaufsicht SEC",
        ]
        return [
            NewsItem(
                title=t,
                url=None,
                source=self.label,
                published_at=hour - timedelta(hours=2 * i),
                is_demo=True,
                symbols=[inst.symbol] if inst else [],
            )
            for i, t in enumerate(texts[:limit])
        ]
