import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator

from app.api.deps import Md
from app.models import AuditLog, RiskSettings
from app.quant.risk import (
    ABSOLUTE_MAX_RISK_PCT,
    Limits,
    RiskCheck,
    SizingInput,
    SizingResult,
    TradePlan,
    check_trade,
    size_position,
)
from app.security import AppSettings, CurrentUser, Session
from app.services.portfolio import limits_for, load_portfolio, open_positions, value_portfolio

router = APIRouter(prefix="/risk", tags=["risk"])

Pct = Annotated[float, Field(ge=0, le=100)]


class RiskSettingsBody(BaseModel):
    risk_per_trade_pct: float = Field(ge=0.1, le=ABSOLUTE_MAX_RISK_PCT)
    max_risk_per_trade_pct: float = Field(ge=0.1, le=ABSOLUTE_MAX_RISK_PCT)
    max_open_risk_pct: float = Field(ge=0.5, le=10)
    max_position_pct: float = Field(ge=1, le=50)
    max_crypto_pct: float = Field(ge=0, le=50)
    daily_loss_limit_pct: float = Field(ge=0.5, le=10)
    min_risk_reward: float = Field(ge=0.5, le=10)
    target_allocation: dict[Literal["stock", "etf", "crypto", "forex", "cash"], Pct]

    @model_validator(mode="after")
    def _consistent(self) -> "RiskSettingsBody":
        if self.risk_per_trade_pct > self.max_risk_per_trade_pct:
            raise ValueError("Das Standardrisiko darf nicht über dem Maximalrisiko liegen.")
        if abs(sum(self.target_allocation.values()) - 100) > 0.01:
            raise ValueError("Die Zielallokation muss zusammen 100 % ergeben.")
        return self


class CalculatorInput(BaseModel):
    direction: Literal["long", "short"] = "long"
    portfolio_id: uuid.UUID | None = None
    """Mit Depot: Kapital, Barbestand und Bestandsrisiken kommen aus dem Depot."""
    equity: float | None = Field(default=None, gt=0, le=1e9)
    currency: Literal["EUR", "CHF", "USD"] = "EUR"
    """Währung des eingegebenen Kapitals; mit Depot gilt dessen Währung."""
    symbol: str | None = None
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    target: float | None = Field(default=None, gt=0)
    risk_pct: float = Field(gt=0, le=100)
    whole_units: bool = False


class CalculatorResult(BaseModel):
    sizing: SizingResult
    check: RiskCheck | None
    """Nur bei Long mit Depot; Leerverkäufe sind im Spot-Konto nicht vorgesehen."""
    equity: float
    currency: str
    fx: float
    fx_source: str | None
    is_demo: bool


@router.get("/settings")
async def get_settings_(user: CurrentUser, session: Session) -> RiskSettingsBody:
    limits, targets = await limits_for(session, user.id)
    return RiskSettingsBody(**limits.model_dump(), target_allocation=targets)


@router.put("/settings")
async def put_settings(body: RiskSettingsBody, user: CurrentUser, session: Session) -> RiskSettingsBody:
    row = await session.get(RiskSettings, user.id)
    if row is None:
        row = RiskSettings(user_id=user.id)
        session.add(row)
    for name, value in body.model_dump().items():
        setattr(row, name, value)
    session.add(AuditLog(user_id=user.id, action="risk_settings_changed", detail=body.model_dump()))
    await session.commit()
    return body


@router.post("/calculate")
async def calculate(
    body: CalculatorInput, user: CurrentUser, session: Session, md: Md, settings: AppSettings
) -> CalculatorResult:
    limits, _ = await limits_for(session, user.id)
    cost = settings.paper_fee_pct + settings.paper_slippage_pct
    view = None
    if body.portfolio_id:
        row = await load_portfolio(session, user.id, body.portfolio_id)
        if row is None:
            raise HTTPException(404, "Depot nicht gefunden.")
        view = await value_portfolio(md, session, row)
    equity = view.equity if view else body.equity
    if not equity:
        raise HTTPException(422, "Bitte ein Depot mit Kapital wählen oder das Kapital eingeben.")
    inst = await md.instrument(body.symbol) if body.symbol else None
    currency = view.base_currency if view else body.currency
    fx = await md.fx(inst.currency, currency) if inst else None
    rate = fx.rate if fx else 1.0
    try:
        sizing = size_position(
            SizingInput(
                direction=body.direction, equity=equity, cash=view.cash if view else equity, entry=body.entry, stop=body.stop,
                target=body.target, risk_pct=body.risk_pct, fx=rate, max_position_pct=limits.max_position_pct, cost_pct=cost,
                step=1 if body.whole_units else 0.0001,
            )
        )  # fmt: skip
    except ValueError as err:
        raise HTTPException(422, str(err)) from err
    check = None
    if view and body.direction == "long" and sizing.quantity > 0:
        check = check_trade(
            TradePlan(
                symbol=body.symbol or "–", asset_class=inst.asset_class.value if inst else "stock", quantity=sizing.quantity,
                entry=body.entry, stop=body.stop, target=body.target, fx=rate, cost_pct=cost,
            ),
            equity=equity, cash=view.cash, positions=open_positions(view), limits=limits, day_pnl_pct=view.day_pnl_pct,
        )  # fmt: skip
    return CalculatorResult(
        sizing=sizing,
        check=check,
        equity=equity,
        currency=currency,
        fx=rate,
        fx_source=fx.source if fx else None,
        is_demo=bool(view and view.is_demo) or bool(fx and fx.quality == "demo"),
    )


@router.get("/defaults")
async def defaults(_: CurrentUser) -> Limits:
    return Limits()
