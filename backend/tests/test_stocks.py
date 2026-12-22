"""Aktien ohne kostenpflichtige Quellen: Börsenkalender, sparsame Abrufe, Nachrichten, Splits, Berichtstermine."""

import re
import time as real_time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app.cache import get_cache
from app.db import get_db
from app.marketdata import bars, hours, newsdesk
from app.marketdata.hours import LONDON, NEW_YORK, SIX, XETRA, closed_since, holidays, is_open, session, traded_since
from app.marketdata.instruments import UNIVERSE
from app.marketdata.providers import sec
from app.marketdata.types import AssetClass, CandleSeries, DataUnavailable, NewsItem, Quality, Quote, Timeframe
from app.models import AlertRule, Notification, Order, Portfolio, Position, PriceAnchor, User
from app.services import splits
from app.services.alerts import check_manual_stops
from app.services.news import announce_news

AAPL, SAP = UNIVERSE["AAPL"], UNIVERSE["SAP.DE"]
FEEDS = "Google News|https://news.example/q?q={query},Nasdaq|https://nasdaq.example/f?symbol={symbol}"


def headline(title: str, source: str, **more) -> NewsItem:
    return NewsItem(title=title, url=None, source=source, **more)


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


# --- Kalender -----------------------------------------------------------------------


def test_us_holidays_match_the_official_calendar():
    # Veröffentlichte Feiertage der NYSE
    assert holidays("NYSE", 2026) == {
        date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3), date(2026, 5, 25), date(2026, 6, 19),
        date(2026, 7, 3), date(2026, 9, 7), date(2026, 11, 26), date(2026, 12, 25),
    }  # fmt: skip
    assert holidays("NYSE", 2027) == {
        date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 3, 26), date(2027, 5, 31), date(2027, 6, 18),
        date(2027, 7, 5), date(2027, 9, 6), date(2027, 11, 25), date(2027, 12, 24),
    }  # fmt: skip
    assert date(2021, 12, 31) not in holidays("NYSE", 2022) | holidays("NYSE", 2021), "Neujahr 2022 fiel auf Samstag"


def test_european_holidays():
    assert {date(2026, 4, 3), date(2026, 4, 6), date(2026, 5, 1), date(2026, 12, 24)} <= holidays("XETRA", 2026)
    assert date(2026, 5, 14) in holidays("SIX", 2026) and date(2026, 5, 14) not in holidays("XETRA", 2026)
    assert {date(2026, 12, 25), date(2026, 12, 28)} <= holidays("LSE", 2026)
    assert {date(2027, 12, 27), date(2027, 12, 28)} <= holidays("LSE", 2027)


def test_sessions_and_short_days():
    assert session(NEW_YORK, date(2026, 11, 27))[1].hour == 13, "Freitag nach Thanksgiving"
    assert session(NEW_YORK, date(2026, 11, 26)) is None and session(NEW_YORK, date(2026, 11, 28)) is None
    assert session(LONDON, date(2026, 12, 24))[1].hour == 12
    assert session(SIX, date(2026, 5, 14)) is None and session(XETRA, date(2026, 5, 14)) is not None
    assert is_open(AAPL, at("2026-12-22T14:30")) and not is_open(AAPL, at("2026-12-22T14:29"))
    assert is_open(SAP, at("2026-07-03T10:00")) and not is_open(AAPL, at("2026-07-03T15:00"))


def test_no_requests_when_nothing_traded():
    friday_night = at("2026-12-18T22:00")
    assert not traded_since(AAPL, friday_night, at("2026-12-21T14:00"))
    assert traded_since(AAPL, friday_night, at("2026-12-21T14:31"))
    assert not closed_since(AAPL, friday_night, at("2026-12-21T21:10"))
    assert closed_since(AAPL, friday_night, at("2026-12-21T21:20")), "20 Minuten nach Börsenschluss"
    assert not traded_since(AAPL, at("2026-12-24T19:00"), at("2026-12-27T20:00")), "Weihnachten"


# --- Kerzen -------------------------------------------------------------------------


def series(tf: Timeframe, rows: list[tuple], symbol: str = "AAPL", source: str = "Twelve Data", **kw) -> CandleSeries:
    columns = {k: [r[i] for r in rows] for i, k in enumerate(bars.FIELDS)}
    base = {"as_of": datetime.fromtimestamp(rows[-1][0], UTC), "quality": Quality.DELAYED, "source": source}
    return CandleSeries(symbol=symbol, timeframe=tf, currency="USD", **columns, **{**base, **kw})


def ts(text: str) -> int:
    return int(at(text).timestamp())


