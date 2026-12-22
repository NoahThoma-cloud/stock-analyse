"""Depotbewertung, Buchungen und Depotrisiko.

Buchungsinvariante je Depot:  cash = deposited − Σ Einstandswerte + realized_pnl
Daraus folgt: Gesamtergebnis = equity − deposited.
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

import numpy as np
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.marketdata.service import MarketData
from app.marketdata.types import DataError, Quality, Quote, Timeframe
from app.models import Portfolio, PortfolioSnapshot, Position, RiskSettings
from app.quant.risk import (
    DrawdownStats,
    Limits,
    OpenPosition,
    PortfolioRisk,
    RebalanceItem,
    Slice,
    breakdown,
    drawdown,
    effective_positions,
    portfolio_risk,
    rebalance,
)

BERLIN = ZoneInfo("Europe/Berlin")


def dec(value: float | Decimal) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(round(value, 10)))


class PositionView(BaseModel):
    id: uuid.UUID
    symbol: str
    name: str
    asset_class: str
    sector: str | None
    currency: str
    quantity: float
    avg_price: float
    price: float | None
    fx: float
    cost: float
    value: float
    """Basiswährung. Ohne aktuellen Kurs = Einstandswert, siehe `priced`."""
    priced: bool
    pnl: float
    pnl_pct: float
    day_change: float | None
    day_change_pct: float | None
    weight_pct: float
    stop_loss: float | None
    take_profit: float | None
    open_risk: float
    opened_at: datetime
    note: str | None
    quote: Quote | None
    error: str | None


class PortfolioView(BaseModel):
    id: uuid.UUID
    name: str
    kind: Literal["manual", "paper"]
    base_currency: str
    cash: float
    deposited: float
    flows: float
    """Einzahlungen plus Buchgewinn, den nacherfasste Bestände mitbrachten; Bezug für Verlauf und Tageswert."""
    realized_pnl: float
    unrealized_pnl: float
    positions_value: float
    equity: float
    total_pnl: float
    total_return_pct: float | None
    day_pnl: float | None
    day_pnl_pct: float | None
    day_basis: Literal["snapshot", "created", "quotes"] | None
    open_risk: float
    open_risk_pct: float | None
    exposure_pct: float | None
    positions: list[PositionView]
    is_demo: bool
    has_stale: bool
    unpriced: list[str]
    as_of: datetime


async def load_portfolio(
    session: AsyncSession, user_id: uuid.UUID, portfolio_id: uuid.UUID, lock: bool = False
) -> Portfolio | None:
    query = (
        select(Portfolio)
        .where(Portfolio.id == portfolio_id, Portfolio.user_id == user_id)
        .options(selectinload(Portfolio.positions))
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update(of=Portfolio)
    return await session.scalar(query)


async def limits_for(session: AsyncSession, user_id: uuid.UUID) -> tuple[Limits, dict[str, float]]:
    row = await session.get(RiskSettings, user_id) or RiskSettings(user_id=user_id)
    if row.risk_per_trade_pct is None:
        return Limits(), {"stock": 35, "etf": 45, "crypto": 10, "forex": 0, "cash": 10}
    fields = {k: float(getattr(row, k)) for k in Limits.model_fields}
    return Limits(**fields), {k: float(v) for k, v in row.target_allocation.items()}


async def value_portfolio(md: MarketData, session: AsyncSession, portfolio: Portfolio) -> PortfolioView:
    quotes, errors = await md.quotes([p.symbol for p in portfolio.positions])
    base = portfolio.base_currency
    views: list[PositionView] = []
    fx_cache: dict[str, float | None] = {}
    fx_demo = fx_stale = False
    for p in portfolio.positions:
        inst, quote = await md.instrument(p.symbol), quotes.get(p.symbol)
        error = errors.get(p.symbol)
        if inst.currency not in fx_cache:
            try:
                rate = await md.fx(inst.currency, base)
                fx_cache[inst.currency] = rate.rate
                fx_demo |= rate.quality is Quality.DEMO
                fx_stale |= rate.stale
            except DataError as err:
                fx_cache[inst.currency], error = None, str(err)
        fx = fx_cache[inst.currency]
        qty, avg = float(p.quantity), float(p.avg_price)
        cost = qty * avg * float(p.avg_fx)
        priced = quote is not None and fx is not None
        rate_now = fx if fx is not None else float(p.avg_fx)
        price = quote.price if quote else None
        value = qty * price * rate_now if priced and price is not None else cost
        stop = float(p.stop_loss) if p.stop_loss is not None else None
        reference = price if price is not None else avg
        risk = value if stop is None else max(0.0, (reference - stop) * qty * rate_now)
        views.append(
            PositionView(
                id=p.id,
                symbol=p.symbol,
                name=inst.name,
                asset_class=inst.asset_class.value,
                sector=inst.sector,
                currency=inst.currency,
                quantity=qty,
                avg_price=avg,
                price=price,
                fx=rate_now,
                cost=cost,
                value=value,
                priced=priced,
                pnl=value - cost,
                pnl_pct=(value / cost - 1) * 100 if cost else 0,
                day_change=quote.change * qty * rate_now if priced and quote and quote.change is not None else None,
                day_change_pct=quote.change_pct if quote else None,
                weight_pct=0,
                stop_loss=stop,
                take_profit=float(p.take_profit) if p.take_profit is not None else None,
                open_risk=risk,
                opened_at=p.opened_at,
                note=p.note,
                quote=quote,
                error=error,
            )
        )
    cash, deposited, realized = float(portfolio.cash), float(portfolio.deposited), float(portfolio.realized_pnl)
    invested = sum(v.value for v in views)
    equity = cash + invested
    for v in views:
        v.weight_pct = v.value / equity * 100 if equity else 0
    is_demo = fx_demo or any(q.quality is Quality.DEMO for q in quotes.values())
    if not views:
        # Leere Konten folgen dem Systemmodus, damit ihr Verlauf nach dem ersten Kauf nicht abreißt.
        is_demo = md.mode() == "demo"
    flows = deposited + float(portfolio.carried)
    day_pnl, day_base, basis = await _day_result(session, portfolio, views, equity, flows, is_demo)
    open_risk = sum(v.open_risk for v in views)
    return PortfolioView(
        id=portfolio.id,
        name=portfolio.name,
        kind=portfolio.kind,
        base_currency=base,
        cash=cash,
        deposited=deposited,
        flows=flows,
        realized_pnl=realized,
        unrealized_pnl=sum(v.pnl for v in views),
        positions_value=invested,
        equity=equity,
        total_pnl=equity - deposited,
        total_return_pct=(equity / deposited - 1) * 100 if deposited > 0 else None,
        day_pnl=day_pnl,
        day_pnl_pct=day_pnl / day_base * 100 if day_pnl is not None and day_base else None,
        day_basis=basis,
        open_risk=open_risk,
        open_risk_pct=open_risk / equity * 100 if equity else None,
        exposure_pct=invested / equity * 100 if equity else None,
        positions=sorted(views, key=lambda v: -v.value),
        is_demo=is_demo,
        has_stale=fx_stale or any(q.stale for q in quotes.values()),
        unpriced=[v.symbol for v in views if not v.priced],
        as_of=datetime.now(UTC),
    )


async def _day_result(
    session: AsyncSession,
    portfolio: Portfolio,
    views: list[PositionView],
    equity: float,
    flows: float,
    is_demo: bool,
) -> tuple[float | None, float | None, Literal["snapshot", "created", "quotes"] | None]:
    midnight = datetime.now(BERLIN).replace(hour=0, minute=0, second=0, microsecond=0)
    snap = await session.scalar(
        select(PortfolioSnapshot)
        .where(
            PortfolioSnapshot.portfolio_id == portfolio.id,
            PortfolioSnapshot.taken_at < midnight,
            PortfolioSnapshot.taken_at > midnight - timedelta(days=4),
            PortfolioSnapshot.is_demo == is_demo,
        )
        .order_by(PortfolioSnapshot.taken_at.desc())
        .limit(1)
    )
    if snap is not None:
        flow = flows - float(snap.flows)
        base = float(snap.equity) + max(flow, 0)
        return equity - float(snap.equity) - flow, base or None, "snapshot"
    if portfolio.kind == "paper" and portfolio.created_at >= midnight:
        return equity - flows, flows or None, "created"
    changes = [v.day_change for v in views if v.day_change is not None]
    if not changes:
        return None, None, None
    total = sum(changes)
    return total, equity - total, "quotes"


def open_positions(view: PortfolioView) -> list[OpenPosition]:
    return [
        OpenPosition(
            symbol=v.symbol,
            asset_class=v.asset_class,
            value=v.value,
            open_risk=v.open_risk,
            has_stop=v.stop_loss is not None,
        )
        for v in view.positions
    ]


# --- Verlauf und Risiko -------------------------------------------------------------


class HistoryPoint(BaseModel):
    time: int
    equity: float
    index: float
    """Um Ein- und Auszahlungen bereinigte Wertentwicklung, Start = 100."""


class PortfolioHistory(BaseModel):
    points: list[HistoryPoint]
    drawdown: DrawdownStats | None
    is_demo: bool


async def take_snapshot(session: AsyncSession, view: PortfolioView) -> None:
    if view.unpriced or view.has_stale or view.equity <= 0:
        return  # Lückenhafte Bewertungen würden den Verlauf verfälschen.
    session.add(
        PortfolioSnapshot(portfolio_id=view.id, equity=dec(view.equity), flows=dec(view.flows), is_demo=view.is_demo)
    )


async def history(session: AsyncSession, view: PortfolioView) -> PortfolioHistory:
    rows = list(
        (
            await session.scalars(
                select(PortfolioSnapshot)
                .where(PortfolioSnapshot.portfolio_id == view.id, PortfolioSnapshot.is_demo == view.is_demo)
                .order_by(PortfolioSnapshot.taken_at.desc())
                .limit(3000)
            )
        ).all()
    )[::-1]
    data = [(int(r.taken_at.timestamp()), float(r.equity), float(r.flows)) for r in rows]
    if not view.unpriced:
        data.append((int(view.as_of.timestamp()), view.equity, view.flows))
    points: list[HistoryPoint] = []
    index, prev = 100.0, None
    for t, equity, flows in data:
        if points and t <= points[-1].time:
            continue
        if prev and prev[0] > 0:
            index *= (equity - (flows - prev[1])) / prev[0]
        points.append(HistoryPoint(time=t, equity=equity, index=index))
        prev = (equity, flows)
    return PortfolioHistory(points=points, drawdown=drawdown(np.array([p.index for p in points])), is_demo=view.is_demo)


class PortfolioAnalytics(BaseModel):
    by_class: list[Slice]
    by_sector: list[Slice]
    by_currency: list[Slice]
    foreign_currency_pct: float
    effective_positions: float | None
    largest_position: Slice | None
    rebalancing: list[RebalanceItem]
    risk: PortfolioRisk | None
    risk_note: str | None
    var95_amount: float | None
    var99_amount: float | None
    es95_amount: float | None
    is_demo: bool


async def daily_closes(md: MarketData, symbol: str, base: str) -> dict[int, float]:
    """Tagesschlusskurse in Basiswährung; Währungsschwankungen sind damit Teil des Risikos."""
    inst = await md.instrument(symbol)
    series = await md.candles(symbol, Timeframe.D1, 400)
    closes = {t // 86400 * 86400: c for t, c in zip(series.time, series.close, strict=True)}
    if inst.currency == base:
        return closes
    pair, invert = f"{base}-{inst.currency}", True
    try:
        fx = await md.candles(pair, Timeframe.D1, 400)
    except DataError:
        rate = await md.fx(inst.currency, base)
        return {t: c * rate.rate for t, c in closes.items()}
    rates = {t // 86400 * 86400: c for t, c in zip(fx.time, fx.close, strict=True)}
    return {t: c / rates[t] if invert else c * rates[t] for t, c in closes.items() if t in rates}


async def analytics(md: MarketData, view: PortfolioView, targets: dict[str, float]) -> PortfolioAnalytics:
    base = view.base_currency
    cash = [("cash", view.cash)] if view.cash > 0 else []
    by_currency = breakdown(
        [(v.currency, v.value) for v in view.positions] + ([(base, view.cash)] if view.cash > 0 else [])
    )
    values: dict[str, float] = {"cash": view.cash}
    for v in view.positions:
        values[v.asset_class] = values.get(v.asset_class, 0) + v.value
    closes = await asyncio.gather(*(daily_closes(md, v.symbol, base) for v in view.positions), return_exceptions=True)
    series, missing = {}, []
    for v, c in zip(view.positions, closes, strict=True):
        if isinstance(c, DataError):
            missing.append(v.symbol)
        elif isinstance(c, BaseException):
            raise c
        else:
            series[v.symbol] = c
    weights = {v.symbol: v.value / view.equity for v in view.positions if v.symbol in series} if view.equity else {}
    risk = await asyncio.to_thread(portfolio_risk, series, weights)
    note = None
    if not view.positions:
        note = "Noch keine Positionen."
    elif risk is None:
        note = "Zu wenig gemeinsame Kurshistorie (mindestens 60 Tage) für belastbare Risikokennzahlen."
    elif missing:
        note = f"Ohne Kurshistorie und daher nicht enthalten: {', '.join(missing)}."
    top = max(view.positions, key=lambda v: v.value, default=None)

    def amount(pct: float | None) -> float | None:
        return pct / 100 * view.equity if pct is not None else None

    return PortfolioAnalytics(
        by_class=breakdown([(v.asset_class, v.value) for v in view.positions] + cash),
        by_sector=breakdown([(v.sector or "Unbekannt", v.value) for v in view.positions]),
        by_currency=by_currency,
        foreign_currency_pct=sum(s.pct for s in by_currency if s.key != base),
        effective_positions=effective_positions([v.value for v in view.positions]),
        largest_position=Slice(key=top.symbol, value=top.value, pct=top.weight_pct) if top else None,
        rebalancing=rebalance(values, targets),
        risk=risk,
        risk_note=note,
        var95_amount=amount(risk.var95_pct if risk else None),
        var99_amount=amount(risk.var99_pct if risk else None),
        es95_amount=amount(risk.es95_pct if risk else None),
        is_demo=view.is_demo,
    )


# --- Buchungen in selbst gepflegten Depots ------------------------------------------


class BookingError(Exception):
    """Fachlicher Fehler, Text ist für Benutzer bestimmt."""


def cost_of(p: Position) -> Decimal:
    return p.quantity * p.avg_price * p.avg_fx


async def book_gain(md: MarketData, p: Position | None, base: str) -> Decimal:
    """Buchgewinn zum heutigen Kurs. Ohne Kurs 0, denn dann bewertet Atlas ebenfalls zum Kaufwert."""
    if p is None:
        return Decimal(0)
    try:
        quote = await md.quote(p.symbol)
        fx = await md.fx(quote.currency, base)
    except DataError:
        return Decimal(0)
    return p.quantity * dec(quote.price) * dec(fx.rate) - cost_of(p)


def move_cash(portfolio: Portfolio, amount: Decimal) -> None:
    if portfolio.cash + amount < 0:
        raise BookingError("Die Auszahlung übersteigt das verfügbare Kapital.")
    portfolio.cash += amount
    portfolio.deposited += amount


def book_buy(
    portfolio: Portfolio,
    symbol: str,
    quantity: Decimal,
    price: Decimal,
    fx: Decimal,
    *,
    pay_from_cash: bool,
    fee: Decimal = Decimal(0),
) -> Position:
    """Kauf oder Zukauf mit gewichtetem Durchschnittskurs."""
    cost = quantity * price * fx
    if pay_from_cash:
        if cost + fee > portfolio.cash:
            raise BookingError("Das verfügbare Kapital reicht nicht aus.")
        portfolio.cash -= cost + fee
        portfolio.realized_pnl -= fee
    else:
        portfolio.deposited += cost
    held = next((p for p in portfolio.positions if p.symbol == symbol), None)
    if held is None:
        held = Position(symbol=symbol, quantity=quantity, avg_price=price, avg_fx=fx, opened_at=datetime.now(UTC))
        portfolio.positions.append(held)
        return held
    total = held.quantity + quantity
    avg = (held.quantity * held.avg_price + quantity * price) / total
    held.avg_fx = (cost_of(held) + cost) / (total * avg)
    held.quantity, held.avg_price = total, avg
    return held


def book_sell(
    portfolio: Portfolio, position: Position, quantity: Decimal, price: Decimal, fx: Decimal, fee: Decimal = Decimal(0)
) -> Decimal:
    """Verkauf; liefert das realisierte Ergebnis nach Gebühren in Basiswährung."""
    if quantity > position.quantity:
        raise BookingError("So viele Stücke sind nicht im Bestand.")
    proceeds = quantity * price * fx
    result = proceeds - quantity * position.avg_price * position.avg_fx - fee
    portfolio.cash += proceeds - fee
    portfolio.realized_pnl += result
    position.quantity -= quantity
    if position.quantity <= Decimal("0.0000000001"):
        portfolio.positions.remove(position)
    return result
