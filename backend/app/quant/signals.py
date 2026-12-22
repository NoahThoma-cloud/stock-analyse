"""Signalerkennung auf abgeschlossenen Kerzen.

Jeder Detektor liefert für jede Kerze −1 / 0 / +1 (bzw. Ereignis ohne Richtung) und verwendet nur
Daten, die an dieser Kerze bereits bekannt waren. Dadurch lässt sich dieselbe Regel auf die
Vergangenheit anwenden: Die Trefferstatistik zeigt ehrlich, wie oft sie zuletzt funktioniert hat.
"""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from pydantic import BaseModel

from app.marketdata.types import Quality, Timeframe
from app.quant import indicators as ta
from app.quant.levels import PIVOT_SPAN, pivots
from app.quant.technicals import Technicals, last
from app.quant.text import num
from app.quant.text import price as price_text

Array = np.ndarray
STOP_ATR = 2.0
TARGET_R = 2.0
HORIZON = 30
MIN_BARS = 60


@dataclass(frozen=True)
class Events:
    fired: Array
    direction: Array
    detail: Callable[[Technicals, int], str]


def _both(up: Array, down: Array) -> tuple[Array, Array]:
    return up | down, np.where(up, 1, np.where(down, -1, 0))


def _ema_cross(fast: int, slow: int) -> Callable[[Technicals], Events]:
    def run(t: Technicals) -> Events:
        a, b = t.ema[fast], t.ema[slow]
        fired, direction = _both(ta.crossed_above(a, b), ta.crossed_below(a, b))
        return Events(
            fired,
            direction,
            lambda x, i: (
                f"EMA {fast} ({price_text(x.ema[fast][i])}) kreuzt EMA {slow} ({price_text(x.ema[slow][i])}) "
                f"nach {'oben' if direction[i] > 0 else 'unten'}."
            ),
        )

    return run


def _trend_change(t: Technicals) -> Events:
    e = t.ema[200]
    above, below = t.c > e, t.c < e
    up, down = np.zeros(len(t), bool), np.zeros(len(t), bool)
    # Zwei Schlusskurse in Folge jenseits der EMA 200 filtern einzelne Ausreißer.
    up[2:] = above[2:] & above[1:-1] & below[:-2]
    down[2:] = below[2:] & below[1:-1] & above[:-2]
    fired, direction = _both(up, down)
    return Events(
        fired,
        direction,
        lambda x, i: (
            f"Zweiter Schlusskurs in Folge {'über' if direction[i] > 0 else 'unter'} der EMA 200 ({price_text(x.ema[200][i])})."
        ),
    )


def _momentum(t: Technicals) -> Events:
    line, sig, _ = t.macd
    fired, direction = _both(ta.crossed_above(line, sig), ta.crossed_below(line, sig))
    return Events(
        fired,
        direction,
        lambda x, i: (
            f"MACD kreuzt die Signallinie nach {'oben' if direction[i] > 0 else 'unten'}, RSI bei {x.rsi[i]:.0f}."
        ),
    )


def _rsi_extreme(t: Technicals) -> Events:
    n = len(t)
    low, high = ta.crossed_below(t.rsi, np.full(n, 30.0)), ta.crossed_above(t.rsi, np.full(n, 70.0))
    return Events(
        low | high,
        np.zeros(n, int),
        lambda x, i: (
            f"RSI (14) erreicht {x.rsi[i]:.0f} und ist damit {'überverkauft' if low[i] else 'überkauft'}. "
            "Das ist ein Zustand, noch kein Einstieg: Extreme können in starken Trends lange anhalten."
        ),
    )


def _reversal(t: Technicals) -> Events:
    n = len(t)
    fired, direction = _both(ta.crossed_above(t.rsi, np.full(n, 30.0)), ta.crossed_below(t.rsi, np.full(n, 70.0)))
    return Events(
        fired,
        direction,
        lambda x, i: (
            f"RSI verlässt den {'überverkauften' if direction[i] > 0 else 'überkauften'} Bereich (jetzt {x.rsi[i]:.0f})."
        ),
    )