def test_four_hours_start_at_the_opening_bell():
    # Echte Stundenkerzen von Apple; die Vier-Stunden-Werte liefert der Anbieter genauso.
    rows = [(ts("2026-12-18T20:30"), 338, 338.3, 337.9, 338.03, 5)]
    values = [(336.21, 341.44, 336.11, 340.79), (340.81, 341.92, 340.31, 340.93), (340.96, 340.98, 338.83, 339.36),
              (339.36, 341.45, 339.36, 341.03), (341.04, 341.74, 340.76, 340.87)]  # fmt: skip
    rows += [(ts(f"2026-12-21T{14 + i}:30"), *v, 10) for i, v in enumerate(values)]
    out = bars.combine(AAPL, series(Timeframe.H1, rows), Timeframe.H4)
    assert out.time == [ts("2026-12-21T14:30"), ts("2026-12-21T18:30")]
    assert (out.open[0], out.high[0], out.low[0], out.close[0], out.volume[0]) == (336.21, 341.92, 336.11, 341.03, 40)


def test_weeks_start_on_monday():
    rows = [(ts(f"2026-12-{d:02}T00:00"), d, d + 1, d - 1, d + 0.5, 1) for d in (10, 11, 14, 15, 16, 17, 18, 21)]
    out = bars.combine(AAPL, series(Timeframe.D1, rows), Timeframe.W1)
    assert out.time == [ts("2026-12-14T00:00"), ts("2026-12-21T00:00")]
    assert (out.open[0], out.high[0], out.low[0], out.close[0]) == (14, 19, 13, 18.5)


def quote(price: float, when: str, **kw) -> Quote:
    return Quote(symbol="AAPL", price=price, currency="USD", as_of=at(when), source="Twelve Data",
                 quality=Quality.DELAYED, **kw)  # fmt: skip


def test_quote_continues_the_running_bar():
    day = series(Timeframe.D1, [(ts("2026-12-21T00:00"), 336, 342, 336, 342, 9)])
    today = bars.extend(AAPL, day, quote(341, "2026-12-22T15:00", open=345, high=345.5, low=340.8, volume=7))
    assert today.time[-1] == ts("2026-12-22T00:00") and today.volume[-1] == 7
    assert (today.open[-1], today.high[-1], today.low[-1], today.close[-1]) == (345, 345.5, 340.8, 341)
    week = bars.extend(AAPL, series(Timeframe.W1, [(ts("2026-12-21T00:00"), 336, 342, 336, 342, 9)]),
                       quote(350, "2026-12-22T15:00", high=351, low=341))  # fmt: skip
    assert len(week.time) == 1 and (week.high[0], week.low[0], week.close[0]) == (351, 336, 350)
    hour = series(Timeframe.H1, [(ts("2026-12-22T14:30"), 345, 345, 344, 344, 9)])
    assert bars.extend(AAPL, hour, quote(340, "2026-12-22T15:10", low=330)).low == [340], "Tagestief zählt hier nicht"
    assert bars.extend(AAPL, hour, quote(340, "2026-12-22T15:31")) is hour, "Neue Stunde kommt vom Anbieter"


class Clock:
    """Verstellbare Uhr für alles, was mit Handelszeiten rechnet."""

    def __init__(self, monkeypatch, start: datetime) -> None:
        self.now = start
        clock = self

        class Fake(datetime):
            @classmethod
            def now(cls, tz=None):
                return clock.now.astimezone(tz)

        for module in ("app.marketdata.hours", "app.marketdata.bars", "app.marketdata.service", "app.services.splits"):
            monkeypatch.setattr(f"{module}.datetime", Fake)
        monkeypatch.setattr(real_time, "time", lambda: clock.now.timestamp())


def twelvedata(net, clock: Clock, factor=lambda: 1.0):
    """Antworten wie vom echten Anbieter: Kerzen nur aus Handelszeiten, letzte Kerze läuft."""
    calls: dict[str, int] = {}

    def candles(request: httpx.Request) -> httpx.Response:
        q = request.url.params
        calls[q["interval"]] = calls.get(q["interval"], 0) + 1
        rows, day = [], clock.now.date() - timedelta(days=60)
        while day <= clock.now.date():
            if h := session(NEW_YORK, day):
                if q["interval"] == "1day" and h[0] <= clock.now:
                    p = 100 / factor()
                    rows.append((day.isoformat(), p))
                t = h[0].astimezone(UTC)
                while q["interval"] == "1h" and t < min(h[1], clock.now):
                    rows.append((t.strftime("%Y-%m-%d %H:%M:%S"), 100 / factor()))
                    t += timedelta(hours=1)
            day += timedelta(days=1)
        values = [{"datetime": d, "open": p, "high": p, "low": p, "close": p, "volume": "5"} for d, p in rows]
        return httpx.Response(200, json={"status": "ok", "values": values})

    def quotes(request: httpx.Request) -> httpx.Response:
        symbols = request.url.params["symbol"].split(",")
        calls["quote"] = calls.get("quote", 0) + len(symbols)
        out = {s: {"symbol": s, "currency": "USD", "close": 100 / factor(), "change": 0, "percent_change": 0,
                   "last_quote_at": clock.now.timestamp()} for s in symbols}  # fmt: skip
        return httpx.Response(200, json=out if len(symbols) > 1 else out[symbols[0]])

    net.get("https://api.twelvedata.com/time_series").mock(side_effect=candles)
    net.get("https://api.twelvedata.com/quote").mock(side_effect=quotes)
    return calls


