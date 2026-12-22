"""Orders: erst prüfen, dann ausdrücklich bestätigen, dann ausführen.

Es ist nur der Paper-Broker angebunden. Ein echter Broker müsste `Broker` implementieren und würde
exakt denselben Weg nehmen; ohne `confirm` durch den Benutzer wird nie etwas ausgeführt.
"""

import contextlib
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import Cache
from app.config import Settings
from app.logging import log
from app.marketdata.hours import tradable
from app.marketdata.service import MarketData
from app.marketdata.types import DataError, Instrument, Quality, Quote
from app.models import AuditLog, Order, Portfolio
from app.quant.risk import RiskCheck, TradePlan, check_trade
from app.quant.text import num, units
from app.quant.text import price as price_text
from app.services.notify import notify
from app.services.portfolio import (
    BookingError,
    PortfolioView,
    book_buy,
    book_sell,
    dec,
    limits_for,
    load_portfolio,
    open_positions,
    value_portfolio,
)
from app.services.splits import suspicious

CONFIRM_WINDOW = timedelta(minutes=2)
OPEN_FOR = timedelta(days=30)
ORDER_QUOTE_AGE = 60.0
"""Sekunden. Beim Vorbereiten einer Order darf der Kurs nicht aus dem sparsamen Abrufplan stammen."""


@dataclass(frozen=True)
class Fill:
    price: float
    fee_pct: float


class Broker(ABC):
    name: str

    @abstractmethod
    def match(self, order: Order, quote: Quote) -> Fill | None:
        """Ausführungskurs, wenn die Order zum aktuellen Kurs ausführbar ist."""


class PaperBroker(Broker):
    """Simulierte Ausführung zum letzten Kurs mit Gebühr und Slippage zulasten des Kontos."""

    name = "paper"

    def __init__(self, settings: Settings) -> None:
        self.fee, self.slip = settings.paper_fee_pct, settings.paper_slippage_pct / 100

    def match(self, order: Order, quote: Quote) -> Fill | None:
        price, buy = quote.price, order.side == "buy"
        slipped = price * (1 + self.slip if buy else 1 - self.slip)
        if order.type == "market":
            return Fill(slipped, self.fee)
        trigger = float(order.limit_price or 0)
        if order.type == "limit":
            hit = price <= trigger if buy else price >= trigger
            return Fill(min(slipped, trigger) if buy else max(slipped, trigger), self.fee) if hit else None
        hit = price >= trigger if buy else price <= trigger
        return Fill(slipped, self.fee) if hit else None


def get_broker(name: str, settings: Settings) -> Broker:
    if name != "paper":
        raise BookingError("Echter Handel ist nicht aktiviert. Es ist kein Live-Broker angebunden.")
    return PaperBroker(settings)


def reference_price(order: Order, quote: Quote) -> float:
    return float(order.limit_price) if order.type != "market" and order.limit_price else quote.price


async def assess(
    md: MarketData,
    session: AsyncSession,
    settings: Settings,
    portfolio: Portfolio,
    order: Order,
    quote: Quote,
    view: PortfolioView,
) -> RiskCheck:
    inst = await md.instrument(order.symbol)
    limits, _ = await limits_for(session, portfolio.user_id)
    fx = await md.fx(inst.currency, portfolio.base_currency)
    plan = TradePlan(
        symbol=order.symbol,
        asset_class=inst.asset_class.value,
        quantity=float(order.quantity),
        entry=reference_price(order, quote),
        stop=float(order.stop_loss) if order.stop_loss is not None else None,
        target=float(order.take_profit) if order.take_profit is not None else None,
        fx=fx.rate,
        cost_pct=settings.paper_fee_pct + settings.paper_slippage_pct,
    )
    return check_trade(
        plan,
        equity=view.equity,
        cash=view.cash,
        positions=open_positions(view),
        limits=limits,
        day_pnl_pct=view.day_pnl_pct,
    )


def _held(portfolio: Portfolio, symbol: str) -> Decimal:
    return next((p.quantity for p in portfolio.positions if p.symbol == symbol), Decimal(0))


async def _reserved(session: AsyncSession, portfolio: Portfolio, order: Order) -> Decimal:
    """Stückzahl, die bereits in anderen offenen Verkaufsorders gebunden ist."""
    rows = await session.scalars(
        select(Order).where(
            Order.portfolio_id == portfolio.id,
            Order.symbol == order.symbol,
            Order.side == "sell",
            Order.status == "open",
            Order.id != order.id,
        )
    )
    return sum((o.quantity for o in rows), Decimal(0))


