"""Reguläre Handelszeiten mit Feiertagen und verkürzten Tagen der Börsen in den USA, Deutschland, der Schweiz und London."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

from app.marketdata.types import AssetClass, Instrument, Quality, Quote, Timeframe


@dataclass(frozen=True)
class Exchange:
    code: str
    zone: ZoneInfo
    opens: time
    closes: time


NEW_YORK = Exchange("NYSE", ZoneInfo("America/New_York"), time(9, 30), time(16, 0))
XETRA = Exchange("XETRA", ZoneInfo("Europe/Berlin"), time(9, 0), time(17, 30))
SIX = Exchange("SIX", ZoneInfo("Europe/Zurich"), time(9, 0), time(17, 30))
LONDON = Exchange("LSE", ZoneInfo("Europe/London"), time(8, 0), time(16, 30))
SETTLE = timedelta(minutes=20)
"""So lange nach Börsenschluss können verzögerte Kurse noch nachlaufen."""


def exchange_of(inst: Instrument) -> Exchange:
    return {"USD": NEW_YORK, "CHF": SIX, "GBP": LONDON, "GBp": LONDON, "GBX": LONDON}.get(inst.currency, XETRA)


def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    x = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * x) // 451
    month, day = divmod(h + x - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _nth(year: int, month: int, weekday: int, n: int) -> date:
    """n-ter Wochentag eines Monats; n = -1 ist der letzte."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    last = date(year, month + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _observed(day: date) -> date:
    """US-Regel: Samstag wird am Freitag, Sonntag am Montag nachgeholt."""
    return day + timedelta(days={5: -1, 6: 1}.get(day.weekday(), 0))


@lru_cache(maxsize=64)
def holidays(code: str, year: int) -> frozenset[date]:
    easter = _easter(year)
    good_friday, easter_monday = easter - timedelta(days=2), easter + timedelta(days=1)
    if code == "NYSE":
        new_year = date(year, 1, 1)
        fixed = [_observed(date(year, m, d)) for m, d in ((6, 19), (7, 4), (12, 25))]
        # Fällt Neujahr auf einen Samstag, bleibt die Börse am Freitag davor geöffnet.
        first = [] if new_year.weekday() == 5 else [_observed(new_year)]
        floating = [_nth(year, 1, 0, 3), _nth(year, 2, 0, 3), good_friday, _nth(year, 5, 0, -1), _nth(year, 9, 0, 1)]
        return frozenset([*first, *fixed, *floating, _nth(year, 11, 3, 4)])
    if code == "LSE":
        christmas = date(year, 12, 25)
        # Weihnachten am Wochenende: Ersatztage sind die nächsten freien Werktage.
        rest = {5: [27, 28], 6: [26, 27], 4: [25, 28]}.get(christmas.weekday(), [25, 26])
        start = date(year, 1, 1)
        start += timedelta(days={5: 2, 6: 1}.get(start.weekday(), 0))
        bank = [_nth(year, 5, 0, 1), _nth(year, 5, 0, -1), _nth(year, 8, 0, -1)]
        return frozenset([start, good_friday, easter_monday, *bank, *(date(year, 12, d) for d in rest)])
    fixed_days = [(1, 1), (5, 1), (12, 24), (12, 25), (12, 26), (12, 31)]
    extra: list[date] = []
    if code == "SIX":
        fixed_days += [(1, 2), (8, 1)]
        extra = [easter + timedelta(days=39), easter + timedelta(days=50)]
    return frozenset([*(date(year, m, d) for m, d in fixed_days), good_friday, easter_monday, *extra])


def _early_close(code: str, day: date) -> time | None:
    if code == "NYSE":
        thanksgiving = _nth(day.year, 11, 3, 4)
        if day in (thanksgiving + timedelta(days=1), date(day.year, 7, 3), date(day.year, 12, 24)):
            return time(13, 0)
    if code == "LSE" and (day.month, day.day) in ((12, 24), (12, 31)):
        return time(12, 30)
    return None


def session(exchange: Exchange, day: date) -> tuple[datetime, datetime] | None:
    """Öffnung und Schluss eines Tages oder None, wenn nicht gehandelt wird."""
    if day.weekday() >= 5 or day in holidays(exchange.code, day.year):
        return None
    closes = _early_close(exchange.code, day) or exchange.closes
    return datetime.combine(day, exchange.opens, exchange.zone), datetime.combine(day, closes, exchange.zone)


