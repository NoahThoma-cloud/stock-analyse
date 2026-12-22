from datetime import UTC, datetime

import numpy as np
import pytest

from app.marketdata.types import CandleSeries, Quality, Timeframe
from app.quant.signals import DETECTORS, Events, detect, track_record
from app.quant.technicals import Technicals


def series(c, h=None, lo=None, o=None, v=None, **kw):
    c = np.asarray(c, float)
    o = np.concatenate([[c[0]], c[:-1]]) if o is None else o
    h = np.maximum(o, c) + 0.2 if h is None else h
    lo = np.minimum(o, c) - 0.2 if lo is None else lo
    v = np.full(len(c), 1000.0) if v is None else v
    base = dict(
        symbol="T",
        timeframe=Timeframe.H1,
        currency="EUR",
        time=[i * 3600 for i in range(len(c))],
        open=list(o),
        high=list(h),
        low=list(lo),
        close=list(c),
        volume=list(v),
        source="test",
        quality=Quality.REALTIME,
        as_of=datetime.now(UTC),
    )
    return CandleSeries(**{**base, **kw})


def noisy(n=300, seed=1, turbulent=False):
    rng = np.random.default_rng(seed)
    sigma = np.full(n, 0.01)
    if turbulent:
        sigma[n // 2 : n // 2 + 40] = 0.04
    return 100 * np.exp(np.cumsum(rng.normal(0, sigma)))


def test_breakout_has_consistent_plan():
    c = np.concatenate([100 + np.sin(np.arange(100) / 3), [104]])
    v = np.full(101, 1000.0)
    v[-1] = 3000
    found = {s.kind: s for s in detect(Technicals(series(c, v=v)))}
    s = found["breakout"]
    assert s.direction == "long" and s.stop_loss < s.entry_low < s.price < s.entry_high < s.take_profit
    assert s.risk_reward == pytest.approx((s.take_profit - s.price) / (s.price - s.stop_loss), abs=0.01)
    assert 0 <= s.quality <= 100 and "volume_spike" in found
    assert found["breakout"].price == 104


def test_running_candle_is_rejected_and_cut():
    s = series(noisy(), last_closed=False)
    with pytest.raises(ValueError):
        detect(Technicals(s))
    assert len(s.closed().time) == 299 and s.closed().last_closed


@pytest.mark.parametrize("kind", list(DETECTORS))
def test_detectors_do_not_look_ahead(kind):
    """Ein Ereignis an Kerze i darf sich nicht ändern, wenn spätere Kerzen dazukommen."""
    _, fn = DETECTORS[kind]
    v = np.random.default_rng(3).lognormal(7, 0.6, 400)
    for seed in (1, 2, 3):
        c = noisy(400, seed)
        full = fn(Technicals(series(c, v=v)))
        for cut in range(260, 400, 7):
            part = fn(Technicals(series(c[:cut], v=v[:cut])))
            assert part.fired[-1] == full.fired[cut - 1]
            assert part.direction[-1] == full.direction[cut - 1]


def test_every_detector_fires_somewhere():
    seen = set()
    for seed in range(12):
        v = np.random.default_rng(seed).lognormal(7, 0.8, 600)
        t = Technicals(series(noisy(600, seed, turbulent=True), v=v))
        seen |= {k for k, (_, fn) in DETECTORS.items() if fn(t).fired.any()}
    assert seen == set(DETECTORS)


def test_neutral_signals_have_no_trade_plan():
    for seed in range(40):
        for s in detect(Technicals(series(noisy(300, seed)))):
            if s.direction == "neutral":
                assert s.stop_loss is s.take_profit is s.entry_low is s.track_record is None


def test_track_record_counts_stop_first():
    c = np.full(80, 100.0)
    h, lo = c + 1, c - 1
    h[61], lo[61] = 200, 1  # berührt Stop und Ziel in derselben Kerze
    t = Technicals(series(c, h=h, lo=lo, o=c))
    fired = np.zeros(80, bool)
    fired[60] = True
    record = track_record(t, Events(fired, fired.astype(int), lambda *_: ""))
    assert record.trades == 1 and record.average_r == -1


def test_reference_rates_without_ohlc_give_no_stop():
    c = np.concatenate([np.full(100, 1.10), [1.05]]) + np.sin(np.arange(101)) * 1e-4
    out = detect(Technicals(series(c, h=c, lo=c, o=c, has_ohlc=False, has_volume=False)))
    assert out and all(s.stop_loss is None for s in out)
