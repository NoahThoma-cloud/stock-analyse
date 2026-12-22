import numpy as np
import pytest

from app.quant.risk import (
    Limits,
    OpenPosition,
    SizingInput,
    TradePlan,
    breakdown,
    check_trade,
    drawdown,
    effective_positions,
    portfolio_risk,
    rebalance,
    size_position,
)


def plan(**kw):
    return TradePlan(
        **{"symbol": "X", "asset_class": "stock", "quantity": 1, "entry": 100, "stop": 95, "cost_pct": 0, **kw}
    )


def check(p, **kw):
    args = {"equity": 5000, "cash": 5000, "positions": [], "limits": Limits(), "day_pnl_pct": 0.0, **kw}
    return check_trade(p, **args)


def codes(result, severity):
    return {c.code for c in result.checks if c.severity == severity}


def test_size_by_risk():
    r = size_position(
        SizingInput(
            equity=5000, cash=5000, entry=100, stop=90, target=130, risk_pct=1, cost_pct=0, max_position_pct=100
        )
    )
    assert r.quantity == 5 and r.loss_at_stop == 50 and r.limited_by == "risk"
    assert r.risk_reward == 3 and r.break_even_hit_rate == 0.25


def test_size_is_capped_by_position_limit_and_cash():
    tight = SizingInput(equity=5000, cash=5000, entry=100, stop=99, risk_pct=1, cost_pct=0, max_position_pct=20)
    assert size_position(tight).limited_by == "max_position" and size_position(tight).position_pct == 20
    poor = tight.model_copy(update={"cash": 300.0})
    assert size_position(poor).limited_by == "cash" and size_position(poor).position_value <= 300


def test_size_includes_costs_and_fx():
    base = SizingInput(
        equity=10000, cash=10000, entry=100, stop=95, risk_pct=1, cost_pct=0.15, fx=0.9, max_position_pct=100
    )
    r = size_position(base)
    assert r.loss_at_stop <= 100 and r.quantity == pytest.approx(100 / ((5 + 195 * 0.0015) * 0.9), abs=1e-3)


def test_whole_shares_round_down_never_up():
    r = size_position(SizingInput(equity=1000, cash=1000, entry=420, stop=400, risk_pct=1, step=1, max_position_pct=20))
    assert r.quantity == 0 and r.limited_by == "minimum"


@pytest.mark.parametrize("bad", [{"stop": 101}, {"stop": 95, "target": 99}, {"direction": "short", "stop": 95}])
def test_invalid_geometry_is_rejected(bad):
    with pytest.raises(ValueError):
        size_position(SizingInput(**{"equity": 1000, "cash": 1000, "entry": 100, "stop": 95, "risk_pct": 1, **bad}))


def test_missing_stop_blocks():
    r = check(plan(stop=None))
    assert not r.allowed and "stop_missing" in codes(r, "block")


def test_risk_thresholds():
    assert check(plan(quantity=7)).allowed  # 35 € = 0,70 %
    warn = check(plan(quantity=9))  # 0,90 %
    assert warn.allowed and "trade_risk" in codes(warn, "warn")
    assert "trade_risk" in codes(check(plan(quantity=11)), "block")  # 1,10 %


def test_absolute_cap_beats_personal_setting():
    loose = Limits(max_risk_per_trade_pct=50, risk_per_trade_pct=50, max_position_pct=100, max_open_risk_pct=100)
    assert "trade_risk" in codes(check(plan(quantity=21), limits=loose), "block")


def test_adding_to_position_counts_existing_value():
    held = OpenPosition(symbol="X", asset_class="stock", value=900, open_risk=20, has_stop=True)
    assert "position_size" in codes(check(plan(quantity=2), positions=[held]), "block")


def test_open_risk_counts_unprotected_positions_fully():
    held = OpenPosition(symbol="Y", asset_class="etf", value=400, open_risk=400, has_stop=False)
    r = check(plan(), positions=[held])
    assert "open_risk" in codes(r, "block") and "Y" in next(c.message for c in r.checks if c.code == "open_risk")


def test_crypto_cash_and_daily_loss():
    held = OpenPosition(symbol="BTC", asset_class="crypto", value=950, open_risk=10, has_stop=True)
    assert "crypto_share" in codes(check(plan(asset_class="crypto"), positions=[held]), "block")
    assert "cash" in codes(check(plan(), cash=50), "block")
    assert "daily_loss" in codes(check(plan(), day_pnl_pct=-3.2), "block")


def test_low_risk_reward_warns():
    assert "risk_reward" in codes(check(plan(target=103)), "warn")


def test_drawdown():
    d = drawdown(np.array([100, 120, 90, 110.0]))
    assert d.max_drawdown_pct == pytest.approx(25) and d.current_drawdown_pct == pytest.approx(100 / 12)
    assert (d.peak_index, d.trough_index) == (1, 2)


def test_portfolio_risk_known_distribution():
    rng = np.random.default_rng(0)
    n = 2000
    a, b = rng.normal(0, 0.01, n), rng.normal(0, 0.01, n)
    days = [i * 86400 for i in range(n + 1)]
    mk = lambda r: dict(zip(days, 100 * np.concatenate([[1], np.cumprod(1 + r)]), strict=True))  # noqa: E731
    r = portfolio_risk({"A": mk(a), "B": mk(b)}, {"A": 0.5, "B": 0.5})
    sigma = 0.01 / np.sqrt(2) * 100
    assert r.var95_pct == pytest.approx(1.645 * sigma, rel=0.08)
    assert r.es95_pct == pytest.approx(2.063 * sigma, rel=0.08)
    assert r.var99_pct > r.es95_pct * 0.95 and r.es95_pct > r.var95_pct
    assert abs(r.correlation[0][1]) < 0.06
    assert r.volatility_annual_pct == pytest.approx(sigma * np.sqrt(365.25), rel=0.06)


def test_portfolio_risk_aligns_calendars_and_needs_history():
    crypto = {i * 86400: 100.0 + i % 3 for i in range(140)}
    stock = {d: 50.0 + (d // 86400) % 5 for d in crypto if (d // 86400) % 7 < 5}
    r = portfolio_risk({"C": crypto, "S": stock}, {"C": 0.5, "S": 0.5})
    assert r.observations == len(stock) - 1
    assert portfolio_risk({"C": dict(list(crypto.items())[:30])}, {"C": 1}) is None


def test_allocation_helpers():
    parts = breakdown([("a", 60), ("b", 20), ("a", 20)])
    assert [(p.key, p.pct) for p in parts] == [("a", 80), ("b", 20)]
    assert effective_positions([1, 1, 1, 1]) == pytest.approx(4)
    items = {i.key: i for i in rebalance({"stock": 700, "cash": 300}, {"stock": 50, "etf": 40, "cash": 10})}
    assert items["stock"].action == "sell" and items["stock"].amount == pytest.approx(-200)
    assert items["etf"].action == "buy" and items["etf"].amount == pytest.approx(400)