async def test_free_plan_covers_a_whole_trading_day(make, net, monkeypatch):
    """Zwölf Aktien rund um die Uhr beobachtet: Das Gratiskontingent von 800 Abrufen reicht."""
    clock = Clock(monkeypatch, at("2026-12-21T00:05"))
    calls = twelvedata(net, clock)
    md = make(twelvedata_api_key="k", enable_binance=False, enable_coingecko=False, enable_frankfurter=False)
    names = [s for s, i in UNIVERSE.items() if i.currency == "USD" and i.asset_class == "stock"][:12]
    oldest, late = 0.0, 0
    for step in range(24 * 12):
        quotes, _ = await md.quotes(names)
        if is_open(AAPL, clock.now - timedelta(minutes=1)) and len(quotes) == 12:
            # Zur Eröffnung sind acht Abrufe pro Minute erlaubt; der Rest ist bis zur nächsten Minute „veraltet“.
            late += sum(q.stale for q in quotes.values())
            oldest = max(oldest, *((clock.now - q.as_of).total_seconds() for q in quotes.values() if not q.stale))
        if step % 3 == 0:
            for name in names:
                for tf in (Timeframe.H1, Timeframe.H4, Timeframe.D1, Timeframe.W1):
                    if step < 6 or name == names[0]:
                        try:
                            await md.candles(name, tf, 50)
                        except Exception as err:
                            assert "Abrufkontingent" in str(err)
        clock.now += timedelta(minutes=5)
    assert await get_cache().budget_used("twelvedata") <= 800
    assert calls["1h"] <= 12 + 9 and calls["1day"] <= 12 + 1 and set(calls) == {"1h", "1day", "quote"}
    assert late <= 8
    assert oldest < 1500, "Alle Kurse bleiben während des Handels jünger als 25 Minuten"
    before = dict(calls)
    clock.now = at("2026-12-22T03:00")
    for _ in range(40):
        await md.quotes(names)
        await md.candles(names[0], Timeframe.H1, 50)
        clock.now += timedelta(minutes=15)
    assert calls == before, "Nachts wird nichts abgefragt"


async def test_signals_wait_for_the_final_daily_bar(make, net, monkeypatch):
    clock = Clock(monkeypatch, at("2026-12-22T16:00"))
    twelvedata(net, clock)
    md = make(twelvedata_api_key="k")
    assert not (await md.candles("AAPL", Timeframe.D1)).last_closed
    clock.now = at("2026-12-22T21:10")
    assert not (await md.candles("AAPL", Timeframe.D1)).last_closed, "Schlusskurs kann noch nachlaufen"
    clock.now = at("2026-12-22T21:25")
    day = await md.candles("AAPL", Timeframe.D1)
    assert day.last_closed and day.time[-1] == ts("2026-12-22T00:00")
    clock.now = at("2026-12-23T09:00")
    assert (await md.candles("AAPL", Timeframe.D1)).last_closed


async def test_overview_never_spends_the_budget(make, net, monkeypatch):
    clock = Clock(monkeypatch, at("2026-12-22T16:00"))
    calls = twelvedata(net, clock)
    md = make(twelvedata_api_key="k", enable_binance=False)
    quotes, errors = await md.quotes(["AAPL", "MSFT"], lazy=True)
    assert not quotes and "im Hintergrund" in errors["AAPL"] and not calls
    await md.quote("AAPL")
    clock.now = at("2026-12-23T15:00")
    quotes, _ = await md.quotes(["AAPL"], lazy=True)
    assert quotes["AAPL"].quality is Quality.EOD and calls["quote"] == 1, "Kurs von gestern heißt Schlusskurs"
    for _ in range(3):
        await md.fill_closes()
        clock.now += timedelta(minutes=1)
    assert calls["quote"] == 10, "Je Minute höchstens drei Werte"


@pytest.mark.parametrize("status", [403, 404])
async def test_stock_outside_the_free_plan_is_asked_once(make, net, status):
    text = "This symbol is available starting with the Grow plan. Consider upgrading at https://twelvedata.com/pricing"
    body = {"code": status, "status": "error", "message": text}
    route = net.get("https://api.twelvedata.com/quote").respond(status, json=body)
    md = make(twelvedata_api_key="k")
    for _ in range(3):
        _, errors = await md.quotes(["SAP.DE"])
        assert "nicht enthalten" in errors["SAP.DE"]
    assert route.call_count == 1
    assert next(p for p in md.provider_status() if p["name"] == "twelvedata")["error"] is None, "Keine Störung"
    # Mit kostenlosem Alpha-Vantage-Schlüssel kommt der Schlusskurs von dort.
    days = {f"2026-12-{d}": {"1. open": "1", "2. high": "3", "3. low": "1", "4. close": str(d), "5. volume": "9"}
            for d in (18, 21)}  # fmt: skip
    daily = net.get("https://www.alphavantage.co/query").respond(json={"Time Series (Daily)": days})
    both = make(twelvedata_api_key="k", alphavantage_api_key="k")
    q = await both.quote("SAP.DE")
    assert (q.price, q.change, q.quality) == (21, 3, Quality.EOD)
    assert (await both.candles("SAP.DE", Timeframe.D1)).close == [18, 21] and daily.call_count == 1