def _breakout(t: Technicals) -> Events:
    n = len(t)
    hi, lo = np.full(n, np.nan), np.full(n, np.nan)
    hi[1:], lo[1:] = ta.rolling_max(t.h, 20)[:-1], ta.rolling_min(t.l, 20)[:-1]
    with np.errstate(invalid="ignore"):
        up, down = t.c > hi, t.c < lo
    first_up, first_down = up.copy(), down.copy()
    first_up[1:] &= ~up[:-1]
    first_down[1:] &= ~down[:-1]
    fired, direction = _both(first_up, first_down)

    def detail(x: Technicals, i: int) -> str:
        edge = "20-Kerzen-Hoch" if direction[i] > 0 else "20-Kerzen-Tief"
        vol = f" bei {num(x.rel_volume[i], 1)}-fachem Durchschnittsvolumen" if np.isfinite(x.rel_volume[i]) else ""
        return f"Schlusskurs {'über' if direction[i] > 0 else 'unter'} dem {edge} von {price_text(hi[i] if direction[i] > 0 else lo[i])}{vol}."

    return Events(fired, direction, detail)


def _volume_spike(t: Technicals) -> Events:
    with np.errstate(invalid="ignore"):
        fired = t.rel_volume >= 2.5
    return Events(
        fired,
        np.where(fired, np.sign(t.c - t.o), 0).astype(int),
        lambda x, i: (
            f"Volumen beim {num(x.rel_volume[i], 1)}-Fachen des 20-Kerzen-Schnitts, Kerze schließt "
            f"{'höher' if x.c[i] >= x.o[i] else 'tiefer'}."
        ),
    )


def _level_break(t: Technicals) -> Events:
    """Bruch einer mindestens zweimal bestätigten Zone; Pivots zählen erst nach ihrer Bestätigung."""
    n = len(t)
    up, down, broken = np.zeros(n, bool), np.zeros(n, bool), np.full(n, np.nan)
    hi, lo = pivots(t.h, t.l)
    for i in range(1, n):
        width = t.atr[i]
        if not np.isfinite(width):
            continue
        for idx, values, mask, sign in ((hi, t.h, up, 1), (lo, t.l, down, -1)):
            known = values[idx[(idx <= i - PIVOT_SPAN) & (idx >= i - 150)]]
            if len(known) < 2:
                continue
            near = np.abs(known[:, None] - known[None, :]) <= 0.4 * width
            for level in known[near.sum(axis=1) >= 2]:
                if sign * (t.c[i - 1] - level) <= 0 < sign * (t.c[i] - level):
                    mask[i], broken[i] = True, level
                    break
    fired, direction = _both(up, down & ~up)
    return Events(
        fired,
        direction,
        lambda x, i: (
            f"{'Widerstand' if direction[i] > 0 else 'Unterstützung'} bei {price_text(broken[i])} (mehrfach bestätigt) "
            f"per Schlusskurs durchbrochen."
        ),
    )


def _volatility(t: Technicals) -> Events:
    n = len(t)
    base = ta.sma(np.where(np.isnan(t.atr), 0, t.atr), 50)
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = np.where((np.arange(n) >= 65) & (base > 0), t.atr / base, np.nan)
    fired = ta.crossed_above(ratio, np.full(n, 1.5)) | ta.crossed_below(ratio, np.full(n, 0.65))
    return Events(
        fired,
        np.zeros(n, int),
        lambda x, i: (
            f"ATR liegt beim {num(ratio[i], 2)}-Fachen des 50-Kerzen-Schnitts: Schwankungen "
            f"{'nehmen deutlich zu, Stops brauchen mehr Abstand' if ratio[i] > 1 else 'sind ungewöhnlich gering, oft vor einer größeren Bewegung'}."
        ),
    )


