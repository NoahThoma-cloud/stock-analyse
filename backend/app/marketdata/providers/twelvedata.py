"""Twelve Data – Aktien, ETFs, Forex, Krypto. Jedes Symbol kostet einen Credit."""

import re
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from app.cache import Cache
from app.marketdata.http import from_ts, get_json, num
from app.marketdata.types import (
    AssetClass,
    CandleSeries,
    Capability,
    Instrument,
    NotInPlan,
    Provider,
    ProviderError,
    Quality,
    Quote,
    RateLimited,
    Timeframe,
)

_INTERVAL = {
    Timeframe.M1: "1min",
    Timeframe.M5: "5min",
    Timeframe.M15: "15min",
    Timeframe.H1: "1h",
    Timeframe.H4: "4h",
    Timeframe.D1: "1day",
    Timeframe.W1: "1week",
}
_TYPES = {"common stock": AssetClass.STOCK, "etf": AssetClass.ETF, "american depositary receipt": AssetClass.STOCK}


def _paywalled(row: dict[str, Any]) -> bool:
    """„… is available starting with the Grow plan“ kommt je nach Endpunkt mit 403 oder 404."""
    text = str(row.get("message", "")).lower()
    return row.get("status") == "error" and row.get("code") != 429 and re.search(r"\bplans?\b", text) is not None


class TwelveDataProvider(Provider):
    name = "twelvedata"
    label = "Twelve Data"
    metered = True
    deep_history = True

    def __init__(
        self,
        client: httpx.AsyncClient,
        url: str,
        api_key: str,
        cache: Cache,
        per_minute: int,
        per_day: int,
        realtime: bool,
    ) -> None:
        self.client, self.url, self.cache = client, url, cache
        self.headers = {"Authorization": f"apikey {api_key}"}
        self.per_minute, self.per_day = per_minute, per_day
        self.quality = Quality.REALTIME if realtime else Quality.DELAYED
        self._denied: dict[str, float] = {}

    def supports(self, inst: Instrument, cap: Capability) -> bool:
        return inst.at(self.name) is not None and cap in (Capability.QUOTE, Capability.CANDLES)

    def denied(self, inst: Instrument) -> str | None:
        if time.monotonic() - self._denied.get(inst.symbol, -86400.0) < 86400:
            return f"{self.label}: {inst.symbol} ist in deinem Tarif nicht enthalten (gratis sind US-Börsen)."
        return None

    @property
    def can_search(self) -> bool:
        return True

    async def _get(self, path: str, params: dict[str, Any], cost: int) -> Any:
        if cost and not await self.cache.spend(self.name, cost, per_minute=self.per_minute, per_day=self.per_day):
            raise RateLimited(f"{self.label}: eigenes Abrufkontingent ausgeschöpft.")
        data = await get_json(
            self.client, self.label, f"{self.url}/{path}", errors_in_body=True, params=params, headers=self.headers
        )
        if isinstance(data, dict) and data.get("status") == "error":
            self._raise(data)
        return data

    def _raise(self, data: dict[str, Any]) -> None:
        if data.get("code") == 429:
            raise RateLimited(f"{self.label}: Abruflimit erreicht.")
        if _paywalled(data):
            raise NotInPlan(f"{self.label}: im eigenen Tarif nicht enthalten.")
        if data.get("code") in (401, 403):
            raise ProviderError(f"{self.label}: Schlüssel ungültig oder Zugriff gesperrt.")
        raise ProviderError(f"{self.label}: Symbol oder Zeitraum nicht verfügbar.")

    async def quotes(self, instruments: list[Instrument]) -> dict[str, Quote]:
        wanted = [i for i in instruments if self.denied(i) is None][: self.per_minute]
        if not wanted:
            return {}
        granted = await self.cache.take(self.name, len(wanted), per_minute=self.per_minute, per_day=self.per_day)
        if not granted:
            raise RateLimited(f"{self.label}: eigenes Abrufkontingent ausgeschöpft.")
        batch = wanted[:granted]
        codes = [i.at(self.name) or "" for i in batch]
        try:
            data = await self._get("quote", {"symbol": ",".join(codes)}, cost=0)
        except NotInPlan:
            self._denied.update({i.symbol: time.monotonic() for i in batch})
            return {}
        rows = {codes[0]: data} if len(batch) == 1 else data
        out = {}
        for inst, code in zip(batch, codes, strict=True):
            r = rows.get(code)
            if r and _paywalled(r):
                self._denied[inst.symbol] = time.monotonic()
            if not r or r.get("status") == "error" or num(r.get("close")) is None:
                continue
            out[inst.symbol] = Quote(
                symbol=inst.symbol,
                price=float(r["close"]),
                currency=r.get("currency") or inst.currency,
                change=num(r.get("change")),
                change_pct=num(r.get("percent_change")),
                open=num(r.get("open")),
                high=num(r.get("high")),
                low=num(r.get("low")),
                volume=num(r.get("volume")),
                volume_unit="Stück" if num(r.get("volume")) else None,
                as_of=from_ts(r.get("last_quote_at") or r.get("timestamp") or time.time()),
                source=self.label,
                quality=self.quality,
            )
        return out

    async def candles(self, inst: Instrument, timeframe: Timeframe, limit: int) -> CandleSeries:
        if reason := self.denied(inst):
            raise NotInPlan(reason)
        try:
            data = await self._get(
                "time_series",
                {
                    "symbol": inst.at(self.name),
                    "interval": _INTERVAL[timeframe],
                    "outputsize": min(limit, 5000),
                    "timezone": "UTC",
                    "order": "ASC",
                },
                cost=1,
            )
        except NotInPlan:
            self._denied[inst.symbol] = time.monotonic()
            raise NotInPlan(self.denied(inst)) from None
        rows = data.get("values") or []
        times = [int(datetime.fromisoformat(r["datetime"]).replace(tzinfo=UTC).timestamp()) for r in rows]
        volumes = [num(r.get("volume")) or 0.0 for r in rows]
        now = time.time()
        return CandleSeries(
            symbol=inst.symbol,
            timeframe=timeframe,
            currency=inst.currency,
            time=times,
            open=[float(r["open"]) for r in rows],
            high=[float(r["high"]) for r in rows],
            low=[float(r["low"]) for r in rows],
            close=[float(r["close"]) for r in rows],
            volume=volumes,
            has_volume=any(volumes),
            last_closed=not times or times[-1] + timeframe.seconds <= now,
            source=self.label,
            quality=self.quality,
            as_of=from_ts(min(times[-1] + timeframe.seconds, now) if times else now),
        )

    async def search(self, query: str) -> list[Instrument]:
        data = await self._get("symbol_search", {"symbol": query, "outputsize": 12}, cost=1)
        out = []
        for r in data.get("data") or []:
            cls = _TYPES.get((r.get("instrument_type") or "").lower())
            if cls is None or not r.get("currency"):
                continue
            us = r.get("country") == "United States"
            code = r["symbol"] if us else f"{r['symbol']}:{r['mic_code']}"
            out.append(
                Instrument(
                    symbol=r["symbol"] if us else f"{r['symbol']}.{r['mic_code']}",
                    name=r.get("instrument_name") or r["symbol"],
                    asset_class=cls,
                    currency=r["currency"],
                    exchange=r.get("exchange"),
                    provider_symbols={"twelvedata": code, **({"fmp": r["symbol"]} if us else {})},
                )
            )
        return out
