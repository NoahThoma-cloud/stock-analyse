"""CoinGecko – Reserve für Krypto. Aggregierte Kurse, OHLC nur in festen Rastern und ohne Volumen."""

import time

import httpx

from app.marketdata.http import from_ts, get_json, num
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

# CoinGecko bestimmt die Kerzengröße über den Zeitraum: 1 Tag → 30 min, 7–30 Tage → 4 h, darüber → 4 Tage.
_DAYS = {Timeframe.H4: 30}


class CoinGeckoProvider(Provider):
    name = "coingecko"
    label = "CoinGecko"

    def __init__(self, client: httpx.AsyncClient, url: str, api_key: str | None) -> None:
        self.client, self.url = client, url
        self.headers = {"x-cg-demo-api-key": api_key} if api_key else {}

    def supports(self, inst: Instrument, cap: Capability) -> bool:
        return inst.at(self.name) is not None and cap in (Capability.QUOTE, Capability.CANDLES)

    async def quotes(self, instruments: list[Instrument]) -> dict[str, Quote]:
        data = await get_json(
            self.client,
            self.label,
            f"{self.url}/simple/price",
            headers=self.headers,
            params={
                "ids": ",".join(i.at(self.name) or "" for i in instruments),
                "vs_currencies": "eur",
                "include_24hr_vol": "true",
                "include_24hr_change": "true",
                "include_last_updated_at": "true",
            },
        )
        out = {}
        for inst in instruments:
            row = data.get(inst.at(self.name)) or {}
            price, pct = num(row.get("eur")), num(row.get("eur_24h_change"))
            if price is None:
                continue
            out[inst.symbol] = Quote(
                symbol=inst.symbol,
                price=price,
                currency="EUR",
                change=price - price / (1 + pct / 100) if pct is not None else None,
                change_pct=pct,
                change_basis="24h",
                volume=num(row.get("eur_24h_vol")),
                volume_unit="EUR",
                as_of=from_ts(row.get("last_updated_at") or time.time()),
                source=self.label,
                quality=Quality.DELAYED,
            )
        return out

    async def candles(self, inst: Instrument, timeframe: Timeframe, limit: int) -> CandleSeries:
        if timeframe not in _DAYS:
            raise ProviderError(f"{self.label} bietet keine {timeframe.value}-Kerzen.")
        rows = await get_json(
            self.client,
            self.label,
            f"{self.url}/coins/{inst.at(self.name)}/ohlc",
            headers=self.headers,
            params={"vs_currency": "eur", "days": _DAYS[timeframe]},
        )
        # CoinGecko stempelt das Kerzenende; intern gilt überall der Kerzenbeginn.
        rows = rows[-limit:]
        return CandleSeries(
            symbol=inst.symbol,
            timeframe=timeframe,
            currency="EUR",
            time=[int(r[0] // 1000) - timeframe.seconds for r in rows],
            open=[float(r[1]) for r in rows],
            high=[float(r[2]) for r in rows],
            low=[float(r[3]) for r in rows],
            close=[float(r[4]) for r in rows],
            volume=[0.0] * len(rows),
            has_volume=False,
            source=self.label,
            quality=Quality.DELAYED,
            last_closed=not rows or rows[-1][0] / 1000 <= time.time(),
            as_of=from_ts(rows[-1][0] / 1000 if rows else time.time()),
        )