async def prepare(
    md: MarketData, session: AsyncSession, settings: Settings, portfolio: Portfolio, order: Order
) -> tuple[Order, Quote]:
    """Legt eine Order im Status `pending_confirmation` an. Es passiert noch nichts."""
    get_broker(order.broker, settings)
    if portfolio.kind != "paper":
        raise BookingError("Orders sind nur in Paper-Konten möglich. Reale Depots werden manuell gepflegt.")
    quote = await md.quote(order.symbol, max_age=ORDER_QUOTE_AGE)
    if quote.quality is Quality.EOD:
        raise BookingError(
            "Für dieses Instrument liegen nur Tagesschlusskurse vor. Eine simulierte Ausführung wäre unrealistisch."
        )
    if order.side == "buy":
        view = await value_portfolio(md, session, portfolio)
        order.risk_check = (await assess(md, session, settings, portfolio, order, quote, view)).model_dump()
    elif order.quantity > _held(portfolio, order.symbol) - await _reserved(session, portfolio, order):
        raise BookingError("So viele Stücke sind nicht frei im Bestand. Leerverkäufe sind nicht vorgesehen.")
    order.portfolio_id, order.status, order.expires_at = (
        portfolio.id,
        "pending_confirmation",
        datetime.now(UTC) + CONFIRM_WINDOW,
    )
    session.add(order)
    await session.flush()
    return order, quote


async def confirm(
    md: MarketData, cache: Cache, session: AsyncSession, settings: Settings, user_id: uuid.UUID, order_id: uuid.UUID
) -> Order:
    order = await session.scalar(
        select(Order)
        .join(Portfolio)
        .where(Order.id == order_id, Portfolio.user_id == user_id)
        .with_for_update(of=Order)
    )
    if order is None:
        raise BookingError("Order nicht gefunden.")
    if order.status != "pending_confirmation":
        raise BookingError("Diese Order wurde bereits bearbeitet.")
    now = datetime.now(UTC)
    if order.expires_at and order.expires_at < now:
        order.status, order.reason = "expired", "Nicht rechtzeitig bestätigt."
        return order
    order.confirmed_at, order.status, order.expires_at = now, "open", now + OPEN_FOR
    session.add(
        AuditLog(
            user_id=user_id,
            action="order_confirmed",
            detail={"order": str(order.id), "symbol": order.symbol, "side": order.side},
        )
    )
    await session.flush()
    await execute(md, cache, session, settings, user_id, order)
    if order.status == "open":
        # Auch wartende Orders müssen die Leitplanken schon jetzt einhalten.
        portfolio = await load_portfolio(session, user_id, order.portfolio_id)
        if portfolio and order.side == "buy":
            view = await value_portfolio(md, session, portfolio)
            check = await assess(md, session, settings, portfolio, order, await md.quote(order.symbol), view)
            order.risk_check = check.model_dump()
            if not check.allowed:
                _reject(order, check)
    return order


def _reject(order: Order, check: RiskCheck) -> None:
    order.status = "rejected"
    order.reason = " ".join(c.message for c in check.checks if c.severity == "block")


