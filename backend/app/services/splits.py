"""Aktiensplits erkennen und Bestände anpassen – ohne kostenpflichtige Datenquelle.

Anbieter rechnen alte Kurse nach einem Split um. Atlas merkt sich die letzten Schlusskurse. Nennt der Anbieter für
dieselben Tage plötzlich Kurse, die alle um denselben üblichen Faktor abweichen, war es ein Split.
"""

import statistics
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import CompoundSelect, delete, select, union
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import Cache
from app.db import Database
from app.logging import log
from app.marketdata.hours import exchange_of, session
from app.marketdata.service import MarketData
from app.marketdata.types import AssetClass, CandleSeries, DataError, Instrument, Quality, Quote, Timeframe
from app.models import AlertRule, Order, Portfolio, Position, PriceAnchor, Signal, StockSplit
from app.quant.text import price as price_text
from app.quant.text import units
from app.services.notify import notify

RATIOS = [2, 3, 4, 5, 6, 7, 8, 10, 12, 15, 16, 20, 25, 30, 40, 50, 100, 1.5, 1.25, 4 / 3, 5 / 3]
KEEP_DAYS = 8


def split_ratio(value: float, tolerance: float = 0.004) -> float | None:
    """Üblicher Splitfaktor nahe `value` oder None. Zusammenlegungen haben Faktoren unter 1."""
    for ratio in RATIOS:
        for candidate in (ratio, 1 / ratio):
            if abs(value / candidate - 1) <= tolerance:
                return float(candidate)
    return None


def compare(before: dict[str, float], after: dict[str, float]) -> float | None:
    """Splitfaktor aus denselben Tagen in zwei Ständen. Mindestens drei Tage müssen genau übereinstimmen."""
    shared = [before[d] / after[d] for d in before if after.get(d)]
    if len(shared) < 3:
        return None
    middle = statistics.median(shared)
    if any(abs(r / middle - 1) > 0.004 for r in shared):
        return None
    return split_ratio(middle)


def label(factor: float) -> str:
    """10 → „10:1“, 0,1 → „1:10“, 1,5 → „3:2“."""
    for low in range(1, 5):
        if abs(factor * low - round(factor * low)) < 1e-6 and round(factor * low) >= 1:
            return f"{round(factor * low)}:{low}"
    return f"1:{units(1 / factor)}"


def _closes(series: CandleSeries) -> dict[str, float]:
    done = series.closed()
    return {str(t): c for t, c in list(zip(done.time, done.close, strict=True))[-KEEP_DAYS:]}


def _next_open(inst: Instrument, checked: datetime) -> datetime:
    """Erste Eröffnung nach der letzten Prüfung ohne Befund. Splits gelten immer ab Handelsbeginn."""
    exchange = exchange_of(inst)
    day = checked.astimezone(exchange.zone).date()
    for n in range(12):
        if (hours := session(exchange, day + timedelta(days=n))) and hours[0] > checked:
            return hours[0].astimezone(UTC)
    return checked


async def suspicious(session_: AsyncSession, inst: Instrument, quote: Quote) -> bool:
    """Kurssprung in Höhe eines üblichen Splits gegenüber dem letzten bekannten Schlusskurs.

    Bis Atlas ihn geprüft hat, darf er keinen Stop auslösen: Nach einem Split 10:1 fällt der Kurs um 90 %,
    ohne dass die Position an Wert verliert.
    """
    if inst.asset_class not in (AssetClass.STOCK, AssetClass.ETF) or quote.quality is Quality.DEMO:
        return False
    anchor = await session_.get(PriceAnchor, inst.symbol)
    if anchor is None or anchor.source != quote.source or not anchor.closes:
        return False
    if datetime.now(UTC) - anchor.updated_at > timedelta(days=5):
        return False
    last = float(anchor.closes[max(anchor.closes, key=int)])
    ratio = last / quote.price
    return not 0.7 < ratio < 1.4 and split_ratio(ratio, 0.05) is not None


async def watched_stocks(db_session: AsyncSession) -> list[str]:
    """Werte, bei denen ein unbemerkter Split Schaden anrichtet: Bestände, offene Orders und Kursalarme."""
    query: CompoundSelect[tuple[str]] = union(
        select(Position.symbol),
        select(Order.symbol).where(Order.status.in_(("open", "pending_confirmation"))),
        select(AlertRule.symbol).where(AlertRule.active, AlertRule.symbol.is_not(None)),
    )
    return sorted(await db_session.scalars(query))


async def check_splits(db: Database, md: MarketData, cache: Cache) -> None:
    async with db.session() as db_session:
        symbols = await watched_stocks(db_session)
    for symbol in symbols:
        try:
            inst = await md.instrument(symbol)
            if inst.asset_class not in (AssetClass.STOCK, AssetClass.ETF) or md.uses_demo(inst):
                continue
            async with db.session() as db_session:
                quote = (await md.quotes([symbol]))[0].get(symbol)
                jump = quote is not None and await suspicious(db_session, inst, quote)
            if jump:
                await md.forget(symbol)  # Umgerechnete Tageskurse sofort holen, nicht erst nach Börsenschluss
            series = await md.candles(symbol, Timeframe.D1, 60)
        except DataError:
            continue
        if series.stale or series.quality is Quality.DEMO:
            continue
        async with db.session() as db_session:
            await apply_series(db_session, md, cache, inst, series, jump)
            await db_session.commit()