# --- Nachrichten --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "topic"),
    [
        ("Apple-Aktie nach Quartalszahlen: Umsatz über den Erwartungen", "earnings"),
        ("Nvidia Q3 earnings beat estimates", "earnings"),
        ("Novartis hebt Prognose für 2026 an", "guidance"),
        ("Nike cuts full-year outlook as demand cools", "guidance"),
        ("Gewinnwarnung bei Logitech", "guidance"),
        ("Pfizer übernimmt Biotech-Firma für 5 Milliarden Dollar", "merger"),
        ("EU-Kartellwächter leiten Verfahren gegen Google ein", "legal"),
        ("UBS-Chef Ermotti tritt 2027 zurück", "leadership"),
        ("Intel names new CEO", "leadership"),
        ("Nvidia kündigt Aktiensplit im Verhältnis 10:1 an", "split"),
        ("Microsoft streicht Stellen: Stellenabbau trifft 6000 Mitarbeiter", "charge"),
        ("Apple-Aktie: Jetzt kaufen oder abwarten?", "opinion"),
        ("Is Tesla Stock a Buy Now?", "opinion"),
        ("3 Stocks to Buy Before Christmas", "opinion"),
        ("Goldman Sachs senkt Kursziel für Tesla", "rating"),
        ("Coca-Cola erhöht Dividende zum 65. Mal", "dividend"),
        ("Fed beschließt Zinssenkung um 0,25 Prozentpunkte", "macro"),
        ("SNB belässt Leitzins bei null", "macro"),
        ("Apple eröffnet Laden in Zürich", "general"),
    ],
)
def test_topics(title, topic):
    assert newsdesk.classify(title) == topic


def item(title: str, source: str = "A", hours_ago: float = 1, **kw) -> NewsItem:
    return NewsItem(
        title=title, url=None, source=source, published_at=datetime.now(UTC) - timedelta(hours=hours_ago), **kw
    )


def test_facts_rank_above_opinions_and_duplicates_merge():
    out = newsdesk.arrange(
        [
            item("Apple-Aktie: Jetzt kaufen?", hours_ago=0.1),
            item("Apple meldet Rekordumsatz im Quartal", "Reuters", 3),
            item("Apple meldet im Quartal Rekordumsatz", "Cash", 2),
            item("Börse Zürich schließt fester nach Quartalszahlen", hours_ago=1),
            item("Apple: Quartalsergebnis veröffentlicht", "SEC", 4, official=True, topic="earnings"),
            item("Morgen erst", hours_ago=-5),
        ],
        AAPL,
    )
    assert [n.source for n in out[:2]] == ["SEC", "Reuters"] and len(out) == 4
    assert out[1].outlets == 2 and out[-1].topic == "opinion"
    assert all(n.topic_label and 0 <= n.importance <= 100 for n in out)
    assert next(n for n in out if "Zürich" in n.title).importance < newsdesk.IMPORTANT, "Apple kommt nicht vor"
    old, new = item("Apple meldet Quartalszahlen", hours_ago=24 * 9), item("Apple stellt neues Modell vor")
    assert newsdesk.arrange([old, new], AAPL)[0].title == new.title, "Alte Meldungen sinken ab"


# Nachgebildet nach https://data.sec.gov/submissions/CIK##########.json
FILINGS = [
    ("8-K", "2.02,9.01", 40, 0), ("4", "", 3, 0), ("4", "", 2, 0), ("10-Q", "", 39, 0), ("8-K", "5.02", 1, 0),
    ("8-K", "2.02,9.01", 131, 0), ("8-K", "2.02,9.01", 222, 0), ("8-K", "2.02,9.01", 313, 0), ("8-K", "2.02", 404, 0),
    ("S-8", "", 5, 0), ("8-K", "9.01", 6, 0),
]  # fmt: skip


