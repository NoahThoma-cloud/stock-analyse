"""Persönlicher Nachrichtenüberblick: Was ist für die eigenen Aktien wichtig, und wann kommen die nächsten Zahlen?"""

import asyncio
import uuid
from datetime import UTC, date, datetime, timedelta

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import Cache
from app.db import Database
from app.marketdata.newsdesk import IMPORTANT, freshness, merge, spread
from app.marketdata.service import MarketData
from app.marketdata.types import AssetClass, CompanyEvents, DataError, NewsItem
from app.models import Portfolio, Position, WatchlistItem
from app.services.notify import notify

PER_SYMBOL = 5
HELD_BONUS = 12
HORIZON = 75
"""Tage, für die Berichtstermine angezeigt werden."""
MONTHS = [
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
]
DAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]


class ReportDate(CompanyEvents):
    name: str
    held: bool
    days: int
    """Tage bis zum Termin."""


class MyNews(BaseModel):
    items: list[NewsItem]
    reports: list[ReportDate]
    held: list[str]
    watched: list[str]
    names: dict[str, str]
    gaps: list[str]
    """Werte, zu denen gerade keine Quelle antwortet."""
    undated: list[str]
    """Aktien, zu denen keine Quelle den nächsten Berichtstermin kennt."""


def day_text(day: date) -> str:
    return f"{DAYS[day.weekday()]}, {day.day}. {MONTHS[day.month - 1]}"


async def own_symbols(session: AsyncSession, user_id: uuid.UUID) -> tuple[list[str], list[str]]:
    """(gehaltene, nur beobachtete) Werte, die größte Position zuerst."""
    held = await session.scalars(
        select(Position.symbol)
        .join(Portfolio)
        .where(Portfolio.user_id == user_id)
        .order_by((Position.quantity * Position.avg_price * Position.avg_fx).desc())
    )
    mine = list(dict.fromkeys(held))
    watched = await session.scalars(
        select(WatchlistItem.symbol).where(WatchlistItem.user_id == user_id).order_by(WatchlistItem.position)
    )
    return mine, [s for s in watched if s not in mine]


async def my_news(md: MarketData, held: list[str], watched: list[str], limit: int = 40) -> MyNews:
    names: dict[str, str] = {}
    companies: list[str] = []
    readable: list[str] = []
    for symbol in [*held, *watched]:
        inst = await md.instrument(symbol)
        if inst.asset_class is AssetClass.FOREX:
            continue
        names[symbol] = inst.name
        readable.append(symbol)
        if inst.asset_class is AssetClass.STOCK:
            companies.append(symbol)

    async def items_of(symbol: str) -> list[NewsItem] | None:
        try:
            return await md.news(symbol, PER_SYMBOL)
        except DataError:
            return None

    async def report_of(symbol: str) -> CompanyEvents | None:
        try:
            return await md.events(symbol)
        except DataError:
            return None

    found, events = await asyncio.gather(
        asyncio.gather(*(items_of(s) for s in readable)), asyncio.gather(*(report_of(s) for s in companies))
    )
    now, today = datetime.now(UTC), datetime.now(UTC).date()
    pool = [n for items in found for n in items or [] if now - n.published_at < timedelta(days=14)]

    def rank(item: NewsItem) -> float:
        return freshness(item, now) + (HELD_BONUS if set(item.symbols) & set(held) else 0)

    reports = [
        ReportDate(**e.model_dump(), name=names[e.symbol], held=e.symbol in held, days=(e.next_report - today).days)
        for e in events
        if e and e.next_report and today <= e.next_report <= today + timedelta(days=HORIZON)
    ]
    return MyNews(
        items=spread(merge(pool), rank)[:limit],
        reports=sorted(reports, key=lambda r: (r.days, not r.held)),
        held=[s for s in held if s in names],
        watched=[s for s in watched if s in names],
        names=names,
        gaps=[s for s, items in zip(readable, found, strict=True) if items is None],
        undated=[s for s, e in zip(companies, events, strict=True) if e is None or e.next_report is None],
    )


async def announce_news(db: Database, md: MarketData, cache: Cache) -> None:
    """Hinweise auf wichtige Meldungen und nahe Quartalszahlen – nur zu Werten im Depot, je Anlass einmal."""
    async with db.session() as session:
        users = list(await session.scalars(select(Portfolio.user_id).join(Position).distinct()))
    for user_id in users:
        async with db.session() as session:
            held, _ = await own_symbols(session, user_id)
            overview = await my_news(md, held, [])
            now = datetime.now(UTC)
            # Ein Hinweis je Wert, Thema und Tag: Über ein Ereignis berichten oft ein Dutzend Medien.
            stories: dict[str, tuple[str, NewsItem]] = {}
            for item in overview.items:
                symbol = next((s for s in item.symbols if s in held), None)
                fresh = now - item.published_at < timedelta(hours=24)
                if symbol and fresh and item.importance >= IMPORTANT and not item.is_demo:
                    stories.setdefault(f"news:{symbol}:{item.topic}:{item.published_at:%Y-%m-%d}", (symbol, item))
            for ref, (symbol, item) in reversed(stories.items()):
                await notify(
                    session,
                    cache,
                    user_id,
                    "news",
                    item.title,
                    " ".join(filter(None, [item.note, f"Quelle: {item.source}."])),
                    symbol=symbol,
                    url=item.url,
                    severity="warning" if item.topic == "distress" else "info",
                    ref=ref,
                )
            for r in overview.reports:
                if r.next_report is None or r.days > (7 if r.estimated else 3):
                    continue
                when = (
                    f"voraussichtlich um {day_text(r.next_report)}" if r.estimated else f"am {day_text(r.next_report)}"
                )
                await notify(
                    session,
                    cache,
                    user_id,
                    "earnings",
                    f"{r.name}: Quartalszahlen stehen an",
                    f"{when[0].upper()}{when[1:]} ({r.basis}). Der Kurs kann danach mit einer Lücke eröffnen. "
                    "Ein Stop-Loss verkauft dann erst zum nächsten Kurs, nicht zur gesetzten Marke.",
                    symbol=r.symbol,
                    severity="warning",
                    ref=f"earnings:{r.symbol}:{r.next_report:%Y-%m}",
                )
            await session.commit()