def is_open(inst: Instrument, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    if inst.asset_class is AssetClass.CRYPTO:
        return True
    if inst.asset_class is AssetClass.FOREX:
        # Sonntag 17:00 bis Freitag 17:00 New Yorker Zeit.
        ny = now.astimezone(NEW_YORK.zone)
        minutes = ny.weekday() * 1440 + ny.hour * 60 + ny.minute
        return not (4 * 1440 + 1020 <= minutes < 6 * 1440 + 1020)
    exchange = exchange_of(inst)
    hours = session(exchange, now.astimezone(exchange.zone).date())
    return hours is not None and hours[0] <= now < hours[1]


def traded_since(inst: Instrument, since: datetime, now: datetime | None = None) -> bool:
    """Kann sich der Kurs seit `since` geändert haben? Spart Abrufe nachts, am Wochenende und an Feiertagen."""
    now = now or datetime.now(UTC)
    if inst.asset_class in (AssetClass.CRYPTO, AssetClass.FOREX):
        return True
    exchange = exchange_of(inst)
    day, last = since.astimezone(exchange.zone).date(), now.astimezone(exchange.zone).date()
    if (last - day).days > 10:
        return True
    while day <= last:
        hours = session(exchange, day)
        if hours and hours[0] < now and hours[1] + SETTLE > since:
            return True
        day += timedelta(days=1)
    return False


def closed_since(inst: Instrument, since: datetime, now: datetime | None = None) -> bool:
    """Ist seit `since` ein Handelstag zu Ende gegangen? Erst dann gibt es einen neuen Schlusskurs."""
    now = now or datetime.now(UTC)
    if inst.asset_class in (AssetClass.CRYPTO, AssetClass.FOREX):
        return since.date() < now.date()
    exchange = exchange_of(inst)
    day, last = since.astimezone(exchange.zone).date(), now.astimezone(exchange.zone).date()
    if (last - day).days > 10:
        return True
    while day <= last:
        hours = session(exchange, day)
        if hours and since < hours[1] + SETTLE <= now:
            return True
        day += timedelta(days=1)
    return False


def last_open(inst: Instrument, now: datetime | None = None) -> datetime:
    """Beginn des laufenden oder zuletzt begonnenen Handelstags."""
    now = now or datetime.now(UTC)
    if inst.asset_class in (AssetClass.CRYPTO, AssetClass.FOREX):
        return now - timedelta(days=1)
    exchange = exchange_of(inst)
    day = now.astimezone(exchange.zone).date()
    for back in range(12):
        hours = session(exchange, day - timedelta(days=back))
        if hours and hours[0] <= now:
            return hours[0]
    return now - timedelta(days=12)


def seconds_to_close(inst: Instrument, now: datetime | None = None) -> float:
    """Restliche Handelszeit heute; 0 bei geschlossenem Markt."""
    now = now or datetime.now(UTC)
    if inst.asset_class in (AssetClass.CRYPTO, AssetClass.FOREX):
        return 86400.0 - now.timestamp() % 86400
    exchange = exchange_of(inst)
    hours = session(exchange, now.astimezone(exchange.zone).date())
    return (hours[1] - now).total_seconds() if hours and hours[0] <= now < hours[1] else 0.0


def bar_end(inst: Instrument, timeframe: Timeframe, start: int) -> datetime:
    """Zeitpunkt, ab dem eine Kerze endgültig ist. Tageskerzen enden mit dem Börsenschluss, nicht um Mitternacht UTC."""
    begin = datetime.fromtimestamp(start, UTC)
    end = begin + timedelta(seconds=timeframe.seconds)
    if inst.asset_class in (AssetClass.CRYPTO, AssetClass.FOREX):
        return end
    exchange = exchange_of(inst)
    if timeframe.intraday:
        hours = session(exchange, begin.astimezone(exchange.zone).date())
        return min(end, hours[1]) if hours else end
    days = [begin.date()] if timeframe is Timeframe.D1 else [begin.date() + timedelta(days=n) for n in range(4, -1, -1)]
    for day in days:
        if hours := session(exchange, day):
            return hours[1] + SETTLE
    return end


def tradable(inst: Instrument, quote: Quote) -> bool:
    """Darf eine simulierte Order jetzt zu diesem Kurs ausgeführt werden?"""
    if quote.stale or quote.quality is Quality.EOD or not is_open(inst):
        return False
    return datetime.now(UTC) - quote.as_of < timedelta(minutes=30)
