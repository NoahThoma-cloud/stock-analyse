"""Anbieter gegen nachgestellte Antworten im dokumentierten Format, dazu Routing- und Ausfallregeln."""

import time
from datetime import UTC, datetime

import httpx
import pytest
import respx

from app.cache import get_cache
from app.config import Settings
from app.db import get_db
from app.marketdata.instruments import UNIVERSE
from app.marketdata.service import MarketData
from app.marketdata.types import DataUnavailable, Quality, Timeframe
from app.services.scanner import scan_symbol

BTC, AAPL, EURUSD = "BTC-EUR", "AAPL", "EUR-USD"


@pytest.fixture
async def make(services):
    made = []

    def build(**kw) -> MarketData:
        md = MarketData(
            Settings(_env_file=None, **{"data_mode": "auto", "news_rss_feeds": "", **kw}), get_cache(), get_db()
        )
        made.append(md)
        return md

    yield build
    for md in made:
        await md.close()


@pytest.fixture
def net():
    with respx.mock(assert_all_called=False) as mock:
        yield mock


def ticker(price="50000.0"):
    return {
        "symbol": "BTCEUR", "lastPrice": price, "priceChange": "500.0", "priceChangePercent": "1.01", "openPrice": "49500.0",
        "highPrice": "50500.0", "lowPrice": "49000.0", "volume": "1234.5", "closeTime": int(time.time() * 1000),
    }  # fmt: skip


async def test_binance_quote_and_candles(make, net):
    now = int(time.time())
    start = now // 3600 * 3600
    net.get("https://data-api.binance.vision/api/v3/ticker/24hr").respond(json=[ticker()])
    net.get("https://data-api.binance.vision/api/v3/klines").respond(json=[
        [(start - 3600) * 1000, "1", "3", "0.5", "2", "10", start * 1000 - 1, "0", 1, "0", "0", "0"],
        [start * 1000, "2", "4", "1.5", "3", "11", (start + 3600) * 1000 - 1, "0", 1, "0", "0", "0"],
    ])  # fmt: skip
    md = make()
    q = await md.quote(BTC)
    assert (q.price, q.quality, q.change_basis, q.source) == (50000, Quality.REALTIME, "24h", "Binance")
    s = await md.candles(BTC, Timeframe.H1)
    assert s.time == [start - 3600, start] and s.close == [2, 3] and not s.last_closed
    assert s.closed().close == [2]


async def test_outage_shows_stale_data_never_demo(make, net):
    route = net.get("https://data-api.binance.vision/api/v3/ticker/24hr").respond(json=[ticker()])
    net.get(url__startswith="https://api.coingecko.com").respond(500)
    md = make()
    await md.quote(BTC)
    route.mock(side_effect=httpx.ConnectError("down"))
    raw, _ = await md.cache.get(f"q:{BTC}")
    await md.cache.redis.set(f"q:{BTC}", __import__("json").dumps({"at": time.time() - 3600, "v": raw}))
    q = await md.quote(BTC)
    assert q.stale and q.quality is Quality.REALTIME and q.price == 50000
    await md.cache.redis.flushdb()
    with pytest.raises(DataUnavailable, match=r"nicht erreichbar|HTTP 500"):
        await md.quote(BTC)
    net.get("https://data-api.binance.vision/api/v3/klines").respond(500)
    _, gaps = await scan_symbol(md, BTC, [Timeframe.H1])
    assert len(gaps) == 1, "Ein Ausfall bleibt sichtbar, auch wenn die Ersatzquelle diese Zeiteinheit nicht führt"


async def test_coingecko_steps_in_for_binance(make, net):
    net.get(url__startswith="https://data-api.binance.vision").respond(451)
    net.get("https://api.coingecko.com/api/v3/simple/price").respond(
        json={"bitcoin": {"eur": 51000, "eur_24h_vol": 1e9, "eur_24h_change": 2.0, "last_updated_at": 1_700_000_000}}
    )
    q = await make().quote(BTC)
    assert q.source == "CoinGecko" and q.quality is Quality.DELAYED and q.change == pytest.approx(1000)


async def test_auto_mode_uses_demo_only_without_provider(make, net):
    md = make()
    assert (await md.quote(AAPL)).quality is Quality.DEMO and md.mode() == "mixed"
    with pytest.raises(DataUnavailable, match="Kein Datenanbieter"):
        await make(data_mode="live").quote(AAPL)
    net.get("https://api.twelvedata.com/quote").respond(json={"status": "error", "code": 401, "message": "x"})
    with pytest.raises(DataUnavailable, match="Schlüssel ungültig"):
        await make(twelvedata_api_key="k").quote(AAPL)