async def apply_series(
    db_session: AsyncSession, md: MarketData, cache: Cache, inst: Instrument, series: CandleSeries, jump: bool = False
) -> float | None:
    """Vergleicht mit dem gemerkten Stand, bucht einen Split und merkt sich den neuen Stand.

    `jump`: Der Kurs ist schon gesprungen, die Tageskurse aber vielleicht noch nicht umgerechnet. Dann bleibt der
    alte Stand gespeichert, damit der Vergleich später noch gelingt.
    """
    fresh = _closes(series)
    if len(fresh) < 3:
        return None
    anchor = await db_session.scalar(
        select(PriceAnchor).where(PriceAnchor.symbol == inst.symbol).with_for_update(of=PriceAnchor)
    )
    factor = None
    if anchor is not None and anchor.source == series.source:
        done = series.closed()
        known = {str(t): c for t, c in zip(done.time, done.close, strict=True)}
        factor = compare({k: float(v) for k, v in anchor.closes.items()}, known)
        if factor:
            await _book(db_session, md, cache, inst, factor, _next_open(inst, anchor.updated_at))
        elif jump:
            return None
    values = {"source": series.source, "closes": fresh, "updated_at": datetime.now(UTC)}
    await db_session.execute(
        insert(PriceAnchor)
        .values(symbol=inst.symbol, **values)
        .on_conflict_do_update(index_elements=[PriceAnchor.symbol], set_=values)
    )
    return factor


async def _book(
    db_session: AsyncSession, md: MarketData, cache: Cache, inst: Instrument, factor: float, effective: datetime
) -> None:
    ratio = Decimal(str(factor)) if factor >= 1 else 1 / Decimal(str(round(1 / factor, 10)))
    if not (
        await db_session.scalar(
            insert(StockSplit)
            .values(symbol=inst.symbol, factor=ratio, effective_at=effective)
            .on_conflict_do_nothing()
            .returning(StockSplit.id)
        )
    ):
        return
    log.info("split_booked", symbol=inst.symbol, factor=factor)
    text = label(factor)
    rows = await db_session.execute(
        select(Position, Portfolio)
        .join(Portfolio)
        .where(Position.symbol == inst.symbol, Position.opened_at < effective)
        .with_for_update(of=Position)
    )
    told: dict = {}
    for position, portfolio in rows.all():
        position.quantity *= ratio
        for name in ("avg_price", "stop_loss", "take_profit"):
            if (value := getattr(position, name)) is not None:
                setattr(position, name, value / ratio)
        stop = f" Der Stop-Loss liegt jetzt bei {price_text(float(position.stop_loss))}." if position.stop_loss else ""
        told.setdefault(portfolio.user_id, []).append(
            f"Depot „{portfolio.name}“: jetzt {units(float(position.quantity))} Stück zu durchschnittlich "
            f"{price_text(float(position.avg_price))} {inst.currency}.{stop}"
        )
    orders = await db_session.execute(
        select(Order, Portfolio.user_id)
        .join(Portfolio)
        .where(
            Order.symbol == inst.symbol,
            Order.status.in_(("open", "pending_confirmation")),
            Order.created_at < effective,
        )
        .with_for_update(of=Order)
    )
    for order, user_id in orders.all():
        order.quantity *= ratio
        for name in ("limit_price", "stop_loss", "take_profit"):
            if (value := getattr(order, name)) is not None:
                setattr(order, name, value / ratio)
        told.setdefault(user_id, []).append("Eine offene Order wurde angepasst.")
    rules = await db_session.scalars(
        select(AlertRule).where(
            AlertRule.symbol == inst.symbol,
            AlertRule.kind.in_(("price_above", "price_below")),
            AlertRule.active,
            AlertRule.created_at < effective,
        )
    )
    for rule in rules:
        if rule.threshold is not None:
            rule.threshold = rule.threshold / ratio
            told.setdefault(rule.user_id, []).append("Ein Kursalarm wurde angepasst.")
    # Alte Signale nennen Kurse von vor dem Split.
    await db_session.execute(delete(Signal).where(Signal.symbol == inst.symbol))
    await md.forget(inst.symbol)
    for user_id, lines in told.items():
        await notify(
            db_session,
            cache,
            user_id,
            "split",
            f"Aktiensplit {text} bei {inst.name}",
            " ".join([*dict.fromkeys(lines), "Der Wert deiner Position ändert sich dadurch nicht."]),
            symbol=inst.symbol,
            severity="warning",
            ref=f"split:{inst.symbol}:{effective:%Y-%m-%d}",
        )