def edgar(net, filings=FILINGS):
    now = datetime.now(UTC)
    rows = sorted(filings, key=lambda f: f[2])
    days = [(now - timedelta(days=d)) for _, _, d, _ in rows]
    recent = {
        "form": [f[0] for f in rows],
        "items": [f[1] for f in rows],
        "filingDate": [d.date().isoformat() for d in days],
        "reportDate": [d.date().isoformat() if f[0] != "4" else "" for f, d in zip(rows, days, strict=True)],
        "acceptanceDateTime": [d.strftime("%Y-%m-%dT%H:%M:%S.000Z") for d in days],
        "accessionNumber": [f"0000320193-26-{i:06}" for i in range(len(rows))],
        "primaryDocument": [f"doc{i}.htm" for i in range(len(rows))],
    }
    net.get("https://www.sec.gov/files/company_tickers.json").respond(
        json={"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
              "1": {"cik_str": 1000184, "ticker": "SAP", "title": "SAP SE"}}
    )  # fmt: skip
    return net.get(re.compile(r"https://data\.sec\.gov/submissions/CIK\d{10}\.json")).respond(
        json={"cik": "320193", "tickers": ["AAPL", "SAP"], "filings": {"recent": recent}}
    )


async def test_sec_filings_become_german_news(make, net):
    route = edgar(net)
    md = make(enable_sec=True)
    news = await md.news("AAPL")
    titles = [n.title for n in news]
    assert titles[0] == "Apple: Wechsel in Vorstand oder Verwaltungsrat"
    assert "Apple: Quartalsergebnis veröffentlicht" in titles and "Apple: Quartalsbericht eingereicht" in titles
    assert "Apple: 2 Insidermeldungen in den letzten 14 Tagen" in titles and len(news) == 4
    first = news[0]
    assert first.url.startswith("https://www.sec.gov/Archives/edgar/data/320193/000032019326") and first.official
    agent = route.calls[0].request.headers["user-agent"]
    assert "Atlas" in agent and "@" not in agent, "Ohne Eintrag in .env wird keine Adresse übertragen"
    assert (await md.news("SAP.DE")) and "CIK0001000184" in str(route.calls[-1].request.url)


async def test_report_date_is_an_estimate_from_last_year(make, net):
    edgar(net)
    e = await make(enable_sec=True).events("AAPL")
    today = datetime.now(UTC).date()
    assert e.last_report == today - timedelta(days=40)
    assert e.next_report == today + timedelta(days=364 - 313) and e.estimated and "geschätzt" in e.basis
    assert e.next_report.weekday() == (today - timedelta(days=313)).weekday()
    await get_cache().redis.flushdb()
    csv = f"symbol,name,reportDate,fiscalDateEnding,estimate,currency\nAAPL,Apple,{today + timedelta(days=48)},x,2.1,USD\n"
    csv += f"SAP,SAP SE,{today + timedelta(days=50)},x,2.0,USD\n"
    net.get("https://www.alphavantage.co/query").respond(text=csv)
    e = await make(enable_sec=True, alphavantage_api_key="k").events("AAPL")
    assert not e.estimated and e.next_report == today + timedelta(days=48) and e.last_report
    e = await make(alphavantage_api_key="k").events("SAP.DE")
    assert e.next_report == today + timedelta(days=50), "SAP ist auch in New York gelistet"


async def test_foreign_companies_and_changed_numbers(make, net):
    """Ausländische Firmen melden Quartale per 6-K, oft als mehrere Dokumente mit dem Quartalsende als Stichtag."""
    end = date(datetime.now(UTC).year - 1, 9, 30)
    filed = [end + timedelta(days=28)] * 2 + [end + timedelta(days=60)]
    recent = {
        "form": ["6-K"] * 3,
        "items": [""] * 3,
        "filingDate": [d.isoformat() for d in filed],
        "reportDate": [end.isoformat()] * 2 + [filed[2].isoformat()],
        "acceptanceDateTime": [f"{d}T10:00:00.000Z" for d in filed],
        "accessionNumber": [f"0001114448-26-{i:06}" for i in range(3)],
        "primaryDocument": ["a.htm"] * 3,
    }
    answer = {"cik": "1114448", "tickers": ["NVS"], "filings": {"recent": recent}}
    net.get("https://data.sec.gov/submissions/CIK0001114448.json").respond(json=answer)
    provider = next(p for p in make(enable_sec=True).providers if p.name == "sec")
    filings = await provider.filings(UNIVERSE["NVS"])
    assert [f.results for f in filings] == [True, True, False]
    net.get("https://data.sec.gov/submissions/CIK0002115436.json").respond(json=answer)
    with pytest.raises(DataUnavailable, match="anderen Nummer"):
        await provider.filings(UNIVERSE["XOM"])


def test_every_us_listed_stock_has_a_sec_number():
    missing = [
        i.symbol
        for i in UNIVERSE.values()
        if i.asset_class is AssetClass.STOCK
        and (t := sec.SecProvider.ticker(i))
        and t.replace(".", "-") not in sec.CIKS
    ]
    assert not missing and len(set(sec.CIKS.values())) == len(sec.CIKS)