DETECTORS: dict[str, tuple[str, Callable[[Technicals], Events]]] = {
    "trend_change": ("Trendwechsel", _trend_change),
    "ema_cross": ("EMA-Crossover 20/50", _ema_cross(20, 50)),
    "golden_cross": ("EMA-Crossover 50/200", _ema_cross(50, 200)),
    "momentum": ("Momentum (MACD)", _momentum),
    "rsi_extreme": ("RSI-Extremwert", _rsi_extreme),
    "reversal": ("Umkehr aus Extrembereich", _reversal),
    "breakout": ("Ausbruch", _breakout),
    "level_break": ("Unterstützung/Widerstand gebrochen", _level_break),
    "volume_spike": ("Volumenanstieg", _volume_spike),
    "volatility": ("Volatilitätswechsel", _volatility),
}


class TrackRecord(BaseModel):
    """Ergebnis derselben Regel in der geladenen Historie (Stop 2 ATR, Ziel 2 R, max. 30 Kerzen, ohne Kosten)."""

    trades: int
    wins: int
    hit_rate: float | None
    average_r: float | None


class QualityPart(BaseModel):
    label: str
    points: float
    maximum: float
    note: str


class SignalResult(BaseModel):
    symbol: str
    timeframe: Timeframe
    kind: str
    label: str
    direction: str
    """long | short | neutral"""
    bar_time: int
    price: float
    currency: str
    reason: str
    risk_level: str | None
    risk_note: str
    entry_low: float | None
    entry_high: float | None
    stop_loss: float | None
    take_profit: float | None
    risk_reward: float | None
    quality: int
    quality_parts: list[QualityPart]
    track_record: TrackRecord | None
    source: str
    data_quality: Quality


def track_record(t: Technicals, events: Events) -> TrackRecord:
    """Spielt frühere Signale durch. Berührt eine Kerze Stop und Ziel, zählt der Stop."""
    results = []
    for i in np.flatnonzero(events.fired[:-1]):
        d, width = int(events.direction[i]), t.atr[i]
        if d == 0 or not np.isfinite(width) or width <= 0:
            continue
        entry, risk = t.c[i], STOP_ATR * width
        stop, target = entry - d * risk, entry + d * TARGET_R * risk
        window = slice(i + 1, i + 1 + HORIZON)
        lows, highs = t.l[window], t.h[window]
        hit_stop = lows <= stop if d > 0 else highs >= stop
        hit_target = highs >= target if d > 0 else lows <= target
        s = int(hit_stop.argmax()) if hit_stop.any() else HORIZON + 1
        g = int(hit_target.argmax()) if hit_target.any() else HORIZON + 1
        if s == g == HORIZON + 1:
            if len(lows) < HORIZON:
                continue  # Noch offen – kein Ergebnis.
            results.append(float(d * (t.c[window][-1] - entry) / risk))
        else:
            results.append(-1.0 if s <= g else TARGET_R)
    if not results:
        return TrackRecord(trades=0, wins=0, hit_rate=None, average_r=None)
    wins = sum(r > 0 for r in results)
    return TrackRecord(trades=len(results), wins=wins, hit_rate=wins / len(results), average_r=float(np.mean(results)))


def _quality(
    t: Technicals, d: int, higher: dict[str, float], record: TrackRecord | None, room_r: float | None
) -> tuple[int, list[QualityPart]]:
    parts: list[QualityPart] = []

    def add(label: str, share: float, maximum: float, note: str) -> None:
        parts.append(
            QualityPart(label=label, points=round(float(np.clip(share, 0, 1)) * maximum, 1), maximum=maximum, note=note)
        )

    if d and higher:
        agree = float(np.mean(list(higher.values()))) * d
        add("Übergeordneter Trend", (agree + 100) / 200, 30, ", ".join(f"{k}: {v:+.0f}" for k, v in higher.items()))
    rel = last(t.rel_volume)
    if rel is not None:
        add("Volumen", (rel - 0.5) / 1.5, 20, f"{num(rel, 1)}× Durchschnitt")
    hist, rsi = last(t.macd[2]), last(t.rsi)
    if d and hist is not None and rsi is not None:
        room = (75 - rsi) / 35 if d > 0 else (rsi - 25) / 35
        add(
            "Momentum",
            0.5 * (hist * d > 0) + 0.5 * float(np.clip(room, 0, 1)),
            20,
            f"RSI {rsi:.0f}; MACD-Histogramm {'positiv' if hist > 0 else 'negativ'}",
        )
    if d and room_r is not None:
        add("Platz bis zur nächsten Zone", room_r / 3, 15, f"{num(room_r, 1)} R")
    if record and record.average_r is not None:
        # Kleine Stichproben werden Richtung „neutral“ gezogen.
        weight = record.trades / (record.trades + 10)
        add(
            "Bisherige Trefferstatistik",
            0.5 + weight * record.average_r / 1.5,
            15,
            f"{record.trades} Fälle, Ø {num(record.average_r, 2, sign=True)} R",
        )
    total = sum(p.maximum for p in parts)
    return (round(100 * sum(p.points for p in parts) / total) if total else 0), parts


