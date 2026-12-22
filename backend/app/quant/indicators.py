"""Technische Indikatoren auf NumPy-Basis.

Konventionen wie TA-Lib: EMA startet mit dem SMA der ersten `n` Werte, RSI und ATR nutzen Wilders
Glättung, Bollinger die Populations-Standardabweichung. Nicht definierte Anfangswerte sind NaN.
"""

import numpy as np

Array = np.ndarray


def _nan(n: int) -> Array:
    return np.full(n, np.nan)


def sma(x: Array, n: int) -> Array:
    out = _nan(len(x))
    if len(x) >= n:
        out[n - 1 :] = np.lib.stride_tricks.sliding_window_view(x, n).mean(axis=1)
    return out


def _smooth(x: Array, n: int, alpha: float) -> Array:
    """Exponentielle Glättung mit SMA-Startwert; führende NaN werden übersprungen."""
    out = _nan(len(x))
    valid = np.flatnonzero(~np.isnan(x))
    if len(valid) < n:
        return out
    start = valid[0]
    value = float(x[start : start + n].mean())
    out[start + n - 1] = value
    for i in range(start + n, len(x)):
        value += alpha * (x[i] - value)
        out[i] = value
    return out


def ema(x: Array, n: int) -> Array:
    return _smooth(x, n, 2 / (n + 1))


def rsi(close: Array, n: int = 14) -> Array:
    if len(close) <= n:
        return _nan(len(close))
    delta = np.diff(close, prepend=np.nan)
    gain = np.where(np.isnan(delta), np.nan, np.maximum(delta, 0))
    loss = np.where(np.isnan(delta), np.nan, np.maximum(-delta, 0))
    avg_gain, avg_loss = _smooth(gain, n, 1 / n), _smooth(loss, n, 1 / n)
    total = avg_gain + avg_loss
    with np.errstate(invalid="ignore", divide="ignore"):
        # Ohne jede Kursbewegung ist der RSI nicht definiert; 50 = neutral.
        return np.where(np.isnan(total), np.nan, np.where(total == 0, 50.0, 100 * avg_gain / total))


def macd(close: Array, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[Array, Array, Array]:
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return line, sig, line - sig


def bollinger(close: Array, n: int = 20, k: float = 2.0) -> tuple[Array, Array, Array]:
    mid, std = sma(close, n), _nan(len(close))
    if len(close) >= n:
        std[n - 1 :] = np.lib.stride_tricks.sliding_window_view(close, n).std(axis=1)
    return mid + k * std, mid, mid - k * std


def true_range(high: Array, low: Array, close: Array) -> Array:
    tr = high - low
    if len(close) > 1:
        prev = close[:-1]
        tr = tr.copy()
        tr[1:] = np.maximum(tr[1:], np.maximum(np.abs(high[1:] - prev), np.abs(low[1:] - prev)))
        tr[0] = np.nan
    return tr


def atr(high: Array, low: Array, close: Array, n: int = 14) -> Array:
    return _smooth(true_range(high, low, close), n, 1 / n)


def session_vwap(time: Array, high: Array, low: Array, close: Array, volume: Array) -> Array:
    """VWAP ab Tagesbeginn (UTC) – die übliche Definition für Intraday-Charts."""
    out = _nan(len(close))
    typical = (high + low + close) / 3
    day = time // 86400
    for start in np.flatnonzero(np.diff(day, prepend=day[0] - 1 if len(day) else 0)):
        seg = slice(
            start, start + int(np.argmax(day[start:] != day[start])) if (day[start:] != day[start]).any() else None
        )
        cum = np.cumsum(volume[seg])
        with np.errstate(invalid="ignore", divide="ignore"):
            out[seg] = np.where(cum > 0, np.cumsum(typical[seg] * volume[seg]) / cum, np.nan)
    return out


def rolling_vwap(high: Array, low: Array, close: Array, volume: Array, n: int = 20) -> Array:
    """Gleitender VWAP für Tages- und Wochenkerzen, auf denen ein Sitzungs-VWAP keinen Sinn ergibt."""
    typical = (high + low + close) / 3
    vol = sma(volume, n)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(vol > 0, sma(typical * volume, n) / vol, np.nan)


def rolling_max(x: Array, n: int) -> Array:
    out = _nan(len(x))
    if len(x) >= n:
        out[n - 1 :] = np.lib.stride_tricks.sliding_window_view(x, n).max(axis=1)
    return out


def rolling_min(x: Array, n: int) -> Array:
    return -rolling_max(-x, n)


def crossed_above(a: Array, b: Array) -> Array:
    """True an der Kerze, an der `a` von ≤ `b` auf > `b` wechselt."""
    out = np.zeros(len(a), dtype=bool)
    with np.errstate(invalid="ignore"):
        out[1:] = (a[:-1] <= b[:-1]) & (a[1:] > b[1:])
    return out


def crossed_below(a: Array, b: Array) -> Array:
    return crossed_above(-a, -b)