async def execute(
    md: MarketData,
    cache: Cache,
    session: AsyncSession,
    settings: Settings,
    user_id: uuid.UUID,
    order: Order,
    quote: Quote | None = None,
) -> bool:
    """Versucht die Ausführung einer bestätigten Order. Die Risikoprüfung läuft unmittelbar davor erneut."""
    if order.status != "open" or order.confirmed_at is None:
        return False
    inst: Instrument = await md.instrument(order.symbol)
    quote = quote or await md.quote(order.symbol)
    if not tradable(inst, quote) or await suspicious(session, inst, quote):
        return False
    fill = get_broker(order.broker, settings).match(order, quote)
    if fill is None:
        return False
    portfolio = await load_portfolio(session, user_id, order.portfolio_id, lock=True)
    if portfolio is None:
        return False
    fx = await md.fx(inst.currency, portfolio.base_currency)
    price, rate = dec(fill.price), dec(fx.rate)
    fee = order.quantity * price * rate * dec(fill.fee_pct) / 100
    try:
        if order.side == "buy":
            view = await value_portfolio(md, session, portfolio)
            check = await assess(md, session, settings, portfolio, order, quote, view)
            order.risk_check = check.model_dump()
            if not check.allowed:
                _reject(order, check)
                return False
            position = book_buy(portfolio, order.symbol, order.quantity, price, rate, pay_from_cash=True, fee=fee)
            position.stop_loss, position.take_profit = order.stop_loss, order.take_profit
        else:
            held = next((p for p in portfolio.positions if p.symbol == order.symbol), None)
            if held is None:
                raise BookingError("Die Position besteht nicht mehr.")
            order.realized_pnl = book_sell(portfolio, held, order.quantity, price, rate, fee)
    except BookingError as err:
        order.status, order.reason = "rejected", str(err)
        return False
    order.status, order.filled_at, order.fill_price, order.fill_fx = "filled", datetime.now(UTC), price, rate
    order.fee, order.data_quality = fee, quote.quality.value
    await session.flush()
    verb = "Kauf" if order.side == "buy" else "Verkauf"
    result = (
        f" Ergebnis {num(float(order.realized_pnl), sign=True)} {portfolio.base_currency}."
        if order.realized_pnl is not None
        else ""
    )
    await notify(
        session,
        cache,
        user_id,
        "order",
        f"Paper-{verb} ausgeführt: {order.symbol}",
        f"{units(float(order.quantity))} Stück zu {price_text(fill.price)} {inst.currency}.{result}"
        + (f" {order.reason}" if order.reason else ""),
        symbol=order.symbol,
        severity="success",
    )
    log.info("order_filled", order=str(order.id), symbol=order.symbol, side=order.side, quality=quote.quality.value)
    return True


async def process_paper_accounts(md: MarketData, cache: Cache, session: AsyncSession, settings: Settings) -> None:
    """Hintergrundlauf: Stop-Loss/Take-Profit auslösen und offene Orders abgleichen."""
    now = datetime.now(UTC)
    accounts = list(await session.execute(select(Portfolio.id, Portfolio.user_id).where(Portfolio.kind == "paper")))
    for portfolio_id, user_id in accounts:
        portfolio = await load_portfolio(session, user_id, portfolio_id)
        if portfolio is None or not portfolio.positions:
            continue
        quotes, _ = await md.quotes([p.symbol for p in portfolio.positions])
        for p in list(portfolio.positions):
            quote = quotes.get(p.symbol)
            inst = await md.instrument(p.symbol)
            if quote is None or not tradable(inst, quote) or await suspicious(session, inst, quote):
                continue
            reason = None
            if p.stop_loss is not None and quote.price <= float(p.stop_loss):
                reason = "Stop-Loss ausgelöst."
            elif p.take_profit is not None and quote.price >= float(p.take_profit):
                reason = "Take-Profit erreicht."
            if reason is None:
                continue
            # Mit Bestätigung der Kauforder hat der Benutzer auch deren Stop und Ziel bestätigt.
            order = Order(
                portfolio_id=portfolio.id,
                symbol=p.symbol,
                side="sell",
                type="market",
                quantity=p.quantity,
                status="open",
                reason=reason,
                confirmed_at=now,
            )
            session.add(order)
            for other in await session.scalars(
                select(Order).where(
                    Order.portfolio_id == portfolio.id,
                    Order.symbol == p.symbol,
                    Order.side == "sell",
                    Order.status == "open",
                )
            ):
                if other is not order:
                    other.status, other.reason = "cancelled", "Position wurde durch Stop oder Ziel geschlossen."
            await session.flush()
            await execute(md, cache, session, settings, user_id, order, quote)
        await session.commit()
    pending = list(
        await session.execute(
            select(Order.id, Portfolio.user_id)
            .join(Portfolio)
            .where(Order.status.in_(("open", "pending_confirmation")))
            .order_by(Order.created_at)
        )
    )
    for order_id, user_id in pending:
        row = await session.scalar(select(Order).where(Order.id == order_id).with_for_update(skip_locked=True))
        if row is None:
            continue
        if row.expires_at and row.expires_at < now:
            row.status, row.reason = "expired", "Gültigkeit abgelaufen."
        else:
            with contextlib.suppress(DataError):
                await execute(md, cache, session, settings, user_id, row)
        await session.commit()
