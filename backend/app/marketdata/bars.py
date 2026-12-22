"""Kerzen sparsam nutzen: höhere Zeiteinheiten selbst bilden und die laufende Kerze mit dem letzten Kurs fortschreiben."""

from datetime import UTC, datetime, timedelta

from app.marketdata.hours import bar_end, closed_since, exchange_of, is_open, session, traded_since
from app.marketdata.http import from_ts
from app.marketdata.types import AssetClass, CandleSeries, Instrument, Quote, Timeframe

FIELDS = ("time", "open", "high", "low", "close", "volume")
BUILT_FROM = {Timeframe.H4: Timeframe.H1, Timeframe.W1: Timeframe.D1}
DEEP_BARS = {Timeframe.H1: 2800, Timeframe.D1: 3500}
"""Bei Anbietern, die je Abruf und nicht je Kerze zählen: genug für die daraus gebildeten Zeiteinheiten."""
ROUND_THE_CLOCK = (AssetClass.CRYPTO, AssetClass.FOREX)


def tail(series: CandleSeries, limit: int) -> CandleSeries:
    if len(series.time) <= limit:
        return series
    return series.model_copy(update={k: getattr(series, k)[-limit:] for k in FIELDS})


def _bucket(inst: Instrument, t: int, target: Timeframe) -> int:
    if target is Timeframe.W1:
        day = t // 86400 * 86400
        return day - from_ts(day).weekday() * 86400
    if inst.asset_class not in ROUND_THE_CLOCK:
        exchange = exchange_of(inst)
        if hours := session(exchange, from_ts(t).astimezone(exchange.zone).date()):
            start = int(hours[0].timestamp())
            return start + (t - start) // target.seconds * target.seconds
    return t // target.seconds * target.seconds


def combine(inst: Instrument, series: CandleSeries, target: Timeframe) -> CandleSeries:
    """Fasst Stunden zu vier Stunden (ab Börsenöffnung) oder Tage zu Wochen zusammen."""
    rows: list[list[float]] = []
    for t, o, h, low, c, v in zip(*(getattr(series, k) for k in FIELDS), strict=True):
        start = _bucket(inst, t, target)
        if rows and rows[-1][0] == start:
            last = rows[-1]
            last[2], last[3], last[4], last[5] = max(last[2], h), min(last[3], low), c, last[5] + v
        else:
            rows.append([start, o, h, low, c, v])
    if len(rows) > 1:
        rows = rows[1:]  # Der erste Abschnitt kann unvollständig sein.
    columns = {k: [r[i] for r in rows] for i, k in enumerate(FIELDS)}
    columns["time"] = [int(t) for t in columns["time"]]
    return series.model_copy(update={**columns, "timeframe": target})


def current(inst: Instrument, series: CandleSeries, fetched: datetime, ttl: float, now: datetime | None = None) -> bool:
    """Reicht der gespeicherte Stand noch? Neu geladen wird erst, wenn eine Kerze fertig geworden sein kann."""
    now = now or datetime.now(UTC)
    age = (now - fetched).total_seconds()
    if age < ttl:
        return True
    if series.timeframe is Timeframe.W1:
        return age < 3 * 86400 or not closed_since(inst, fetched, now)
    if series.timeframe is Timeframe.D1:
        return not closed_since(inst, fetched, now)
    if not traded_since(inst, fetched, now):
        return True
    if inst.asset_class is AssetClass.FOREX and not is_open(inst, now):
        return age < 12 * 3600
    return now < bar_end(inst, series.timeframe, series.time[-1]) + timedelta(seconds=20)


def extend(inst: Instrument, series: CandleSeries, quote: Quote) -> CandleSeries:
    """Schreibt die laufende Kerze fort oder beginnt die Tages- bzw. Wochenkerze von heute."""
    last, tf, stamp = series.time[-1], series.timeframe, int(quote.as_of.timestamp())
    if tf.intraday:
        if not last <= stamp < last + tf.seconds:
            return series
        start, high, low = last, quote.price, quote.price
    else:
        day = (
            quote.as_of.date()
            if inst.asset_class in ROUND_THE_CLOCK
            else quote.as_of.astimezone(exchange_of(inst).zone).date()
        )
        midnight = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())
        start = _bucket(inst, midnight, tf) if tf is Timeframe.W1 else midnight
        high, low = max(quote.high or quote.price, quote.price), min(quote.low or quote.price, quote.price)
    if start < last:
        return series
    columns = {k: list(getattr(series, k)) for k in FIELDS}
    if start == last:
        columns["high"][-1] = max(columns["high"][-1], high)
        columns["low"][-1] = min(columns["low"][-1], low)
        columns["close"][-1] = quote.price
    else:
        for k, value in zip(FIELDS, (start, quote.open or quote.price, high, low, quote.price, 0.0), strict=True):
            columns[k].append(value)
    if tf is Timeframe.D1 and quote.volume:
        columns["volume"][-1] = quote.volume
    return series.model_copy(update={**columns, "as_of": quote.as_of})
