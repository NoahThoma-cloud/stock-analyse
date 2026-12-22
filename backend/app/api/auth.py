from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select, text

from app.api.deps import CacheDep
from app.marketdata.instruments import DEFAULT_WATCHLIST
from app.models import AuditLog, Portfolio, RiskSettings, User, WatchlistItem
from app.security import (
    COOKIE,
    AppSettings,
    CurrentUser,
    Session,
    create_token,
    hash_password,
    set_session_cookie,
    user_from_token,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])

Email = Annotated[
    str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
]
Password = Annotated[str, StringConstraints(min_length=10, max_length=200)]


class AuthStatus(BaseModel):
    authenticated: bool
    email: str | None = None
    setup_required: bool
    registration_open: bool


class Credentials(BaseModel):
    email: Email
    password: Annotated[str, StringConstraints(max_length=200)]


class SetupInput(BaseModel):
    email: Email
    password: Password
    starting_capital: Decimal = Field(default=Decimal(5000), ge=100, le=1_000_000)
    currency: Literal["EUR", "CHF", "USD"] = "EUR"


class PasswordChange(BaseModel):
    current: str
    new: Password


@router.get("/status")
async def auth_status(request: Request, session: Session, settings: AppSettings) -> AuthStatus:
    user = await user_from_token(request.cookies.get(COOKIE), session, settings)
    empty = await session.scalar(select(func.count()).select_from(User)) == 0
    return AuthStatus(
        authenticated=user is not None,
        email=user.email if user else None,
        setup_required=empty,
        registration_open=empty or settings.allow_registration,
    )


@router.post("/register", status_code=201)
async def register(
    body: SetupInput, request: Request, response: Response, session: Session, settings: AppSettings, cache: CacheDep
) -> AuthStatus:
    await _limit(cache, request, "register", 10, 3600)
    # Verhindert, dass zwei gleichzeitige Anfragen beide als „erster Benutzer“ durchgehen.
    await session.execute(text("select pg_advisory_xact_lock(4242)"))
    if await session.scalar(select(func.count()).select_from(User)) and not settings.allow_registration:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Die Registrierung ist geschlossen.")
    if await session.scalar(select(User.id).where(User.email == body.email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Diese Adresse ist bereits registriert.")
    user = User(email=body.email, password_hash=hash_password(body.password))
    session.add(user)
    await session.flush()
    session.add(RiskSettings(user_id=user.id))
    session.add_all(WatchlistItem(user_id=user.id, symbol=s, position=i) for i, s in enumerate(DEFAULT_WATCHLIST))
    session.add(
        Portfolio(
            user_id=user.id,
            name="Paper-Konto",
            kind="paper",
            base_currency=body.currency,
            cash=body.starting_capital,
            deposited=body.starting_capital,
        )
    )
    session.add(AuditLog(user_id=user.id, action="register", detail={}))
    await session.commit()
    set_session_cookie(response, create_token(user, settings), settings)
    return AuthStatus(
        authenticated=True, email=user.email, setup_required=False, registration_open=settings.allow_registration
    )


@router.post("/login")
async def login(
    body: Credentials, request: Request, response: Response, session: Session, settings: AppSettings, cache: CacheDep
) -> AuthStatus:
    await _limit(cache, request, "login", 20, 900)
    if not await cache.hit(f"login:{body.email}", 8, 900):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Zu viele Versuche. Bitte in 15 Minuten erneut probieren."
        )
    user = await session.scalar(select(User).where(User.email == body.email))
    if not verify_password(body.password, user.password_hash if user else None) or user is None:
        session.add(AuditLog(user_id=user.id if user else None, action="login_failed", detail={}))
        await session.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "E-Mail oder Passwort ist falsch.")
    session.add(AuditLog(user_id=user.id, action="login", detail={}))
    await session.commit()
    set_session_cookie(response, create_token(user, settings), settings)
    return AuthStatus(
        authenticated=True, email=user.email, setup_required=False, registration_open=settings.allow_registration
    )


@router.post("/logout", status_code=204)
async def logout(user: CurrentUser, response: Response, session: Session) -> None:
    """Beendet alle Sitzungen dieses Benutzers."""
    user.token_version += 1
    await session.commit()
    response.delete_cookie(COOKIE, path="/")


@router.post("/password", status_code=204)
async def change_password(
    body: PasswordChange, user: CurrentUser, response: Response, session: Session, settings: AppSettings
) -> None:
    if not verify_password(body.current, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Das aktuelle Passwort ist falsch.")
    user.password_hash = hash_password(body.new)
    user.token_version += 1
    session.add(AuditLog(user_id=user.id, action="password_changed", detail={}))
    await session.commit()
    set_session_cookie(response, create_token(user, settings), settings)


async def _limit(cache: CacheDep, request: Request, action: str, limit: int, window: int) -> None:
    client = request.client.host if request.client else "unknown"
    if not await cache.hit(f"{action}:ip:{client}", limit, window):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Zu viele Anfragen. Bitte später erneut probieren.")