async def test_frankfurter_is_marked_as_reference_rate(make, net):
    net.get(url__startswith="https://api.frankfurter.dev/v1/").respond(
        json={
            "base": "EUR",
            "rates": {"2026-01-02": {"USD": 1.10}, "2026-01-05": {"USD": 1.12}, "2026-01-06": {"USD": 1.11}},
        }
    )
    md = make()
    q = await md.quote(EURUSD)
    assert q.quality is Quality.EOD and q.change == pytest.approx(-0.01) and q.as_of.date().isoformat() == "2026-01-06"
    daily = await md.candles(EURUSD, Timeframe.D1)
    assert not daily.has_ohlc and not daily.has_volume and daily.close == [1.10, 1.12, 1.11]
    weekly = await md.candles(EURUSD, Timeframe.W1)
    assert weekly.close == [1.10, 1.11] and datetime.fromtimestamp(weekly.time[1], UTC).weekday() == 0
    with pytest.raises(DataUnavailable, match="nur Tageskurse"):
        await md.candles(EURUSD, Timeframe.H1)
    status = {p["name"]: p["error"] for p in md.provider_status()}
    assert status["frankfurter"] is None, "Eine nicht angebotene Zeiteinheit ist keine Störung"
    _, gaps = await scan_symbol(md, EURUSD, [Timeframe.H1, Timeframe.H4])
    assert gaps == [], "Der Scanner meldet nur echte Datenlücken"
    assert (await md.fx("USD", "EUR")).rate == pytest.approx(1 / 1.11)
    assert (await md.fx("EUR", "EUR")).rate == 1


async def test_twelvedata_batch_and_budget(make, net):
    row = {
        "symbol": "AAPL", "currency": "USD", "timestamp": 1_700_000_000, "open": "1", "high": "2", "low": "1", "close": "1.5",
        "volume": "100", "change": "0.5", "percent_change": "50",
    }  # fmt: skip
    route = net.get("https://api.twelvedata.com/quote").respond(
        json={"AAPL": row, "MSFT": {"status": "error", "code": 404}}
    )
    md = make(twelvedata_api_key="geheim", twelvedata_per_minute=3)
    quotes, errors = await md.quotes(["AAPL", "MSFT"])
    assert quotes["AAPL"].price == 1.5 and "MSFT" in errors
    assert route.calls[0].request.headers["authorization"] == "apikey geheim" and "geheim" not in str(
        route.calls[0].request.url
    )
    _, errors = await md.quotes(["NVDA", "TSLA"])
    assert "Abrufkontingent" in errors["NVDA"] and route.call_count == 1, "Limit wird vor dem Abruf geprüft"


async def test_twelvedata_search_registers_only_real_hits(make, net):
    net.get("https://api.twelvedata.com/symbol_search").respond(json={"data": [
        {"symbol": "MC", "instrument_name": "LVMH", "exchange": "Euronext", "mic_code": "XPAR", "instrument_type": "Common Stock",
         "country": "France", "currency": "EUR"},
        {"symbol": "X", "instrument_name": "Option", "instrument_type": "Warrant", "currency": "EUR"},
    ]})  # fmt: skip
    md = make(twelvedata_api_key="k")
    hits = await md.search("LVMH")
    assert [h.symbol for h in hits] == ["MC.XPAR"] and hits[0].provider_symbols["twelvedata"] == "MC:XPAR"
    await md.register("MC.XPAR")
    assert (await make().instrument("MC.XPAR")).name == "LVMH"
    with pytest.raises(DataUnavailable):
        await md.register("NICHT.GESUCHT")


async def test_fmp_and_alphavantage_fundamentals(make, net):
    net.get("https://financialmodelingprep.com/stable/profile").respond(
        json=[{"companyName": "Apple", "sector": "Technology", "marketCap": 3e12, "beta": 1.2, "currency": "USD"}]
    )
    net.get("https://financialmodelingprep.com/stable/ratios-ttm").respond(json=[{"priceToEarningsRatioTTM": 30.5}])
    f = await make(fmp_api_key="k").fundamentals(AAPL)
    assert {m.key: m.value for m in f.metrics} == {"marketCap": 3e12, "beta": 1.2, "priceToEarningsRatioTTM": 30.5}
    await get_cache().redis.flushdb()
    net.get("https://www.alphavantage.co/query").respond(json={"Information": "rate limit"})
    with pytest.raises(DataUnavailable, match="Abruflimit"):
        await make(alphavantage_api_key="k").fundamentals(AAPL)


async def test_unexpected_format_is_contained(make, net):
    net.get("https://data-api.binance.vision/api/v3/ticker/24hr").respond(json=[{"symbol": "BTCEUR"}])
    net.get(url__startswith="https://api.coingecko.com").respond(json={})
    with pytest.raises(DataUnavailable):
        await make().quote(BTC)


async def test_rss_news(make, net):
    xml = """<?xml version="1.0"?><rss><channel>
      <item><title>Zinsentscheid &amp; Ausblick</title><link>https://www.ecb.europa.eu/a</link>
        <description>&lt;p&gt;Text&lt;/p&gt;</description><pubDate>Tue, 06 Jan 2026 13:15:00 GMT</pubDate></item>
      <item><title>Unsicher</title><link>javascript:alert(1)</link><pubDate>Mon, 05 Jan 2026 13:15:00 GMT</pubDate></item>
    </channel></rss>"""
    net.get("https://a.example/rss").respond(text=xml)
    net.get("https://b.example/rss").respond(500)
    md = make(news_rss_feeds="EZB|https://a.example/rss,Defekt|https://b.example/rss")
    news = await md.news()
    assert [n.title for n in news] == ["Zinsentscheid & Ausblick", "Unsicher"]
    assert news[0].summary == "Text" and news[1].url is None


def test_universe_is_consistent():
    assert all(i.symbol == s and i.provider_symbols for s, i in UNIVERSE.items())
