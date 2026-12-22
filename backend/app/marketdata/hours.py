"""Reguläre Handelszeiten. Feiertage sind nicht hinterlegt – an ihnen gilt der letzte Kurs weiter."""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.marketdata.types import AssetClass, Instrument, Quality, Quote

_NEW_YORK = (ZoneInfo("America/New_York"), time(9, 30), time(16, 0))
_XETRA = (ZoneInfo("Europe/Berlin"), time(9, 0), time(17, 30))


def is_open(inst: Instrument, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    if inst.asset_class is AssetClass.CRYPTO:
        return True
    if inst.asset_class is AssetClass.FOREX:
        # Sonntag 17:00 bis Freitag 17:00 New Yorker Zeit.
        ny = now.astimezone(_NEW_YORK[0])
        minutes = ny.weekday() * 1440 + ny.hour * 60 + ny.minute
        return not (4 * 1440 + 1020 <= minutes < 6 * 1440 + 1020)
    zone, start, end = _NEW_YORK if inst.currency == "USD" else _XETRA
    local = now.astimezone(zone)
    return local.weekday() < 5 and start <= local.time() < end


def tradable(inst: Instrument, quote: Quote) -> bool:
    """Darf eine simulierte Order jetzt zu diesem Kurs ausgeführt werden?"""
    if quote.stale or quote.quality is Quality.EOD or not is_open(inst):
        return False
    return datetime.now(UTC) - quote.as_of < timedelta(minutes=30)
