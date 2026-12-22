"""Bündelt Indikatoren einer Kursreihe und bewertet den Trend je Zeiteinheit."""

from dataclasses import dataclass
from functools import cached_property
from typing import Any

import numpy as np

from app.marketdata.types import CandleSeries
from app.quant import indicators as ta
from app.quant.levels import Fibonacci, Level, TrendLine, fibonacci, support_resistance, trend_lines

Array = np.ndarray


def last(x: Array) -> float | None:
    return float(x[-1]) if len(x) and np.isfinite(x[-1]) else None


@dataclass
class Technicals:
    series: CandleSeries

    def __post_init__(self) -> None:
        s = self.series
        self.t = np.asarray(s.time, dtype=np.int64)
        self.o, self.h, self.l, self.c, self.v = (
            np.asarray(x, dtype=float) for x in (s.open, s.high, s.low, s.close, s.volume)
        )

    def __len__(self) -> int:
        return len(self.t)

    @cached_property
    def ema(self) -> dict[int, Array]:
        return {n: ta.ema(self.c, n) for n in (9, 20, 50, 200)}

    @cached_property
    def rsi(self) -> Array:
        return ta.rsi(self.c)

    @cached_property
    def macd(self) -> tuple[Array, Array, Array]:
        return ta.macd(self.c)

    @cached_property
    def bands(self) -> tuple[Array, Array, Array]:
        return ta.bollinger(self.c)

    @cached_property
    def atr(self) -> Array:
        """Ohne echte Hoch/Tief-Kurse nicht berechenbar – dann NaN statt eines Scheinwerts."""
        return ta.atr(self.h, self.l, self.c) if self.series.has_ohlc else np.full(len(self), np.nan)

    @cached_property
    def vwap(self) -> Array:
        if not self.series.has_volume or not self.series.has_ohlc:
            return np.full(len(self), np.nan)
        if self.series.timeframe.intraday:
            return ta.session_vwap(self.t, self.h, self.l, self.c, self.v)
        return ta.rolling_vwap(self.h, self.l, self.c, self.v)

    @cached_property
    def rel_volume(self) -> Array:
        """Volumen relativ zum Schnitt der 20 vorangegangenen Kerzen."""
        out = np.full(len(self), np.nan)
        if self.series.has_volume and len(self) > 20:
            base = ta.sma(self.v, 20)[:-1]
            with np.errstate(invalid="ignore", divide="ignore"):
                out[1:] = np.where(base > 0, self.v[1:] / base, np.nan)
        return out

    @cached_property
    def noise(self) -> float | None:
        """Schwankungsmaß für Zonenbreiten: ATR, ersatzweise mittlere absolute Tagesänderung."""
        value = last(self.atr)
        if value is None and len(self) > 15:
            value = float(np.abs(np.diff(self.c[-15:])).mean())
        return value or None

    @cached_property
    def levels(self) -> list[Level]:
        return support_resistance(self.t, self.h, self.l, self.c, self.noise) if self.noise else []

    @cached_property
    def trend_lines(self) -> list[TrendLine]:
        return trend_lines(self.t, self.h, self.l, self.c, self.noise) if self.noise else []

    @cached_property
    def fib(self) -> Fibonacci | None:
        return fibonacci(self.t, self.h, self.l)

    @cached_property
    def trend(self) -> dict[str, Any]:
        """Punktwert −100…+100 aus sechs gleich gewichteten, einzeln ausgewiesenen Kriterien."""
        price = last(self.c)
        e20, e50, e200 = (last(self.ema[n]) for n in (20, 50, 200))
        hist, rsi = last(self.macd[2]), last(self.rsi)
        slope = None
        if len(self) > 60 and np.isfinite(self.ema[50][-10]):
            slope = float(self.ema[50][-1] - self.ema[50][-10])
        checks = [
            ("Kurs über EMA 20", price, e20),
            ("Kurs über EMA 50", price, e50),
            ("Kurs über EMA 200", price, e200),
            ("EMA 20 über EMA 50", e20, e50),
            ("EMA 50 steigt", slope, 0.0),
            ("MACD-Histogramm positiv", hist, 0.0),
        ]
        rated = [(label, a > b) for label, a, b in checks if a is not None and b is not None]
        score = round(100 * sum(1 if ok else -1 for _, ok in rated) / len(rated)) if rated else None
        label = "unbekannt"
        if score is not None:
            label = "aufwärts" if score >= 34 else "abwärts" if score <= -34 else "seitwärts"
        return {"score": score, "label": label, "checks": [{"label": x, "met": ok} for x, ok in rated], "rsi": rsi}

    def summary(self) -> dict[str, Any]:
        """Kompakter Stand der letzten Kerze – Grundlage für KI-Analyse und Übersichten."""
        up, mid, lo = self.bands
        line, sig, hist = self.macd
        return {
            "timeframe": self.series.timeframe.value,
            "bars": len(self),
            "close": last(self.c),
            "ema": {str(n): last(v) for n, v in self.ema.items()},
            "rsi14": last(self.rsi),
            "macd": {"line": last(line), "signal": last(sig), "histogram": last(hist)},
            "bollinger": {"upper": last(up), "middle": last(mid), "lower": last(lo)},
            "atr14": last(self.atr),
            "vwap": last(self.vwap),
            "relative_volume": last(self.rel_volume),
            "trend": self.trend,
            "levels": [
                {"price": x.price, "kind": x.kind, "touches": x.touches, "strength": x.strength} for x in self.levels
            ],
        }
