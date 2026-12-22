"""Struktur im Chart: Pivots, Unterstützung/Widerstand, Trendlinien, Fibonacci."""

from dataclasses import dataclass

import numpy as np

Array = np.ndarray
PIVOT_SPAN = 4


@dataclass(frozen=True)
class Level:
    price: float
    kind: str
    """support | resistance – relativ zum aktuellen Kurs."""
    touches: int
    last_touch: int
    strength: int
    """1–5, aus Anzahl und Aktualität der Berührungen."""


@dataclass(frozen=True)
class TrendLine:
    kind: str
    t1: int
    p1: float
    t2: int
    p2: float
    """Zweiter Punkt = Verlängerung bis zur letzten Kerze."""
    touches: int


@dataclass(frozen=True)
class Fibonacci:
    direction: str
    """up: Tief → Hoch (Retracements liegen darunter) · down: umgekehrt."""
    start_time: int
    start_price: float
    end_time: int
    end_price: float
    levels: list[tuple[float, float]]


def pivots(high: Array, low: Array, span: int = PIVOT_SPAN) -> tuple[Array, Array]:
    """Indizes der Pivot-Hochs und -Tiefs. Ein Pivot ist erst `span` Kerzen später bestätigt."""
    width = 2 * span + 1
    if len(high) < width:
        empty = np.array([], dtype=int)
        return empty, empty
    win_h = np.lib.stride_tricks.sliding_window_view(high, width)
    win_l = np.lib.stride_tricks.sliding_window_view(low, width)
    # argmax liefert das erste Extrem: Plateaus zählen dadurch genau einmal.
    return np.flatnonzero(win_h.argmax(axis=1) == span) + span, np.flatnonzero(win_l.argmin(axis=1) == span) + span


def support_resistance(
    time: Array, high: Array, low: Array, close: Array, atr_value: float, max_each: int = 4, span: int = PIVOT_SPAN
) -> list[Level]:
    """Fasst Pivots, die näher als 0,6 ATR beieinander liegen, zu Zonen zusammen."""
    if len(close) == 0 or not np.isfinite(atr_value) or atr_value <= 0:
        return []
    hi, lo = pivots(high, low, span)
    points = sorted([(float(high[i]), int(i)) for i in hi] + [(float(low[i]), int(i)) for i in lo])
    clusters: list[list[tuple[float, int]]] = []
    for point in points:
        if clusters and point[0] - np.mean([p for p, _ in clusters[-1]]) <= 0.6 * atr_value:
            clusters[-1].append(point)
        else:
            clusters.append([point])
    n, price = len(close), float(close[-1])
    levels = []
    for cluster in clusters:
        if len(cluster) < 2:
            continue
        center = float(np.mean([p for p, _ in cluster]))
        last = max(i for _, i in cluster)
        recency = sum(0.5 + 0.5 * i / n for _, i in cluster)
        levels.append(
            Level(
                price=center,
                kind="support" if center < price else "resistance",
                touches=len(cluster),
                last_touch=int(time[last]),
                strength=int(np.clip(round(recency), 1, 5)),
            )
        )
    below = sorted((x for x in levels if x.kind == "support"), key=lambda x: -x.price)[:max_each]
    above = sorted((x for x in levels if x.kind == "resistance"), key=lambda x: x.price)[:max_each]
    return below + above


def _best_line(idx: Array, values: Array, close: Array, atr_value: float, sign: int) -> tuple[int, int, int] | None:
    """Sucht das Pivot-Paar mit den meisten Berührungen, dessen Linie kein Schlusskurs verletzt."""
    best: tuple[int, int, int] | None = None
    idx = idx[-14:]
    last = len(close) - 1
    for a in range(len(idx)):
        for b in range(a + 1, len(idx)):
            i, j = int(idx[a]), int(idx[b])
            if j - i < 8:
                continue
            slope = (values[j] - values[i]) / (j - i)
            if slope * sign <= 0:
                continue
            line = values[i] + slope * (np.arange(i, last + 1) - i)
            if (sign * (close[i:] - line) < -0.25 * atr_value).any():
                continue
            touches = int((np.abs(values[idx[a:]] - line[idx[a:] - i]) <= 0.35 * atr_value).sum())
            if best is None or (touches, j) > (best[2], best[1]):
                best = (i, j, touches)
    return best


def trend_lines(time: Array, high: Array, low: Array, close: Array, atr_value: float) -> list[TrendLine]:
    """Steigende Unterstützungs- und fallende Widerstandslinie, sofern der Kurs sie noch respektiert."""
    if len(close) < 30 or not np.isfinite(atr_value) or atr_value <= 0:
        return []
    hi, lo = pivots(high, low)
    out = []
    for kind, idx, values, sign in (("support", lo, low, 1), ("resistance", hi, high, -1)):
        found = _best_line(idx, values, close, atr_value, sign)
        if found is None:
            continue
        i, j, touches = found
        slope = (values[j] - values[i]) / (j - i)
        out.append(
            TrendLine(
                kind=kind,
                t1=int(time[i]),
                p1=float(values[i]),
                t2=int(time[-1]),
                p2=float(values[i] + slope * (len(close) - 1 - i)),
                touches=touches,
            )
        )
    return out


FIB_RATIOS = (0.0, 0.236, 0.382, 0.5, 0.618, 0.786, 1.0)


def fibonacci(time: Array, high: Array, low: Array, lookback: int = 120) -> Fibonacci | None:
    """Retracements des größten Schwungs im Betrachtungsfenster."""
    if len(high) < 20:
        return None
    offset = max(0, len(high) - lookback)
    h, lw = int(np.argmax(high[offset:])) + offset, int(np.argmin(low[offset:])) + offset
    top, bottom = float(high[h]), float(low[lw])
    if h == lw or top <= bottom:
        return None
    up = lw < h
    start, end = (bottom, top) if up else (top, bottom)
    return Fibonacci(
        direction="up" if up else "down",
        start_time=int(time[lw if up else h]),
        start_price=start,
        end_time=int(time[h if up else lw]),
        end_price=end,
        levels=[(r, end + (start - end) * r) for r in FIB_RATIOS],
    )
