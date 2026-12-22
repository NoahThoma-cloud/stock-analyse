import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import CacheDep, Md
from app.marketdata.types import Timeframe
from app.models import Signal, WatchlistItem
from app.quant.signals import SignalResult
from app.security import AppSettings, CurrentUser, Session
from app.services.scanner import scan_symbol, store

router = APIRouter(prefix="/signals", tags=["scanner"])


class SignalOut(SignalResult):
    id: uuid.UUID | None = None
    name: str
    asset_class: str
    detected_at: datetime
    is_demo: bool


class ScanResult(BaseModel):
    signals: list[SignalOut]
    errors: list[str]


@router.get("")
async def list_signals(
    user: CurrentUser,
    session: Session,
    md: Md,
    settings: AppSettings,
    scope: Literal["all", "watchlist"] = "all",
    symbol: str | None = None,
    timeframe: Timeframe | None = None,
    direction: Literal["long", "short", "neutral"] | None = None,
    min_quality: Annotated[int, Query(ge=0, le=100)] = 0,
    limit: Annotated[int, Query(ge=1, le=300)] = 100,
) -> list[SignalOut]:
    query = select(Signal).where(Signal.bar_time > datetime.now(UTC) - timedelta(hours=settings.signal_ttl_hours))
    if scope == "watchlist":
        query = query.where(Signal.symbol.in_(select(WatchlistItem.symbol).where(WatchlistItem.user_id == user.id)))
    if symbol:
        query = query.where(Signal.symbol == symbol)
    if timeframe:
        query = query.where(Signal.timeframe == timeframe.value)
    if direction:
        query = query.where(Signal.direction == direction)
    query = (
        query.where(Signal.quality >= min_quality).order_by(Signal.bar_time.desc(), Signal.quality.desc()).limit(limit)
    )
    out = []
    for row in await session.scalars(query):
        inst = await md.instrument(row.symbol)
        # Nach einem Wechsel des Datenmodus keine Signale aus der jeweils anderen Datenwelt zeigen.
        if row.is_demo != md.uses_demo(inst):
            continue
        out.append(
            SignalOut(
                **row.data,
                id=row.id,
                name=inst.name,
                asset_class=inst.asset_class,
                detected_at=row.created_at,
                is_demo=row.is_demo,
            )
        )
    return out


@router.post("/scan/{symbol}")
async def scan_now(
    symbol: str, user: CurrentUser, session: Session, md: Md, settings: AppSettings, cache: CacheDep
) -> ScanResult:
    """Sofortiger Scan eines Werts auf allen konfigurierten Zeiteinheiten."""
    if not await cache.hit(f"scan:{user.id}", 20, 60):
        raise HTTPException(429, "Bitte kurz warten, bevor du erneut scannst.")
    inst = await md.instrument(symbol)
    found, errors = await scan_symbol(md, symbol, [Timeframe(t) for t in settings.scan_timeframes])
    await store(session, found)
    await session.commit()
    now = datetime.now(UTC)
    demo = md.uses_demo(inst)
    return ScanResult(
        signals=[
            SignalOut(**s.model_dump(), name=inst.name, asset_class=inst.asset_class, detected_at=now, is_demo=demo)
            for s in found
        ],
        errors=errors,
    )
