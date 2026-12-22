"""Abgleich mit TA-Lib als unabhängiger Referenz plus Handrechnungen für VWAP und Struktur."""

import numpy as np
import pytest
import talib

from app.quant import indicators as ta
from app.quant.levels import fibonacci, pivots, support_resistance, trend_lines


@pytest.fixture(scope="module")
def ohlc():
    rng = np.random.default_rng(7)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.015, 600)))
    o = np.concatenate([[100], c[:-1]])
    h = np.maximum(o, c) * (1 + rng.uniform(0, 0.01, 600))
    lo = np.minimum(o, c) * (1 - rng.uniform(0, 0.01, 600))
    return o, h, lo, c, rng.uniform(1e3, 1e5, 600)


def same(a, b, skip=0):
    np.testing.assert_allclose(a[skip:], b[skip:], rtol=1e-9, atol=1e-9, equal_nan=True)


@pytest.mark.parametrize("n", [9, 20, 50, 200])
def test_ema(ohlc, n):
    same(ta.ema(ohlc[3], n), talib.EMA(ohlc[3], n))


def test_rsi(ohlc):
    same(ta.rsi(ohlc[3]), talib.RSI(ohlc[3], 14))


def test_atr(ohlc):
    _, h, lo, c, _ = ohlc
    same(ta.atr(h, lo, c), talib.ATR(h, lo, c, 14))


def test_bollinger(ohlc):
    for mine, ref in zip(ta.bollinger(ohlc[3]), talib.BBANDS(ohlc[3], 20, 2, 2), strict=True):
        same(mine, ref)


def test_macd_converges(ohlc):
    # TA-Lib startet die schnelle EMA später; nach dem Einschwingen müssen beide übereinstimmen.
    for mine, ref in zip(ta.macd(ohlc[3]), talib.MACD(ohlc[3]), strict=True):
        np.testing.assert_allclose(mine[250:], ref[250:], atol=1e-7)


def test_short_series_is_nan_not_error():
    x = np.array([1.0, 2.0, 3.0])
    assert np.isnan(ta.ema(x, 20)).all() and np.isnan(ta.rsi(x)).all() and np.isnan(ta.atr(x, x, x)).all()


def test_rsi_flat_market_is_neutral():
    assert ta.rsi(np.full(40, 5.0))[-1] == 50


def test_session_vwap_resets_each_day():
    t = np.array([86400 * 10, 86400 * 10 + 3600, 86400 * 11, 86400 * 11 + 3600])
    p = np.array([10.0, 20.0, 40.0, 50.0])
    v = np.array([1.0, 3.0, 2.0, 2.0])
    np.testing.assert_allclose(ta.session_vwap(t, p, p, p, v), [10, 17.5, 40, 45])


def test_vwap_without_volume_is_nan():
    t, p = np.array([0, 60]), np.array([1.0, 2.0])
    assert np.isnan(ta.session_vwap(t, p, p, p, np.zeros(2))).all()


def test_crossings():
    a, b = np.array([1, 2, 3, 2, 1.0]), np.full(5, 2.0)
    assert ta.crossed_above(a, b).tolist() == [False, False, True, False, False]
    assert ta.crossed_below(a, b).tolist() == [False, False, False, False, True]


def wave(n=160, slope=0.0):
    x = np.arange(n)
    c = 100 + 5 * np.sin(x * 2 * np.pi / 20) + slope * x
    return x * 3600, c + 0.2, c - 0.2, c


def test_support_resistance_finds_range_edges():
    t, h, lo, c = wave()
    levels = support_resistance(t, h, lo, c, atr_value=1.0)
    support = [x for x in levels if x.kind == "support"]
    resistance = [x for x in levels if x.kind == "resistance"]
    assert support[0].price == pytest.approx(94.8, abs=0.3) and support[0].touches >= 6
    assert resistance[0].price == pytest.approx(105.2, abs=0.3)


def test_pivots_are_not_confirmed_early():
    _, h, lo, _ = wave()
    hi, low = pivots(h, lo)
    assert max(hi.max(), low.max()) <= len(h) - 1 - 4


def test_trend_line_follows_rising_lows():
    t, h, lo, c = wave(slope=0.1)
    line = next(x for x in trend_lines(t, h, lo, c, 1.0) if x.kind == "support")
    assert (line.p2 - line.p1) / ((line.t2 - line.t1) / 3600) == pytest.approx(0.1, abs=0.02)
    assert line.touches >= 3


def test_fibonacci_upswing():
    x = np.concatenate([np.linspace(100, 80, 30), np.linspace(80, 180, 60)])
    fib = fibonacci(np.arange(90), x, x)
    assert fib.direction == "up" and fib.start_price == 80 and fib.end_price == 180
    assert dict(fib.levels)[0.618] == pytest.approx(180 - 61.8)
