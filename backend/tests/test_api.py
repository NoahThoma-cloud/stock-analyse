import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.config import get_settings
from app.db import get_db
from app.marketdata.types import Quality, Quote
from app.models import AuditLog, Order, PortfolioSnapshot, Signal
from app.services.alerts import announce_signals, check_manual_stops, check_quotes
from app.services.orders import process_paper_accounts
from app.services.scanner import run_scan


@pytest.fixture
def price(services, monkeypatch):
    """Setzt den Kurs einzelner Symbole von Hand; alles andere bleibt Demo."""
    fixed: dict[str, float] = {}
    original = services.md.demo.quotes

    async def quotes(instruments):
        out = await original(instruments)
        for i in instruments:
            if i.symbol in fixed:
                out[i.symbol] = Quote(
                    symbol=i.symbol, price=fixed[i.symbol], currency=i.currency, change=0, change_pct=0,
                    as_of=datetime.now(UTC), source="Test", quality=Quality.DEMO,
                )  # fmt: skip
        return out

    async def set_price(symbol: str, value: float):
        fixed[symbol] = value
        await services.md.cache.redis.delete(f"q:{symbol}")

    monkeypatch.setattr(services.md.demo, "quotes", quotes)
    return set_price


async def run_orders(services):
    async with get_db().session() as session:
        await process_paper_accounts(services.md, services.md.cache, session, get_settings())


# --- Auth ---------------------------------------------------------------------------


async def test_setup_closes_registration_and_login_works(anon):
    assert (await anon.get("/auth/status")).json()["setup_required"] is True
    body = {"email": "a@b.de", "password": "ein-langes-passwort"}
    assert (await anon.post("/auth/register", json=body)).status_code == 201
    assert (await anon.post("/auth/register", json={**body, "email": "c@d.de"})).status_code == 403
    await anon.post("/auth/logout")
    assert (await anon.get("/portfolios")).status_code == 401
    assert (await anon.post("/auth/login", json={**body, "password": "falsch"})).status_code == 401
    assert (await anon.post("/auth/login", json=body)).status_code == 200
    assert (await anon.get("/portfolios")).status_code == 200


async def test_logout_invalidates_stolen_token(api):
    token = api.cookies["atlas_session"]
    await api.post("/auth/logout")
    assert (await api.get("/portfolios", headers={"Authorization": f"Bearer {token}"})).status_code == 401


async def test_login_is_rate_limited(api):
    codes = [
        (await api.post("/auth/login", json={"email": "trader@example.org", "password": "x"})).status_code
        for _ in range(9)
    ]
    assert codes[:8] == [401] * 8 and codes[8] == 429