@pytest.mark.parametrize(
    ("symbol", "title", "topic"),
    [
        ("NVS", "Novartis verfehlt mit Ianalumab primären Endpunkt in Phase-III-Studie", "trial"),
        ("UBS", "UBS Aktie: DiMuria übernimmt Leitung der neuen US-Ostdivision", "general"),
        ("UBS", "Handelsgericht Zürich fasst Anlegerklagen zu UBS/CS-Fusion zusammen", "legal"),
        ("SAP.DE", "SAP-Aktie unbeeindruckt: Übernahme von KI-Start-up Pigment angekündigt", "merger"),
        ("BTC-EUR", "Bitcoin Prognose: Das Rekordquartal hängt an 47.220 Dollar", "general"),
        ("AAPL", "Federal Reserve issues statement", "context"),
        ("AAPL", "Apple Overweight (JP Morgan Chase & Co.) 21.12.2026 | Analyse", "rating"),
        ("SIE.DE", "Siemens-Aktie: GD 200 nach oben gekreuzt im Siemens-Chart", "opinion"),
    ],
)
def test_real_headlines_get_the_right_topic(symbol, title, topic):
    item = headline(title, "Cash", published_at=datetime.now(UTC))
    assert newsdesk.rate(item, UNIVERSE[symbol]).topic == topic


def test_other_companies_and_automatic_pages_do_not_count():
    apple, siemens, ubs = (UNIVERSE[s] for s in ("AAPL", "SIE.DE", "UBS"))
    assert not newsdesk.mentions(apple, "Micron-Aktie steigt nach neuem Apple-Deal")
    assert not newsdesk.mentions(siemens, "Siemens Energy verdoppelt den Gewinn")
    other = headline("Micron-Aktie steigt nach neuem Apple-Deal", "Cash", published_at=datetime.now(UTC))
    assert newsdesk.rate(other, apple).topic_label == "Umfeld" and newsdesk.rate(other, apple).importance < 40
    assert not newsdesk.mentions(ubs, "VAT Group Aktie: UBS kappt das Kursziel auf 685 Franken")
    assert newsdesk.mentions(ubs, "UBS senkt Prognose") and newsdesk.mentions(siemens, "Siemens-Aktie: Mehr Dividende")
    now = datetime.now(UTC)
    pages = [
        "Apple Aktie News: Apple am Abend mit Kursplus",
        "Dow Jones 30 Industrial-Wert Apple-Aktie: So viel Gewinn hätte eine Investition abgeworfen",
        "APPLE AKTIE | APC | Aktienkurs | US0378331005 | News | 865985",
        "Consorsbank: Depot eröffnen und Apple-Aktie geschenkt bekommen",
    ]
    assert not newsdesk.arrange([headline(t, "x", published_at=now) for t in pages], apple)


def test_one_event_does_not_fill_the_whole_list():
    now = datetime.now(UTC)
    study = [
        "Novartis verfehlt Ziel in Studie zu Blutplättchen",
        "Rückschlag: Ianalumab-Studie von Novartis gescheitert",
        "Pharmakonzern Novartis meldet Phase-III Enttäuschung",
        "Novartis stoppt Phase 3 nach schlechten Daten",
    ]
    items = [headline(t, f"q{i}", published_at=now, symbols=["NVS"]) for i, t in enumerate(study)]
    items.append(headline("Novartis erhöht Dividende", "q9", published_at=now, symbols=["NVS"]))
    topics = [n.topic for n in newsdesk.arrange(items, UNIVERSE["NVS"])]
    assert topics[0] == "trial" and topics.index("dividend") <= 2 and len(topics) == 5


def test_estimate_skips_the_quarter_already_reported():
    reports = [date(2026, 10, 29), date(2026, 7, 30), date(2026, 4, 30), date(2026, 1, 29), date(2025, 10, 30)]
    assert sec.estimate("AAPL", reports, date(2026, 12, 22), "SEC").next_report == date(2027, 1, 28)
    early = sec.estimate("AAPL", [date(2026, 10, 20), *reports[1:]], date(2026, 10, 25), "SEC")
    assert early.next_report == date(2027, 1, 28), "Vorjahrestermin vom 30. Oktober ist mit dem 20. schon erledigt"


async def test_all_sources_are_merged_and_one_may_fail(make, net):
    filings = edgar(net)
    stamp = (datetime.now(UTC) - timedelta(hours=2)).strftime("%a, %d %b %Y %H:%M:%S GMT")
    google = net.get(url__startswith="https://news.example/q").respond(
        text=f"""<rss><channel><item><title>Apple hebt Prognose an - Cash</title><link>https://news.example/1</link>
        <pubDate>{stamp}</pubDate><description>&lt;a&gt;Apple&lt;/a&gt;</description>
        <source url="https://cash.ch">Cash</source></item></channel></rss>"""
    )
    net.get(url__startswith="https://nasdaq.example").respond(500)
    md = make(enable_sec=True, news_rss_feeds=FEEDS)
    news = await md.news("AAPL")
    assert (news[0].title, news[0].source, news[0].summary) == ("Apple hebt Prognose an", "Cash", None)
    assert news[0].topic == "guidance" and any(n.official for n in news)
    assert dict(google.calls[0].request.url.params)["q"] == '"Apple" Aktie'
    filings.respond(500)
    await get_cache().redis.delete("n:sec:AAPL", "sec:filings:320193")
    assert [n.source for n in await md.news("AAPL")] == ["Cash"], "Fällt die SEC aus, bleibt der Rest"
    calls = google.call_count
    await md.news("SAP.DE")
    assert google.call_count == calls + 1 and not any(
        "SAP" in str(c.request.url) for c in net.calls if "nasdaq" in str(c.request.url)
    )


