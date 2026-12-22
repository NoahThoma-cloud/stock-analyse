"""Frankfurter – EZB-Referenzkurse. Ein Wert pro Bankarbeitstag, kein OHLC, kein Volumen, kein Intraday."""

import time
from datetime import UTC, date, datetime, timedelta

import httpx

from app.marketdata.http import get_json
from app.marketdata.types import (
    CandleSeries,
    Capability,
    Instrument,
    Provider,
    ProviderError,
    Quality,
    Quote,
    Timeframe,
)


def _fixing_time(day: str) -> datetime:
    # Die EZB veröffentlicht gegen 16:00 MEZ; 15:00 UTC liegt sicher nach dem Fixing.
    return datetime.combine(date.fromisoformat(day), datetime.min.time(), UTC) + timedelta(hours=15)


class FrankfurterProvider(Provider):
    name = "frankfurter"
    label = "EZB (Frankfurter)"

    def __init__(self, client: httpx.AsyncClient, url: str) -> None:
        self.client, self.url = client, url

    def supports(self, inst: Instrument, cap: Capability) -> bool:
        return inst.at(self.name) is not None and cap in (Capability.QUOTE, Capability.CANDLES)

    async def _series(self, inst: Instrument, days: int) -> list[tuple[str, float]]:
        base, quote = (inst.at(self.name) or "/").split("/")
        start = (datetime.now(UTC) - timedelta(days=days)).date().isoformat()
        data = await get_json(self.client, self.label, f"{self.url}/{start}..", params={"base": base, "symbols": quote})
        rates = data.get("rates") or {}
        return [(day, float(rates[day][quote])) for day in sorted(rates) if quote in rates[day]]

    async def quotes(self, instruments: list[Instrument]) -> dict[str, Quote]:
        out = {}
        for inst in instruments:
            rows = await self._series(inst, 12)
            if not rows:
                continue
            price = rows[-1][1]
            prev = rows[-2][1] if len(rows) > 1 else None
            out[inst.symbol] = Quote(
                symbol=inst.symbol,
                price=price,
                currency=inst.currency,
                change=price - prev if prev else None,
                change_pct=(price / prev - 1) * 100 if prev else None,
                as_of=_fixing_time(rows[-1][0]),
                source=self.label,
                quality=Quality.EOD,
            )
        return out

    async def candles(self, inst: Instrument, timeframe: Timeframe, limit: int) -> CandleSeries:
        if timeframe.intraday:
            raise ProviderError("Die EZB veröffentlicht nur Tageskurse. Für Intraday-FX wird Twelve Data benötigt.")
        weekly = timeframe is Timeframe.W1
        rows = await self._series(inst, min(limit * (7 if weekly else 2), 9000))
        points: dict[int, float] = {}
        for day, rate in rows:
            d = date.fromisoformat(day)
            if weekly:
                d -= timedelta(days=d.weekday())
            points[int(datetime.combine(d, datetime.min.time(), UTC).timestamp())] = rate
        times = sorted(points)[-limit:]
        closes = [points[t] for t in times]
        return CandleSeries(
            symbol=inst.symbol,
            timeframe=timeframe,
            currency=inst.currency,
            time=times,
            open=closes,
            high=closes,
            low=closes,
            close=closes,
            volume=[0.0] * len(times),
            has_ohlc=False,
            has_volume=False,
            source=self.label,
            quality=Quality.EOD,
            last_closed=not weekly or not times or times[-1] + timeframe.seconds <= time.time(),
            as_of=_fixing_time(rows[-1][0]) if rows else datetime.now(UTC),
        )
