import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select, update

from app.api.deps import Md
from app.marketdata.types import Timeframe
from app.models import AlertRule, Notification
from app.security import CurrentUser, Session

router = APIRouter(tags=["alerts"])

Kind = Literal["price_above", "price_below", "change_pct", "signal"]


class AlertInput(BaseModel):
    kind: Kind
    symbol: str | None = None
    threshold: Decimal = Field(ge=0, le=1_000_000_000)
    """Kursmarke, Prozentbewegung oder Mindest-Signalqualität."""
    timeframe: Timeframe | None = None
    repeat: bool = False

    @model_validator(mode="after")
    def _shape(self) -> "AlertInput":
        if self.kind != "signal" and not self.symbol:
            raise ValueError("Kursalarme benötigen ein Symbol.")
        if self.kind == "signal" and self.threshold > 100:
            raise ValueError("Die Signalqualität liegt zwischen 0 und 100.")
        if self.kind != "signal" and self.threshold <= 0:
            raise ValueError("Die Schwelle muss größer als 0 sein.")
        return self


class AlertOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    kind: Kind
    symbol: str | None
    threshold: float
    timeframe: Timeframe | None
    active: bool
    repeat: bool
    last_triggered_at: datetime | None
    created_at: datetime


class AlertToggle(BaseModel):
    active: bool


class NotificationOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    kind: str
    severity: str
    title: str
    body: str
    symbol: str | None
    url: str | None
    created_at: datetime
    read_at: datetime | None


class NotificationList(BaseModel):
    unread: int
    items: list[NotificationOut]


async def _own(session: Session, user_id: uuid.UUID, alert_id: uuid.UUID) -> AlertRule:
    row = await session.scalar(select(AlertRule).where(AlertRule.id == alert_id, AlertRule.user_id == user_id))
    if row is None:
        raise HTTPException(404, "Alarm nicht gefunden.")
    return row


@router.get("/alerts")
async def list_alerts(user: CurrentUser, session: Session) -> list[AlertOut]:
    rows = await session.scalars(
        select(AlertRule).where(AlertRule.user_id == user.id).order_by(AlertRule.created_at.desc())
    )
    return [AlertOut.model_validate(r) for r in rows]


@router.post("/alerts", status_code=201)
async def create_alert(body: AlertInput, user: CurrentUser, session: Session, md: Md) -> AlertOut:
    if body.symbol:
        await md.register(body.symbol)
    if (
        await session.scalar(select(func.count()).select_from(AlertRule).where(AlertRule.user_id == user.id)) or 0
    ) >= 100:
        raise HTTPException(409, "Es sind höchstens 100 Alarme möglich.")
    data = body.model_dump()
    data["timeframe"] = body.timeframe.value if body.timeframe else None
    data["repeat"] = body.repeat or body.kind == "signal"
    row = AlertRule(user_id=user.id, **data)
    session.add(row)
    await session.commit()
    return AlertOut.model_validate(row)


@router.patch("/alerts/{alert_id}")
async def toggle_alert(alert_id: uuid.UUID, body: AlertToggle, user: CurrentUser, session: Session) -> AlertOut:
    row = await _own(session, user.id, alert_id)
    row.active = body.active
    if body.active:
        row.last_triggered_at = None
    await session.commit()
    return AlertOut.model_validate(row)


@router.delete("/alerts/{alert_id}", status_code=204)
async def delete_alert(alert_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    await session.delete(await _own(session, user.id, alert_id))
    await session.commit()


@router.get("/notifications")
async def list_notifications(
    user: CurrentUser, session: Session, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> NotificationList:
    mine = Notification.user_id == user.id
    rows = await session.scalars(select(Notification).where(mine).order_by(Notification.created_at.desc()).limit(limit))
    unread = await session.scalar(
        select(func.count()).select_from(Notification).where(mine, Notification.read_at.is_(None))
    )
    return NotificationList(unread=unread or 0, items=[NotificationOut.model_validate(r) for r in rows])


@router.post("/notifications/read", status_code=204)
async def mark_read(user: CurrentUser, session: Session) -> None:
    await session.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
    )
    await session.commit()