# --- Bilanzzahlen -------------------------------------------------------------------


def fact(end: str, value: float, start: str | None = None, filed: str = "2026-11-01") -> dict:
    return {"end": end, "val": value, "filed": filed, **({"start": start} if start else {})}


def test_trailing_twelve_months_and_ratios():
    def flow(year, now, before, quarter, quarter_before):
        return {"units": {"USD": [
            fact("2025-12-31", year, "2025-01-01"), fact("2026-09-30", now, "2026-01-01"),
            fact("2025-09-30", before, "2025-01-01"), fact("2026-09-30", quarter, "2026-07-01"),
            fact("2025-09-30", quarter_before, "2025-07-01"),
        ]}}  # fmt: skip

    facts = {"us-gaap": {
        "Revenues": {"units": {"USD": [fact("2019-12-31", 1, "2019-01-01")]}},
        "RevenueFromContractWithCustomerExcludingAssessedTax": flow(1000, 900, 700, 330, 300),
        "NetIncomeLoss": flow(200, 180, 140, 66, 50),
        "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": [
            fact("2025-12-31", 10, "2025-01-01"), fact("2026-09-30", 120, "2026-07-01")]}},
        "StockholdersEquity": {"units": {"USD": [fact("2026-09-30", 500)]}},
        "Assets": {"units": {"USD": [fact("2026-09-30", 2000)]}},
    }}  # fmt: skip
    metrics, until = sec.summarize(facts)
    m = {x.key: x.value for x in metrics}
    assert until == date(2026, 9, 30) and m["revenue"] == 1200 and m["profit"] == 240
    assert m["growth"] == pytest.approx(0.1) and m["margin"] == pytest.approx(0.2) and m["equity"] == 0.25
    assert m["eps"] == pytest.approx(2), "Neueste Aktienzahl, auch nach einem Split 10:1"
    assert sec.summarize({}) == ([], None)


def test_quarterly_dividend_reported_as_yearly():
    """Visa meldet fürs ganze Jahr denselben Betrag wie für ein Quartal."""
    rows = [fact("2026-09-30", 0.67, "2025-10-01"), fact("2026-06-30", 0.67, "2026-04-01")]
    rows += [fact("2026-03-31", 0.67, "2026-01-01"), fact("2025-12-31", 0.67, "2025-10-01")]
    profit = {"units": {"USD": [fact("2026-09-30", 9, "2025-10-01")]}}
    facts = {"NetIncomeLoss": profit, "CommonStockDividendsPerShareDeclared": {"units": {"USD/shares": rows}}}
    assert {m.key: m.value for m in sec.summarize({"us-gaap": facts})[0]}["dividend"] == pytest.approx(2.68)
    rows[0]["val"] = 2.62
    assert {m.key: m.value for m in sec.summarize({"us-gaap": facts})[0]}["dividend"] == pytest.approx(2.62)


# --- Splits -------------------------------------------------------------------------


def test_split_ratios():
    assert splits.split_ratio(10.01) == 10 and splits.split_ratio(0.1) == pytest.approx(0.1)
    assert splits.split_ratio(1.0) is None and splits.split_ratio(1.02) is None and splits.split_ratio(9.8) is None
    assert [splits.label(f) for f in (10, 1.5, 0.1, 4 / 3, 0.05)] == ["10:1", "3:2", "1:10", "4:3", "1:20"]
    days = {str(i): 100.0 + i for i in range(6)}
    assert splits.compare(days, {k: v / 4 for k, v in days.items()}) == 4
    assert splits.compare(days, days) is None
    assert splits.compare(days, {k: v * 0.985 for k, v in days.items()}) is None, "Dividendenbereinigung ist kein Split"
    assert splits.compare(days, {**{k: v / 4 for k, v in days.items()}, "3": 90}) is None


async def _holding(user_email="a@b.ch", **kw) -> tuple:
    async with get_db().session() as s:
        user = User(email=user_email, password_hash="x")
        s.add(user)
        await s.flush()
        depot = Portfolio(user_id=user.id, name="Depot", kind="manual", base_currency="CHF")
        s.add(depot)
        await s.flush()
        position = Position(portfolio_id=depot.id, symbol="AAPL", quantity=Decimal(3), avg_price=Decimal(90),
                            avg_fx=Decimal("0.8"), **kw)  # fmt: skip
        s.add(position)
        await s.commit()
        return user.id, depot.id, position.id


