import uuid
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select

from app.api.deps import Md
from app.models import AuditLog, Portfolio, Position
from app.quant.risk import ABSOLUTE_MAX_RISK_PCT
from app.quant.text import num
from app.security import CurrentUser, Session
from app.services.portfolio import (
    BookingError,
    PortfolioAnalytics,
    PortfolioHistory,
    PortfolioView,
    analytics,
    book_buy,
    book_gain,
    book_sell,
    cost_of,
    dec,
    history,
    limits_for,
    load_portfolio,
    move_cash,
    value_portfolio,
)

router = APIRouter(prefix="/portfolios", tags=["portfolio"])

Amount = Annotated[Decimal, Field(gt=0, le=Decimal(1_000_000_000))]
Level = Annotated[Decimal, Field(gt=0, le=Decimal(1_000_000_000))]


class PortfolioInfo(BaseModel):
    id: uuid.UUID
    name: str
    kind: Literal["manual", "paper"]
    currency: str


class PortfolioCreate(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    kind: Literal["manual", "paper"]
    cash: Decimal = Field(default=Decimal(0), ge=0, le=1_000_000_000)
    currency: Literal["EUR", "CHF", "USD"] = "EUR"
    """Währung des Depots. Sie lässt sich später nicht ändern."""


class PortfolioRename(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class CashMove(BaseModel):
    amount: Decimal = Field(ge=-1_000_000_000, le=1_000_000_000)
    """Positiv = Einzahlung, negativ = Auszahlung."""


class PositionCreate(BaseModel):
    symbol: str
    quantity: Amount
    price: Amount
    stop_loss: Level | None = None
    take_profit: Level | None = None
    note: Annotated[str, StringConstraints(max_length=1000)] | None = None
    pay_from_cash: bool = False


class PositionUpdate(BaseModel):
    quantity: Amount | None = None
    avg_price: Amount | None = None
    stop_loss: Level | None = None
    take_profit: Level | None = None
    note: Annotated[str, StringConstraints(max_length=1000)] | None = None


class PositionClose(BaseModel):
    quantity: Amount
    price: Amount


async def _get(session: Session, user_id: uuid.UUID, portfolio_id: uuid.UUID, lock: bool = False) -> Portfolio:
    row = await load_portfolio(session, user_id, portfolio_id, lock)
    if row is None:
        raise HTTPException(404, "Depot nicht gefunden.")
    return row


async def _manual(session: Session, user_id: uuid.UUID, portfolio_id: uuid.UUID) -> Portfolio:
    row = await _get(session, user_id, portfolio_id, lock=True)
    if row.kind != "manual":
        raise BookingError("Ein Paper-Konto ändert sich nur über Orders. So bleibt das Ergebnis ehrlich.")
    return row


def _position(portfolio: Portfolio, position_id: uuid.UUID) -> Position:
    found = next((p for p in portfolio.positions if p.id == position_id), None)
    if found is None:
        raise HTTPException(404, "Position nicht gefunden.")
    return found


@router.get("")
async def list_portfolios(user: CurrentUser, session: Session) -> list[PortfolioInfo]:
    rows = await session.scalars(select(Portfolio).where(Portfolio.user_id == user.id).order_by(Portfolio.created_at))
    return [PortfolioInfo(id=r.id, name=r.name, kind=r.kind, currency=r.base_currency) for r in rows]


@router.post("", status_code=201)
async def create_portfolio(body: PortfolioCreate, user: CurrentUser, session: Session) -> PortfolioInfo:
    count = await session.scalar(select(func.count()).select_from(Portfolio).where(Portfolio.user_id == user.id)) or 0
    if count >= 10:
        raise BookingError("Es sind höchstens 10 Depots möglich.")
    if body.kind == "paper" and body.cash <= 0:
        raise BookingError("Ein Paper-Konto benötigt Startkapital.")
    row = Portfolio(
        user_id=user.id,
        name=body.name,
        kind=body.kind,
        cash=body.cash,
        deposited=body.cash,
        base_currency=body.currency,
    )
    session.add(row)
    await session.commit()
    return PortfolioInfo(id=row.id, name=row.name, kind=body.kind, currency=row.base_currency)


@router.patch("/{portfolio_id}")
async def rename_portfolio(
    portfolio_id: uuid.UUID, body: PortfolioRename, user: CurrentUser, session: Session
) -> PortfolioInfo:
    row = await _get(session, user.id, portfolio_id)
    row.name = body.name
    await session.commit()
    return PortfolioInfo(id=row.id, name=row.name, kind=row.kind, currency=row.base_currency)


@router.delete("/{portfolio_id}", status_code=204)
async def delete_portfolio(portfolio_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    row = await _get(session, user.id, portfolio_id)
    session.add(AuditLog(user_id=user.id, action="portfolio_deleted", detail={"name": row.name}))
    await session.delete(row)
    await session.commit()


@router.get("/{portfolio_id}")
async def get_portfolio(portfolio_id: uuid.UUID, user: CurrentUser, session: Session, md: Md) -> PortfolioView:
    return await value_portfolio(md, session, await _get(session, user.id, portfolio_id))


@router.get("/{portfolio_id}/history")
async def get_history(portfolio_id: uuid.UUID, user: CurrentUser, session: Session, md: Md) -> PortfolioHistory:
    view = await value_portfolio(md, session, await _get(session, user.id, portfolio_id))
    return await history(session, view)


@router.get("/{portfolio_id}/analytics")
async def get_analytics(portfolio_id: uuid.UUID, user: CurrentUser, session: Session, md: Md) -> PortfolioAnalytics:
    view = await value_portfolio(md, session, await _get(session, user.id, portfolio_id))
    _, targets = await limits_for(session, user.id)
    return await analytics(md, view, targets)


@router.post("/{portfolio_id}/cash")
async def cash(portfolio_id: uuid.UUID, body: CashMove, user: CurrentUser, session: Session, md: Md) -> PortfolioView:
    row = await _get(session, user.id, portfolio_id, lock=True)
    move_cash(row, body.amount)
    session.add(
        AuditLog(user_id=user.id, action="cash_moved", detail={"portfolio": str(row.id), "amount": str(body.amount)})
    )
    await session.commit()
    return await value_portfolio(md, session, row)


@router.post("/{portfolio_id}/positions", status_code=201)
async def add_position(
    portfolio_id: uuid.UUID, body: PositionCreate, user: CurrentUser, session: Session, md: Md
) -> PortfolioView:
    inst = await md.register(body.symbol)
    currency = (await _get(session, user.id, portfolio_id)).base_currency
    fx = await md.fx(inst.currency, currency)
    row = await _manual(session, user.id, portfolio_id)
    before = await book_gain(md, next((p for p in row.positions if p.symbol == inst.symbol), None), row.base_currency)
    held = book_buy(row, inst.symbol, body.quantity, body.price, dec(fx.rate), pay_from_cash=body.pay_from_cash)
    for name in ("stop_loss", "take_profit", "note"):
        if (value := getattr(body, name)) is not None:
            setattr(held, name, value)
    row.carried += await book_gain(md, held, row.base_currency) - before
    await session.commit()
    return await value_portfolio(md, session, row)


@router.patch("/{portfolio_id}/positions/{position_id}")
async def update_position(
    portfolio_id: uuid.UUID, position_id: uuid.UUID, body: PositionUpdate, user: CurrentUser, session: Session, md: Md
) -> PortfolioView:
    row = await _get(session, user.id, portfolio_id, lock=True)
    held = _position(row, position_id)
    fields = body.model_fields_set
    if row.kind == "paper":
        if fields & {"quantity", "avg_price"}:
            raise BookingError("Stückzahl und Kaufkurs eines Paper-Kontos ändern sich nur über Orders.")
        if "stop_loss" in fields:
            await _check_stop(session, md, row, held, body.stop_loss)
    before, gain = cost_of(held), await book_gain(md, held, row.base_currency)
    for name in fields:
        value = getattr(body, name)
        if value is None and name in ("quantity", "avg_price"):
            continue
        setattr(held, name, value)
    if row.kind == "manual":  # Korrektur der Erfassung, kein Gewinn.
        row.deposited += cost_of(held) - before
        row.carried += await book_gain(md, held, row.base_currency) - gain
    await session.commit()
    return await value_portfolio(md, session, row)


async def _check_stop(session: Session, md: Md, portfolio: Portfolio, held: Position, new: Decimal | None) -> None:
    """Ein Stop darf nachgezogen, aber nicht so weit gelockert werden, dass Überrisiko entsteht."""
    if new is None:
        raise BookingError("Der Stop-Loss eines Paper-Trades lässt sich verschieben, aber nicht entfernen.")
    if held.stop_loss is not None and new >= held.stop_loss:
        return
    view = await value_portfolio(md, session, portfolio)
    current = next(p for p in view.positions if p.id == held.id)
    risk = (
        max(0.0, ((current.price or current.avg_price) - float(new)) * current.quantity * current.fx)
        / view.equity
        * 100
    )
    limits, _ = await limits_for(session, portfolio.user_id)
    allowed = min(limits.max_risk_per_trade_pct, ABSOLUTE_MAX_RISK_PCT)
    if risk > allowed + 0.005:
        raise BookingError(
            f"Mit diesem Stop lägen {num(risk)} % des Kapitals im Risiko, erlaubt sind {num(allowed)} %."
        )


@router.post("/{portfolio_id}/positions/{position_id}/close")
async def close_position(
    portfolio_id: uuid.UUID, position_id: uuid.UUID, body: PositionClose, user: CurrentUser, session: Session, md: Md
) -> PortfolioView:
    row = await _manual(session, user.id, portfolio_id)
    held = _position(row, position_id)
    fx = await md.fx((await md.instrument(held.symbol)).currency, row.base_currency)
    book_sell(row, held, body.quantity, body.price, dec(fx.rate))
    await session.commit()
    return await value_portfolio(md, session, row)


@router.delete("/{portfolio_id}/positions/{position_id}")
async def delete_position(
    portfolio_id: uuid.UUID, position_id: uuid.UUID, user: CurrentUser, session: Session, md: Md
) -> PortfolioView:
    """Entfernt eine irrtümlich erfasste Position, ohne einen Verkauf zu buchen."""
    row = await _manual(session, user.id, portfolio_id)
    held = _position(row, position_id)
    row.deposited -= cost_of(held)
    row.carried -= await book_gain(md, held, row.base_currency)
    row.positions.remove(held)
    await session.commit()
    return await value_portfolio(md, session, row)
