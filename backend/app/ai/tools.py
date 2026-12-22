"""Werkzeuge, mit denen Claude eigene Daten nachschlägt. Alle nur lesend; keines kann handeln."""

import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from app.ai.reports import DataSource
from app.db import Database
from app.marketdata.hours import is_open
from app.marketdata.service import MarketData
from app.marketdata.types import DataError, Quality, Timeframe
from app.quant.risk import SizingInput, size_position
from app.services.portfolio import analytics, limits_for, load_portfolio, value_portfolio
from app.services.scanner import scan_symbol, technicals

TF = Literal["1m", "5m", "15m", "1h", "4h", "1d", "1w"]


class SymbolArgs(BaseModel):
    symbol: str = Field(description="Internes Symbol, z. B. AAPL, SAP.DE, BTC-EUR, EUR-USD")


class TechnicalArgs(SymbolArgs):
    timeframe: TF


class NewsArgs(BaseModel):
    symbol: str | None = Field(description="null für allgemeine Marktnachrichten")


class SizeArgs(SymbolArgs):
    direction: Literal["long", "short"]
    entry: float
    stop_loss: float
    take_profit: float | None


class NoArgs(BaseModel):
    pass


def rounded(value: Any) -> Any:
    """Sechs signifikante Stellen genügen und sparen Token."""
    if isinstance(value, float):
        return float(f"{value:.6g}")
    if isinstance(value, dict):
        return {k: rounded(v) for k, v in value.items()}
    if isinstance(value, list):
        return [rounded(v) for v in value]
    return value