def _build(t: Technicals, kind: str, label: str, events: Events, higher: dict[str, float]) -> SignalResult:
    i, s = len(t) - 1, t.series
    d, price, width = int(events.direction[i]), float(t.c[i]), last(t.atr)
    entry_low = entry_high = stop = target = rr = room_r = None
    record = None
    if d:
        record = track_record(t, events)
    if d == 0:
        risk_note = "Hinweis ohne Richtung: kein Einstieg, Stop oder Ziel ableitbar."
        level = None
    elif width is None:
        risk_note = (
            "Für dieses Instrument liegen nur Referenzkurse ohne Hoch/Tief vor. Ein ATR-Stop ist nicht berechenbar."
        )
        level = None
    else:
        risk = STOP_ATR * width
        stop = price - d * risk
        entry_low, entry_high = sorted((price - d * 0.25 * width, price + d * 0.1 * width))
        wanted = "resistance" if d > 0 else "support"
        distances = sorted(d * (x.price - price) / risk for x in t.levels if x.kind == wanted)
        room_r = distances[0] if distances else None
        far = [x for x in distances if x >= 1.5]
        multiple = float(np.clip(far[0], 1.5, 3.0)) if far else TARGET_R
        target = price + d * multiple * risk
        rr = round(multiple, 2)
        pct = risk / price * 100
        level = "niedrig" if pct < 3 else "mittel" if pct < 8 else "hoch"
        risk_note = f"Stop {num(pct, 1)} % entfernt (2 ATR)."
        if stop <= 0 or target <= 0:
            stop = target = rr = entry_low = entry_high = None
            risk_note = "Schwankung zu groß für einen sinnvollen Stop."
        elif room_r is not None and room_r < 1.5:
            zone = "Widerstand" if d > 0 else "Unterstützung"
            risk_note += f" Nächste Zone ({zone}) liegt schon bei {num(room_r, 1)} R, das Ziel dahinter ist unsicher."
        if d < 0:
            risk_note += " Bärisches Signal: im Spot-Konto als Ausstiegs- oder Warnhinweis zu lesen."
    quality, parts = _quality(t, d, higher, record, room_r)
    return SignalResult(
        symbol=s.symbol,
        timeframe=s.timeframe,
        kind=kind,
        label=label,
        direction={1: "long", -1: "short", 0: "neutral"}[d],
        bar_time=int(t.t[i]),
        price=price,
        currency=s.currency,
        reason=events.detail(t, i),
        risk_level=level,
        risk_note=risk_note,
        entry_low=entry_low,
        entry_high=entry_high,
        stop_loss=stop,
        take_profit=target,
        risk_reward=rr,
        quality=quality,
        quality_parts=parts,
        track_record=record,
        source=s.source,
        data_quality=s.quality,
    )


def detect(t: Technicals, higher_trends: dict[str, float] | None = None) -> list[SignalResult]:
    """Signale der letzten abgeschlossenen Kerze. `t` muss aus `series.closed()` stammen."""
    if not t.series.last_closed:
        raise ValueError("Signale werden nur auf abgeschlossenen Kerzen berechnet.")
    if len(t) < MIN_BARS:
        return []
    out = []
    for kind, (label, fn) in DETECTORS.items():
        events = fn(t)
        if events.fired[-1]:
            out.append(_build(t, kind, label, events, higher_trends or {}))
    return sorted(out, key=lambda s: -s.quality)
