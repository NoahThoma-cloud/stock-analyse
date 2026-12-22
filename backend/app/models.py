"""Datenbankmodelle. Geldbeträge und Stückzahlen sind `Numeric`, nie Float."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

Money = Numeric(20, 6)
Qty = Numeric(28, 10)
Price = Numeric(24, 10)


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    type_annotation_map = {  # noqa: RUF012
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[Any]: JSONB,
        uuid.UUID: UUID(as_uuid=True),
    }


class IdMixin:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=text("now()"))


class User(IdMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    """Erhöhen macht alle bestehenden Sitzungen ungültig (Logout, Passwortwechsel)."""
    risk: Mapped["RiskSettings"] = relationship(back_populates="user", cascade="all, delete-orphan")


class RiskSettings(Base):
    __tablename__ = "risk_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    risk_per_trade_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0.75"))
    max_risk_per_trade_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("1.00"))
    max_open_risk_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("5.00"))
    max_position_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("20.00"))
    max_crypto_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("20.00"))
    daily_loss_limit_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("3.00"))
    min_risk_reward: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("1.50"))
    target_allocation: Mapped[dict[str, Any]] = mapped_column(
        default=lambda: {"stock": 35, "etf": 45, "crypto": 10, "forex": 0, "cash": 10}
    )
    user: Mapped[User] = relationship(back_populates="risk")


class Instrument(Base):
    """Vom Benutzer über die Suche ergänzte Instrumente; der Grundstock liegt im Code."""

    __tablename__ = "instruments"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    data: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=text("now()"))


class WatchlistItem(IdMixin, Base):
    __tablename__ = "watchlist_items"
    __table_args__ = (UniqueConstraint("user_id", "symbol"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(32))
    position: Mapped[int] = mapped_column(Integer, default=0)


class Portfolio(IdMixin, Base):
    __tablename__ = "portfolios"
    __table_args__ = (
        CheckConstraint("kind in ('manual','paper')", name="ck_portfolio_kind"),
        CheckConstraint("cash >= 0", name="ck_portfolio_cash"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(10))
    """manual: selbst gepflegtes Depot · paper: simuliertes Konto, nur über Orders veränderbar."""
    base_currency: Mapped[str] = mapped_column(String(3), default="EUR")
    cash: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    deposited: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    """Summe aller Einzahlungen abzüglich Auszahlungen – Basis der Gesamtrendite."""
    carried: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    """Buchgewinn, den nacherfasste Bestände schon mitbrachten. Er gehört nicht zum Verlauf in Atlas."""
    realized_pnl: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    positions: Mapped[list["Position"]] = relationship(
        back_populates="portfolio", cascade="all, delete-orphan", order_by="Position.created_at"
    )


class Position(IdMixin, Base):
    __tablename__ = "positions"
    __table_args__ = (
        UniqueConstraint("portfolio_id", "symbol"),
        CheckConstraint("quantity > 0", name="ck_position_qty"),
        CheckConstraint("avg_price > 0", name="ck_position_price"),
    )

    portfolio_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(32))
    quantity: Mapped[Decimal] = mapped_column(Qty)
    avg_price: Mapped[Decimal] = mapped_column(Price)
    """Durchschnittskurs in der Handelswährung des Instruments."""
    avg_fx: Mapped[Decimal] = mapped_column(Price, default=Decimal(1))
    """Umrechnungskurs Handelswährung → Basiswährung zum Kaufzeitpunkt."""
    stop_loss: Mapped[Decimal | None] = mapped_column(Price)
    take_profit: Mapped[Decimal | None] = mapped_column(Price)
    opened_at: Mapped[datetime] = mapped_column(default=utcnow)
    note: Mapped[str | None] = mapped_column(Text)
    portfolio: Mapped[Portfolio] = relationship(back_populates="positions")


class Order(IdMixin, Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("side in ('buy','sell')", name="ck_order_side"),
        CheckConstraint("type in ('market','limit','stop')", name="ck_order_type"),
        CheckConstraint(
            "status in ('pending_confirmation','open','filled','cancelled','rejected','expired')",
            name="ck_order_status",
        ),
        CheckConstraint("quantity > 0", name="ck_order_qty"),
        Index("ix_orders_open", "status", postgresql_where=text("status = 'open'")),
    )

    portfolio_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"), index=True)
    broker: Mapped[str] = mapped_column(String(20), default="paper")
    symbol: Mapped[str] = mapped_column(String(32))
    side: Mapped[str] = mapped_column(String(4))
    type: Mapped[str] = mapped_column(String(6))
    quantity: Mapped[Decimal] = mapped_column(Qty)
    limit_price: Mapped[Decimal | None] = mapped_column(Price)
    stop_loss: Mapped[Decimal | None] = mapped_column(Price)
    take_profit: Mapped[Decimal | None] = mapped_column(Price)
    status: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str | None] = mapped_column(Text)
    risk_check: Mapped[dict[str, Any] | None]
    confirmed_at: Mapped[datetime | None]
    expires_at: Mapped[datetime | None]
    filled_at: Mapped[datetime | None]
    fill_price: Mapped[Decimal | None] = mapped_column(Price)
    fill_fx: Mapped[Decimal | None] = mapped_column(Price)
    fee: Mapped[Decimal | None] = mapped_column(Money)
    realized_pnl: Mapped[Decimal | None] = mapped_column(Money)
    data_quality: Mapped[str | None] = mapped_column(String(12))


class PortfolioSnapshot(IdMixin, Base):
    """Tatsächlich gemessener Depotwert, Basis für Drawdown und Tagesperformance."""

    __tablename__ = "portfolio_snapshots"
    __table_args__ = (Index("ix_snapshots_portfolio_time", "portfolio_id", "taken_at"),)

    portfolio_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"))
    taken_at: Mapped[datetime] = mapped_column(default=utcnow)
    equity: Mapped[Decimal] = mapped_column(Money)
    flows: Mapped[Decimal] = mapped_column(Money)
    """Bis dahin zugeflossener Wert: Einzahlungen plus mitgebrachter Buchgewinn."""
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)


class Signal(IdMixin, Base):
    __tablename__ = "signals"
    __table_args__ = (
        UniqueConstraint("symbol", "timeframe", "kind", "bar_time", "source"),
        Index("ix_signals_created", "created_at"),
    )

    symbol: Mapped[str] = mapped_column(String(32), index=True)
    timeframe: Mapped[str] = mapped_column(String(4))
    kind: Mapped[str] = mapped_column(String(32))
    direction: Mapped[str] = mapped_column(String(8))
    bar_time: Mapped[datetime]
    quality: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(24))
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    data: Mapped[dict[str, Any]]


class PriceAnchor(Base):
    """Letzte bekannte Schlusskurse je Aktie. Weichen dieselben Tage später ab, gab es einen Aktiensplit."""

    __tablename__ = "price_anchors"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    source: Mapped[str] = mapped_column(String(24))
    closes: Mapped[dict[str, Any]]
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=text("now()"))


class StockSplit(IdMixin, Base):
    __tablename__ = "stock_splits"
    __table_args__ = (UniqueConstraint("symbol", "effective_at"),)

    symbol: Mapped[str] = mapped_column(String(32))
    factor: Mapped[Decimal] = mapped_column(Price)
    """Neue Stücke je alter Aktie: 10 bei einem Split 10:1, 0,1 bei einer Zusammenlegung."""
    effective_at: Mapped[datetime]


class AlertRule(IdMixin, Base):
    __tablename__ = "alert_rules"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str | None] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(24))
    threshold: Mapped[Decimal | None] = mapped_column(Price)
    timeframe: Mapped[str | None] = mapped_column(String(4))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    repeat: Mapped[bool] = mapped_column(Boolean, default=False)
    last_triggered_at: Mapped[datetime | None]


class Notification(IdMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_user_time", "user_id", "created_at"),
        UniqueConstraint("user_id", "ref", name="uq_notifications_ref"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(24))
    severity: Mapped[str] = mapped_column(String(10), default="info")
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    symbol: Mapped[str | None] = mapped_column(String(32))
    url: Mapped[str | None] = mapped_column(Text)
    ref: Mapped[str | None] = mapped_column(String(120))
    """Gegenstand des Hinweises. Dieselbe Meldung erreicht einen Benutzer nur einmal."""
    read_at: Mapped[datetime | None]


class Analysis(IdMixin, Base):
    __tablename__ = "analyses"
    __table_args__ = (Index("ix_analyses_user_time", "user_id", "created_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(12))
    symbols: Mapped[list[Any]]
    question: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10))
    engine: Mapped[str] = mapped_column(String(10))
    """claude: KI-Analyse · quant: regelbasierter Bericht ohne KI."""
    model: Mapped[str | None] = mapped_column(String(80))
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    report: Mapped[dict[str, Any] | None]
    sources: Mapped[list[Any] | None]
    usage: Mapped[dict[str, Any] | None]
    error: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime | None]


class AuditLog(IdMixin, Base):
    __tablename__ = "audit_log"

    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    action: Mapped[str] = mapped_column(String(48))
    detail: Mapped[dict[str, Any]] = mapped_column(default=dict)