async def test_split_adjusts_everything_once_and_no_stop_fires(make, net, monkeypatch):
    clock = Clock(monkeypatch, at("2026-12-21T16:00"))
    factor = [1.0]
    twelvedata(net, clock, lambda: factor[0])
    md, db, cache = make(twelvedata_api_key="k", enable_binance=False), get_db(), get_cache()
    user, depot, position = await _holding(stop_loss=Decimal(80), take_profit=Decimal(150),
                                           opened_at=clock.now - timedelta(days=9))  # fmt: skip
    async with db.session() as s:
        s.add(AlertRule(user_id=user, symbol="AAPL", kind="price_above", threshold=Decimal(120),
                        created_at=clock.now))  # fmt: skip
        s.add(Order(portfolio_id=depot, symbol="AAPL", side="buy", type="limit", quantity=Decimal(1),
                    limit_price=Decimal(70), status="open", created_at=clock.now))  # fmt: skip
        await s.commit()
    await md.quote("AAPL")
    await splits.check_splits(db, md, cache)
    async with db.session() as s:
        assert (await s.get(PriceAnchor, "AAPL")).closes and (await s.get(Position, position)).quantity == 3
    # Nächster Handelstag: 10:1, der Kurs steht bei einem Zehntel und damit unter dem alten Stop.
    clock.now, factor[0] = at("2026-12-22T14:35"), 10.0
    assert (await md.quote("AAPL")).price == 10
    async with db.session() as s:
        await check_manual_stops(s, md, cache)
        assert not list(await s.scalars(select(Notification))), "Der Sprung löst keinen Stop aus"
    for _ in range(2):
        await splits.check_splits(db, md, cache)
        clock.now += timedelta(minutes=20)
    async with db.session() as s:
        p = await s.get(Position, position)
        assert (p.quantity, p.avg_price, p.stop_loss, p.take_profit) == (30, 9, 8, 15)
        order, rule = await s.scalar(select(Order)), await s.scalar(select(AlertRule))
        assert (order.quantity, order.limit_price, rule.threshold) == (10, 7, 12)
        notes = list(await s.scalars(select(Notification)))
        assert [n.title for n in notes] == ["Aktiensplit 10:1 bei Apple"] and "30 Stück" in notes[0].body
        await check_manual_stops(s, md, cache)
        assert len(list(await s.scalars(select(Notification)))) == 1


# --- Hinweise und Überblick ---------------------------------------------------------


async def test_important_news_and_reports_are_announced_once(make, net):
    soon = [("8-K", "2.02", 88, 0), ("8-K", "2.02", 361, 0), ("8-K", "5.02", 0.2, 0), ("8-K", "7.01", 0.1, 0)]
    edgar(net, soon)
    await _holding()
    md, db, cache = make(enable_sec=True), get_db(), get_cache()
    for _ in range(2):
        await announce_news(db, md, cache)
    async with db.session() as s:
        notes = {n.kind: n for n in await s.scalars(select(Notification))}
        assert len(list(await s.scalars(select(Notification)))) == 2, "Eine Präsentation ist nicht wichtig genug"
    assert notes["news"].title == "Apple: Wechsel in Vorstand oder Verwaltungsrat" and notes["news"].url
    assert notes["earnings"].body.startswith("Voraussichtlich um ") and "Stop-Loss" in notes["earnings"].body


async def test_my_news_and_portfolio_currency(api):
    made = await api.post("/portfolios", json={"name": "Schweiz", "kind": "manual", "currency": "CHF", "cash": 1000})
    assert made.status_code == 201 and made.json()["currency"] == "CHF"
    body = {"symbol": "AAPL", "quantity": 2, "price": 100}
    view = (await api.post(f"/portfolios/{made.json()['id']}/positions", json=body)).json()
    rate = view["positions"][0]["fx"]
    assert (
        view["base_currency"] == "CHF"
        and 0.5 < rate < 1.2
        and view["positions"][0]["cost"] == pytest.approx(200 * rate)
    )
    eur = (
        await api.post(
            "/risk/calculate", json={"equity": 1000, "entry": 100, "stop": 90, "risk_pct": 1, "symbol": "AAPL"}
        )
    ).json()
    chf = (
        await api.post(
            "/risk/calculate",
            json={"equity": 1000, "entry": 100, "stop": 90, "risk_pct": 1, "symbol": "AAPL", "currency": "CHF"},
        )
    ).json()
    assert (eur["currency"], chf["currency"]) == ("EUR", "CHF") and eur["fx"] != chf["fx"]
    assert (await api.post("/portfolios", json={"name": "x", "kind": "manual", "currency": "XXX"})).status_code == 422
    mine = (await api.get("/news/mine")).json()
    assert mine["held"] == ["AAPL"] and "NVDA" in mine["watched"] and "EUR-USD" not in mine["watched"]
    assert all(n["is_demo"] for n in mine["items"]) and "AAPL" in mine["undated"]


def test_every_clock_module_is_patched():
    assert hours.datetime is datetime and bars.datetime is datetime
