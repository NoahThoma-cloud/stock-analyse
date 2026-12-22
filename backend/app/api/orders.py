import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from app.api.deps import CacheDep, Md
from app.marketdata.hours import is_open
from app.marketdata.types import Quote
from app.models import Order, Portfolio
from app.quant.risk import RiskCheck
from app.security import AppSettings, CurrentUser, Session
from app.services.orders import confirm, prepare
from app.services.portfolio import load_portfolio

router = APIRouter(prefix="/orders", tags=["orders"])

Amount = Annotated[Decimal, Field(gt=0, le=Decimal(1_000_000_000))]


class OrderInput(BaseModel):
    portfolio_id: uuid.UUID
    symbol: str
    side: Literal["buy", "sell"]
    type: Literal["market", "limit", "stop"] = "market"
    quantity: Amount
    limit_price: Amount | None = None
    stop_loss: Amount | None = None
    take_profit: Amount | None = None
    broker: Literal["paper", "live"] = "paper"

    @model_validator(mode="after")
    def _prices(self) -> "OrderInput":
        if (self.type == "market") == (self.limit_price is not None):
            raise ValueError("Limit- und Stop-Orders benötigen einen Preis, Market-Orders keinen.")
        return self


class OrderOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    portfolio_id: uuid.UUID
    broker: str
    symbol: str
    side: Literal["buy", "sell"]
    type: Literal["market", "limit", "stop"]
    quantity: float
    limit_price: float | None
    stop_loss: float | None
    take_profit: float | None
    status: Literal["pending_confirmation", "open", "filled", "cancelled", "rejected", "expired"]
    reason: str | None
    risk_check: RiskCheck | None
    created_at: datetime
    expires_at: datetime | None
    filled_at: datetime | None
    fill_price: float | None
    fee: float | None
    realized_pnl: float | None
    data_quality: str | None


class OrderPreview(BaseModel):
    order: OrderOut
    quote: Quote
    currency: str
    estimated_value: float
    estimated_fee: float
    market_open: bool


@router.get("")
async def list_orders(
    user: CurrentUser,
    session: Session,
    portfolio_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[OrderOut]:
    query = select(Order).join(Portfolio).where(Portfolio.user_id == user.id, Order.status != "pending_confirmation")
    if portfolio_id:
        query = query.where(Order.portfolio_id == portfolio_id)
    return [
        OrderOut.model_validate(o) for o in await session.scalars(query.order_by(Order.created_at.desc()).limit(limit))
    ]


@router.post("", status_code=201)
async def preview_order(
    body: OrderInput, user: CurrentUser, session: Session, md: Md, settings: AppSettings
) -> OrderPreview:
    """Schritt 1: prüft die Order und legt sie zur Bestätigung vor. Es wird noch nichts ausgeführt."""
    portfolio = await load_portfolio(session, user.id, body.portfolio_id)
    if portfolio is None:
        raise HTTPException(404, "Depot nicht gefunden.")
    order, quote = await prepare(md, session, settings, portfolio, Order(**body.model_dump(exclude={"portfolio_id"})))
    await session.commit()
    inst = await md.instrument(body.symbol)
    fx = await md.fx(inst.currency, portfolio.base_currency)
    value = float(order.quantity) * float(order.limit_price or quote.price) * fx.rate
    return OrderPreview(
        order=OrderOut.model_validate(order),
        quote=quote,
        currency=inst.currency,
        estimated_value=value,
        estimated_fee=value * settings.paper_fee_pct / 100,
        market_open=is_open(inst),
    )


@router.post("/{order_id}/confirm")
async def confirm_order(
    order_id: uuid.UUID, user: CurrentUser, session: Session, md: Md, settings: AppSettings, cache: CacheDep
) -> OrderOut:
    """Schritt 2: ausdrückliche Bestätigung. Erst jetzt darf ausgeführt werden."""
    order = await confirm(md, cache, session, settings, user.id, order_id)
    await session.commit()
    return OrderOut.model_validate(order)


@router.post("/{order_id}/cancel")
async def cancel_order(order_id: uuid.UUID, user: CurrentUser, session: Session) -> OrderOut:
    order = await session.scalar(
        select(Order)
        .join(Portfolio)
        .where(Order.id == order_id, Portfolio.user_id == user.id)
        .with_for_update(of=Order)
    )
    if order is None:
        raise HTTPException(404, "Order nicht gefunden.")
    if order.status not in ("open", "pending_confirmation"):
        raise HTTPException(409, "Diese Order ist bereits abgeschlossen.")
    order.status, order.reason = "cancelled", "Vom Benutzer storniert."
    await session.commit()
    return OrderOut.model_validate(order)