class Toolbox:
    """Ein Exemplar je Analyse; merkt sich, welche Daten tatsächlich verwendet wurden."""

    def __init__(self, md: MarketData, db: Database, user_id: uuid.UUID, portfolio_id: uuid.UUID | None) -> None:
        self.md, self.db, self.user_id, self.portfolio_id = md, db, user_id, portfolio_id
        self.sources: dict[str, DataSource] = {}
        self.is_demo = False
        self.tools: dict[str, tuple[str, type[BaseModel], Callable[[Any], Awaitable[Any]]]] = {
            "get_quote": (
                "Aktueller Kurs mit Tagesveränderung, Handelsstatus, Quelle und Datenqualität.",
                SymbolArgs,
                self.quote,
            ),
            "get_technicals": (
                "Berechnete Indikatoren (EMA, RSI, MACD, Bollinger, ATR, VWAP), Trendbewertung, Unterstützungen/Widerstände, "
                "Fibonacci und die letzten 30 abgeschlossenen Kerzen einer Zeiteinheit.",
                TechnicalArgs,
                self.technicals,
            ),
            "get_signals": (
                "Aktive Scanner-Signale auf 1h, 4h und 1d inklusive historischer Trefferstatistik.",
                SymbolArgs,
                self.signals,
            ),
            "get_fundamentals": ("Bewertungs- und Bilanzkennzahlen. Nur für Aktien.", SymbolArgs, self.fundamentals),
            "get_news": ("Aktuelle Nachrichten zu einem Symbol oder zum Gesamtmarkt.", NewsArgs, self.news),
            "get_portfolio": (
                "Depot des Benutzers mit Positionen, Gewichten, Risikokennzahlen und Zielallokation.",
                NoArgs,
                self.portfolio,
            ),
            "calculate_position_size": (
                "Positionsgröße nach den Risikoregeln des Benutzers für ein konkretes Setup.",
                SizeArgs,
                self.size,
            ),
        }

    def definitions(self) -> list[dict[str, Any]]:
        from anthropic import transform_schema

        return [
            {"name": name, "description": text, "strict": True, "input_schema": transform_schema(args)}
            for name, (text, args, _) in self.tools.items()
        ]

    async def call(self, name: str, raw: Any) -> tuple[str, bool]:
        """Liefert (Inhalt, Fehler?). Datenfehler gehen als lesbarer Text an das Modell zurück."""
        if name not in self.tools:
            return f"Unbekanntes Werkzeug: {name}", True
        _, args, run = self.tools[name]
        try:
            return self.dump(await run(args.model_validate(raw))), False
        except ValidationError as err:
            return f"Ungültige Eingabe: {err.error_count()} Fehler – {err.errors()[0]['msg']}", True
        except (DataError, ValueError) as err:
            return f"Nicht verfügbar: {err}", True

    @staticmethod
    def dump(value: Any) -> str:
        return json.dumps(rounded(value), ensure_ascii=False, default=str, separators=(",", ":"))

    def _track(
        self, kind: str, label: str, as_of: datetime | None, quality: str | None = None, url: str | None = None
    ) -> None:
        self.sources[f"{kind}:{label}:{url}"] = DataSource(
            label=label, kind=kind, as_of=as_of, quality=quality, url=url
        )
        self.is_demo |= quality == Quality.DEMO.value

    async def quote(self, a: SymbolArgs) -> Any:
        inst, q = await self.md.instrument(a.symbol), await self.md.quote(a.symbol)
        self._track(f"Kurs {a.symbol}", q.source, q.as_of, q.quality.value)
        return {
            **q.model_dump(mode="json"),
            "name": inst.name,
            "asset_class": inst.asset_class,
            "sector": inst.sector,
            "market_open": is_open(inst),
        }

    async def technicals(self, a: TechnicalArgs) -> Any:
        t = await technicals(self.md, a.symbol, Timeframe(a.timeframe))
        s = t.series
        self._track(f"Kerzen {a.symbol} {a.timeframe}", s.source, s.as_of, s.quality.value)
        bars = [
            [datetime.fromtimestamp(x, UTC).strftime("%Y-%m-%d %H:%M"), o, h, lo, c, v]
            for x, o, h, lo, c, v in zip(
                s.time[-30:], s.open[-30:], s.high[-30:], s.low[-30:], s.close[-30:], s.volume[-30:], strict=True
            )
        ]
        fib = t.fib
        return {
            **t.summary(), "source": s.source, "quality": s.quality, "stale": s.stale, "has_ohlc": s.has_ohlc, "has_volume": s.has_volume,
            "fibonacci": {"direction": fib.direction, "levels": dict(fib.levels)} if fib else None,
            "candles_columns": ["time_utc", "open", "high", "low", "close", "volume"], "candles": bars,
        }  # fmt: skip

    async def signals(self, a: SymbolArgs) -> Any:
        found, errors = await scan_symbol(self.md, a.symbol, [Timeframe.H1, Timeframe.H4, Timeframe.D1])
        for s in found:
            self._track(f"Signale {a.symbol}", s.source, datetime.fromtimestamp(s.bar_time, UTC), s.data_quality.value)
        keep = {
            "timeframe",
            "kind",
            "label",
            "direction",
            "price",
            "reason",
            "stop_loss",
            "take_profit",
            "quality",
            "track_record",
        }
        return {"signals": [s.model_dump(mode="json", include=keep) for s in found], "unavailable": errors}

    async def fundamentals(self, a: SymbolArgs) -> Any:
        f = await self.md.fundamentals(a.symbol)
        self._track(f"Fundamentaldaten {a.symbol}", f.source, f.as_of)
        return f.model_dump(mode="json")

    async def news(self, a: NewsArgs) -> Any:
        items = [n for n in await self.md.news(a.symbol, 12) if not n.is_demo]
        if not items:
            raise DataError("Keine News-Quelle verbunden.")
        for n in items[:6]:
            self._track("News", f"{n.source}: {n.title}"[:140], n.published_at, url=n.url)
        return [n.model_dump(mode="json", include={"title", "summary", "source", "published_at", "url"}) for n in items]

    async def portfolio(self, _: NoArgs) -> Any:
        if self.portfolio_id is None:
            raise DataError("Kein Depot ausgewählt.")
        async with self.db.session() as session:
            row = await load_portfolio(session, self.user_id, self.portfolio_id)
            if row is None:
                raise DataError("Depot nicht gefunden.")
            view = await value_portfolio(self.md, session, row)
            limits, targets = await limits_for(session, self.user_id)
        stats = await analytics(self.md, view, targets)
        self._track("Depot", view.name, view.as_of, Quality.DEMO.value if view.is_demo else None)
        keep = {
            "symbol", "name", "asset_class", "sector", "currency", "value", "weight_pct", "pnl_pct", "stop_loss", "open_risk",
        }  # fmt: skip
        return {
            **view.model_dump(mode="json", exclude={"positions", "id"}),
            "positions": [p.model_dump(mode="json", include=keep) for p in view.positions],
            "analytics": stats.model_dump(mode="json", exclude={"risk": {"curve", "curve_time"}}),
            "limits": limits.model_dump(),
            "target_allocation_pct": targets,
        }

    async def size(self, a: SizeArgs) -> Any:
        if self.portfolio_id is None:
            raise DataError("Kein Depot ausgewählt.")
        inst = await self.md.instrument(a.symbol)
        async with self.db.session() as session:
            row = await load_portfolio(session, self.user_id, self.portfolio_id)
            if row is None:
                raise DataError("Depot nicht gefunden.")
            view = await value_portfolio(self.md, session, row)
            limits, _ = await limits_for(session, self.user_id)
        fx = await self.md.fx(inst.currency, view.base_currency)
        return size_position(
            SizingInput(
                direction=a.direction, equity=view.equity, cash=view.cash, entry=a.entry, stop=a.stop_loss, target=a.take_profit,
                risk_pct=limits.risk_per_trade_pct, fx=fx.rate, max_position_pct=limits.max_position_pct,
            )
        ).model_dump()  # fmt: skip
