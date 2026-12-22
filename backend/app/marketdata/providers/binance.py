"""Binance Public Market Data – Echtzeit, ohne API-Schlüssel."""

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
import websockets

from app.marketdata.http import from_ts, get_json
from app.marketdata.types import CandleSeries, Capability, Instrument, Provider, Quality, Quote, Timeframe


class BinanceProvider(Provider):
    name = "binance"
    label = "Binance"

    def __init__(self, client: httpx.AsyncClient, rest_url: str, ws_url: str) -> None:
        self.client, self.rest_url, self.ws_url = client, rest_url, ws_url

    def supports(self, inst: Instrument, cap: Capability) -> bool:
        return inst.at(self.name) is not None and cap in (Capability.QUOTE, Capability.CANDLES)

    async def quotes(self, instruments: list[Instrument]) -> dict[str, Quote]:
        by_code = {i.at(self.name): i for i in instruments}
        rows = await get_json(
            self.client,
            self.label,
            f"{self.rest_url}/api/v3/ticker/24hr",
            params={"symbols": json.dumps(list(by_code), separators=(",", ":"))},
        )
        return {
            by_code[r["symbol"]].symbol: self._quote(by_code[r["symbol"]], r) for r in rows if r["symbol"] in by_code
        }

    def _quote(self, inst: Instrument, r: dict[str, Any]) -> Quote:
        return Quote(
            symbol=inst.symbol,
            price=float(r["lastPrice"]),
            currency=inst.currency,
            change=float(r["priceChange"]),
            change_pct=float(r["priceChangePercent"]),
            change_basis="24h",
            open=float(r["openPrice"]),
            high=float(r["highPrice"]),
            low=float(r["lowPrice"]),
            volume=float(r["volume"]),
            volume_unit=inst.symbol.split("-")[0],
            as_of=from_ts(r["closeTime"] / 1000),
            source=self.label,
            quality=Quality.REALTIME,
        )

    async def candles(self, inst: Instrument, timeframe: Timeframe, limit: int) -> CandleSeries:
        rows = await get_json(
            self.client,
            self.label,
            f"{self.rest_url}/api/v3/klines",
            params={"symbol": inst.at(self.name), "interval": timeframe.value, "limit": min(limit, 1000)},
        )
        now_ms = time.time() * 1000
        last_closed = not rows or rows[-1][6] < now_ms
        return CandleSeries(
            symbol=inst.symbol,
            timeframe=timeframe,
            currency=inst.currency,
            time=[int(r[0] // 1000) for r in rows],
            open=[float(r[1]) for r in rows],
            high=[float(r[2]) for r in rows],
            low=[float(r[3]) for r in rows],
            close=[float(r[4]) for r in rows],
            volume=[float(r[5]) for r in rows],
            last_closed=last_closed,
            source=self.label,
            quality=Quality.REALTIME,
            as_of=from_ts(min(rows[-1][6], now_ms) / 1000 if rows else now_ms / 1000),
        )

    async def stream(self, instruments: list[Instrument]) -> AsyncIterator[Quote]:
        """Rollierender 24h-Ticker per WebSocket. Endet bei Verbindungsabbruch mit einer Exception."""
        by_code = {i.at(self.name): i for i in instruments}
        names = "/".join(f"{code.lower()}@ticker" for code in by_code if code)
        async with websockets.connect(f"{self.ws_url}/stream?streams={names}", ping_interval=20) as ws:
            async for raw in ws:
                d = json.loads(raw).get("data", {})
                inst = by_code.get(d.get("s"))
                if inst is None:
                    continue
                yield self._quote(
                    inst,
                    {
                        "lastPrice": d["c"],
                        "priceChange": d["p"],
                        "priceChangePercent": d["P"],
                        "openPrice": d["o"],
                        "highPrice": d["h"],
                        "lowPrice": d["l"],
                        "volume": d["v"],
                        "closeTime": d["E"],
                    },
                )