async def test_foreign_origin_is_rejected(api):
    r = await api.post("/auth/logout", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


async def test_everything_requires_login(anon):
    schema = (await anon.get("/openapi.json")).json()
    open_paths = {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/register"}
    fake = "00000000-0000-0000-0000-000000000000"
    checked = 0
    for path, methods in schema["paths"].items():
        if path in open_paths:
            continue
        url = path.removeprefix("/api")
        for name in ("symbol", "portfolio_id", "position_id", "order_id", "alert_id", "analysis_id"):
            url = url.replace("{" + name + "}", "AAPL" if name == "symbol" else fake)
        for method in methods:
            r = await anon.request(method.upper(), url, json={})
            assert r.status_code == 401, f"{method} {path}: {r.status_code}"
            checked += 1
    assert checked > 30


# --- Marktdaten -----------------------------------------------------------------------


async def test_demo_data_is_labelled(api):
    rows = (await api.get("/markets")).json()
    assert len(rows) > 30 and all(r["quote"]["quality"] == "demo" for r in rows)
    assert (await api.get("/status")).json()["active"] == "demo"
    assert all(n["is_demo"] for n in (await api.get("/news")).json())


@pytest.mark.parametrize("timeframe", ["1m", "5m", "15m", "1h", "4h", "1d", "1w"])
async def test_chart_for_every_timeframe(api, timeframe):
    chart = (await api.get(f"/instruments/BTC-EUR/chart?timeframe={timeframe}")).json()
    n = len(chart["series"]["time"])
    assert n == 500 and all(len(v) == n for v in chart["overlay"].values())
    assert chart["overlay"]["ema200"][0] is not None, "EMA 200 braucht Vorlauf"
    assert chart["vwap_kind"] == ("rolling20" if timeframe in ("1d", "1w") else "session")


async def test_unknown_symbol_and_missing_fundamentals(api):
    assert (await api.get("/instruments/NOPE")).status_code == 503
    r = await api.get("/instruments/AAPL/fundamentals")
    assert r.status_code == 503 and "Bilanzzahlen" in r.json()["detail"]


async def test_watchlist(api):
    before = (await api.get("/watchlist")).json()
    assert before and len(before[0]["spark"]) == 30
    await api.post("/watchlist", json={"symbol": "SOL-EUR"})
    await api.post("/watchlist", json={"symbol": "SOL-EUR"})
    assert len((await api.get("/watchlist")).json()) == len(before) + 1
    await api.delete("/watchlist/SOL-EUR")
    assert len((await api.get("/watchlist")).json()) == len(before)
    assert (await api.post("/watchlist", json={"symbol": "ERFUNDEN"})).status_code == 503


async def test_timeframes_and_sentiment(api):
    frames = (await api.get("/instruments/ETH-EUR/timeframes")).json()
    assert [f["timeframe"] for f in frames] == ["15m", "1h", "4h", "1d", "1w"]
    assert all(-100 <= f["trend"]["score"] <= 100 for f in frames)
    groups = (await api.get("/sentiment")).json()
    assert {g["group"] for g in groups} == {"Aktien & ETFs", "Krypto"} and all(g["is_demo"] for g in groups)


# --- Scanner und Alarme -----------------------------------------------------------------


async def test_scan_is_idempotent_and_announced(api, services):
    fresh = await run_scan(get_db(), services.md, services.md.cache, get_settings())
    again = await run_scan(get_db(), services.md, services.md.cache, get_settings())
    assert fresh and len(again) <= 2, "Dieselbe Kerze darf nicht erneut melden"
    listed = (await api.get("/signals")).json()
    assert listed and all(s["is_demo"] and s["data_quality"] == "demo" for s in listed)
    await api.post("/alerts", json={"kind": "signal", "threshold": 0})
    async with get_db().session() as session:
        signals = list(await session.scalars(select(Signal)))
        await announce_signals(session, services.md.cache, signals)
    notes = (await api.get("/notifications")).json()
    watched = {r["instrument"]["symbol"] for r in (await api.get("/watchlist")).json()}
    assert {n["symbol"] for n in notes["items"]} <= watched
    assert all(n["title"].startswith("[DEMO]") for n in notes["items"])


async def test_price_alert_fires_once(api, services, price):
    await price("BTC-EUR", 50_000)
    await api.post("/alerts", json={"kind": "price_above", "symbol": "BTC-EUR", "threshold": 55_000})
    for value, unread in ((50_000, 0), (56_000, 1), (57_000, 1)):
        await price("BTC-EUR", value)
        async with get_db().session() as session:
            await check_quotes(session, services.md, services.md.cache)
        assert (await api.get("/notifications")).json()["unread"] == unread
    assert (await api.get("/alerts")).json()[0]["active"] is False
    await api.post("/notifications/read")
    assert (await api.get("/notifications")).json()["unread"] == 0


# --- Paper Trading ------------------------------------------------------------------------


async def order(api, portfolio, **kw):
    body = {"portfolio_id": portfolio, "symbol": "BTC-EUR", "side": "buy", "quantity": 0.01, **kw}
    return await api.post("/orders", json=body)


async def test_buy_needs_confirmation_then_books_exactly(api, paper, price):
    await price("BTC-EUR", 50_000)
    preview = (await order(api, paper, stop_loss=48_000, take_profit=56_000)).json()
    assert preview["order"]["status"] == "pending_confirmation" and preview["order"]["risk_check"]["allowed"]
    assert (await api.get(f"/portfolios/{paper}")).json()["positions"] == [], "Vor der Bestätigung passiert nichts"
    done = (await api.post(f"/orders/{preview['order']['id']}/confirm")).json()
    assert done["status"] == "filled" and done["fill_price"] == pytest.approx(50_025)
    view = (await api.get(f"/portfolios/{paper}")).json()
    assert view["cash"] == pytest.approx(5000 - 500.25 - 0.50025)
    assert view["equity"] - view["deposited"] == pytest.approx(view["realized_pnl"] + view["unrealized_pnl"])
    assert view["positions"][0]["stop_loss"] == 48_000
    assert (await api.post(f"/orders/{done['id']}/confirm")).status_code == 409, "Doppelte Bestätigung"


async def test_overrisk_is_blocked_on_the_server(api, paper, price):
    await price("BTC-EUR", 50_000)
    for kw, code in (
        ({"stop_loss": None}, "stop_missing"),
        ({"stop_loss": 40_000}, "trade_risk"),
        ({"stop_loss": 49_900, "quantity": 0.03}, "position_size"),
    ):
        preview = (await order(api, paper, **kw)).json()["order"]
        blocked = {c["code"] for c in preview["risk_check"]["checks"] if c["severity"] == "block"}
        assert code in blocked and not preview["risk_check"]["allowed"]
        result = (await api.post(f"/orders/{preview['id']}/confirm")).json()
        assert result["status"] == "rejected" and result["reason"]
    assert (await api.get(f"/portfolios/{paper}")).json()["positions"] == []


async def test_risk_is_rechecked_when_price_moves_before_confirmation(api, paper, price):
    await price("BTC-EUR", 50_000)
    preview = (await order(api, paper, stop_loss=48_000)).json()["order"]
    await price("BTC-EUR", 56_000)
    assert (await api.post(f"/orders/{preview['id']}/confirm")).json()["status"] == "rejected"


async def test_confirmation_expires(api, paper, price):
    await price("BTC-EUR", 50_000)
    preview = (await order(api, paper, stop_loss=48_000)).json()["order"]
    async with get_db().session() as session:
        await session.execute(update(Order).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        await session.commit()
    assert (await api.post(f"/orders/{preview['id']}/confirm")).json()["status"] == "expired"


async def test_live_broker_is_unavailable(api, paper):
    r = await order(api, paper, broker="live", stop_loss=1)
    assert r.status_code == 409 and "Live-Broker" in r.json()["detail"]


async def buy(api, paper, **kw):
    preview = (await order(api, paper, **{"stop_loss": 48_000, **kw})).json()["order"]
    return (await api.post(f"/orders/{preview['id']}/confirm")).json()


async def test_stop_loss_closes_position(api, paper, services, price):
    await price("BTC-EUR", 50_000)
    await buy(api, paper)
    await price("BTC-EUR", 47_900)
    await run_orders(services)
    view = (await api.get(f"/portfolios/{paper}")).json()
    assert view["positions"] == [] and view["cash"] == pytest.approx(view["equity"])
    assert -30 < view["realized_pnl"] < -20
    sell = (await api.get("/orders")).json()[0]
    assert sell["side"] == "sell" and "Stop-Loss" in sell["reason"] and sell["realized_pnl"] < 0
    assert view["realized_pnl"] == pytest.approx(view["equity"] - view["deposited"])


async def test_limit_order_waits_and_fills(api, paper, services, price):
    await price("BTC-EUR", 50_000)
    waiting = await buy(api, paper, type="limit", limit_price=49_000)
    assert waiting["status"] == "open"
    await run_orders(services)
    assert (await api.get("/orders")).json()[0]["status"] == "open"
    await price("BTC-EUR", 48_900)
    await run_orders(services)
    filled = (await api.get("/orders")).json()[0]
    assert filled["status"] == "filled" and filled["fill_price"] <= 49_000


async def test_cannot_oversell_or_loosen_stop_too_far(api, paper, price):
    await price("BTC-EUR", 50_000)
    await buy(api, paper)
    assert (await order(api, paper, side="sell", quantity=0.02)).status_code == 409
    position = (await api.get(f"/portfolios/{paper}")).json()["positions"][0]
    url = f"/portfolios/{paper}/positions/{position['id']}"
    assert (await api.patch(url, json={"stop_loss": None})).status_code == 409
    assert (await api.patch(url, json={"stop_loss": 40_000})).status_code == 409
    assert (await api.patch(url, json={"quantity": 5})).status_code == 409
    assert (await api.patch(url, json={"stop_loss": 49_000})).status_code == 200


async def test_parallel_confirmations_cannot_double_spend(api, paper, price):
    await price("BTC-EUR", 50_000)
    ids = [(await order(api, paper, quantity=0.012, stop_loss=48_500)).json()["order"]["id"] for _ in range(3)]
    results = await asyncio.gather(*(api.post(f"/orders/{i}/confirm") for i in ids))
    states = sorted(r.json()["status"] for r in results)
    view = (await api.get(f"/portfolios/{paper}")).json()
    assert states == ["filled", "rejected", "rejected"], "20-%-Limit gilt über alle Orders"
    assert view["positions"][0]["quantity"] == pytest.approx(0.012)


# --- Selbst gepflegtes Depot -----------------------------------------------------------------


async def test_manual_portfolio_bookkeeping(api, price, services):
    await price("AAPL", 200)
    await price("EUR-USD", 1.25)
    pid = (await api.post("/portfolios", json={"name": "Depot", "kind": "manual", "cash": 1000})).json()["id"]
    view = (await api.post(f"/portfolios/{pid}/positions", json={"symbol": "AAPL", "quantity": 5, "price": 180})).json()
    p = view["positions"][0]
    assert (
        p["value"] == pytest.approx(800) and p["cost"] == pytest.approx(720) and p["pnl_pct"] == pytest.approx(100 / 9)
    )
    assert view["equity"] == pytest.approx(1800) and view["total_pnl"] == pytest.approx(80)
    # Zukauf aus dem Barbestand ändert das Ergebnis nicht.
    view = (
        await api.post(
            f"/portfolios/{pid}/positions", json={"symbol": "AAPL", "quantity": 5, "price": 200, "pay_from_cash": True}
        )
    ).json()
    assert view["positions"][0]["avg_price"] == pytest.approx(190) and view["cash"] == pytest.approx(200)
    assert view["total_pnl"] == pytest.approx(80)
    position = view["positions"][0]["id"]
    view = (await api.post(f"/portfolios/{pid}/positions/{position}/close", json={"quantity": 4, "price": 210})).json()
    assert view["realized_pnl"] == pytest.approx(4 * 20 * 0.8)
    assert view["total_pnl"] == pytest.approx(view["realized_pnl"] + view["unrealized_pnl"])
    # Kaufkurs korrigieren ist kein Gewinn aus dem Nichts, sondern eine andere Einzahlung.
    view = (
        await api.patch(f"/portfolios/{pid}/positions/{position}", json={"avg_price": 195, "stop_loss": 205})
    ).json()
    assert view["total_pnl"] == pytest.approx(view["realized_pnl"] + view["unrealized_pnl"])
    view = (await api.delete(f"/portfolios/{pid}/positions/{position}")).json()
    assert view["positions"] == [] and view["total_pnl"] == pytest.approx(view["realized_pnl"])
    assert (await api.post(f"/portfolios/{pid}/cash", json={"amount": -99999})).status_code == 409


async def test_manual_stop_only_warns(api, services, price):
    await price("BTC-EUR", 50_000)
    pid = (await api.post("/portfolios", json={"name": "D", "kind": "manual"})).json()["id"]
    body = {"symbol": "BTC-EUR", "quantity": 0.1, "price": 50_000, "stop_loss": 49_000}
    await api.post(f"/portfolios/{pid}/positions", json=body)
    await price("BTC-EUR", 48_000)
    for _ in range(2):
        async with get_db().session() as session:
            await check_manual_stops(session, services.md, services.md.cache)
    notes = (await api.get("/notifications")).json()["items"]
    assert len(notes) == 1 and "nichts verkauft" in notes[0]["body"]
    assert len((await api.get(f"/portfolios/{pid}")).json()["positions"]) == 1


async def test_analytics_history_and_flow_adjustment(api, paper, services, price):
    pid = (await api.post("/portfolios", json={"name": "Mix", "kind": "manual", "cash": 1000})).json()["id"]
    for symbol, qty, cost in (("AAPL", 3, 190), ("VWCE.DE", 10, 120), ("BTC-EUR", 0.01, 60_000)):
        await api.post(f"/portfolios/{pid}/positions", json={"symbol": symbol, "quantity": qty, "price": cost})
    a = (await api.get(f"/portfolios/{pid}/analytics")).json()
    assert sum(s["pct"] for s in a["by_class"]) == pytest.approx(100)
    assert a["risk"]["observations"] >= 60 and a["es95_amount"] >= a["var95_amount"] > 0
    assert len(a["risk"]["correlation"]) == 3 and a["foreign_currency_pct"] > 0
    async with get_db().session() as session:
        now = datetime.now(UTC)
        for days, equity, flows in ((3, 1000, 1000), (2, 2100, 2000), (1, 1890, 2000)):
            session.add(
                PortfolioSnapshot(
                    portfolio_id=paper,
                    taken_at=now - timedelta(days=days),
                    equity=equity,
                    flows=flows,
                    is_demo=True,
                )
            )
        await session.commit()
    h = (await api.get(f"/portfolios/{paper}/history")).json()
    # +1000 Einzahlung ist keine Rendite: 1000 → 1100 (+10 %) → 990 (−10 %).
    assert [round(p["index"], 1) for p in h["points"][:3]] == [100, 110, 99]
    assert h["is_demo"] and h["drawdown"]["max_drawdown_pct"] == pytest.approx(10)


async def test_carried_gain_is_neither_day_result_nor_performance(api, price):
    await price("AAPL", 200)
    pid = (await api.post("/portfolios", json={"name": "Alt", "kind": "manual", "cash": 1000})).json()["id"]
    url = f"/portfolios/{pid}"
    body = {"symbol": "AAPL", "quantity": 10, "price": 100}
    view = (await api.post(f"{url}/positions", json=body)).json()
    assert view["total_pnl"] == pytest.approx(view["positions_value"] / 2)
    assert view["flows"] == pytest.approx(view["equity"], rel=1e-6)
    assert view["day_basis"] == "quotes" and view["day_pnl"] < view["total_pnl"]
    held = view["positions"][0]["id"]
    view = (await api.patch(f"{url}/positions/{held}", json={"avg_price": 150})).json()
    assert view["flows"] == pytest.approx(view["equity"], rel=1e-6)
    view = (await api.delete(f"{url}/positions/{held}")).json()
    assert view["flows"] == pytest.approx(1000) and view["equity"] == 1000


async def test_foreign_portfolio_is_invisible(api, paper, monkeypatch):
    monkeypatch.setattr(get_settings(), "allow_registration", True)
    await api.post("/auth/register", json={"email": "zwei@example.org", "password": "noch-ein-passwort"})
    assert (await api.get(f"/portfolios/{paper}")).status_code == 404
    assert (await order(api, paper, stop_loss=1)).status_code == 404


# --- Risiko ------------------------------------------------------------------------------------


async def test_calculator_and_settings(api, paper):
    body = {
        "portfolio_id": paper,
        "symbol": "BTC-EUR",
        "entry": 50_000,
        "stop": 48_000,
        "target": 56_000,
        "risk_pct": 0.75,
    }
    r = (await api.post("/risk/calculate", json=body)).json()
    assert r["sizing"]["loss_at_stop"] <= 37.5 and r["check"]["allowed"]
    assert (await api.post("/risk/calculate", json={**body, "stop": 51_000})).status_code == 422
    current = (await api.get("/risk/settings")).json()
    assert current["risk_per_trade_pct"] == 0.75
    assert (await api.put("/risk/settings", json={**current, "max_risk_per_trade_pct": 5})).status_code == 422
    bad = {**current, "target_allocation": {**current["target_allocation"], "cash": 50}}
    assert (await api.put("/risk/settings", json=bad)).status_code == 422
    assert (await api.put("/risk/settings", json={**current, "risk_per_trade_pct": 0.5})).status_code == 200
    async with get_db().session() as session:
        assert await session.scalar(select(AuditLog).where(AuditLog.action == "risk_settings_changed"))


async def test_calculator_warns_over_limit(api, paper):
    body = {"portfolio_id": paper, "symbol": "BTC-EUR", "entry": 50_000, "stop": 45_000, "risk_pct": 1.8}
    r = (await api.post("/risk/calculate", json=body)).json()
    assert not r["check"]["allowed"]


# --- WebSocket ----------------------------------------------------------------------------------


async def test_hub_filters_by_symbol_and_user(services):
    from app.api.ws import Client, Hub

    hub = Hub(services.md.cache)
    a, b = Client(None, "a", {"BTC-EUR"}), Client(None, "b", set())
    hub.clients = {a, b}
    hub.dispatch(json.dumps({"type": "quote", "data": {"symbol": "BTC-EUR"}}))
    hub.dispatch(json.dumps({"type": "notification", "user_id": "b", "data": {}}))
    assert (a.queue.qsize(), b.queue.qsize()) == (1, 1)
    assert "notification" in b.queue.get_nowait()
