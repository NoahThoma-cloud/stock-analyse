"""Alarmregeln und automatische Überwachung der Bestände."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import Cache
from app.marketdata.hours import is_open
from app.marketdata.service import MarketData
from app.marketdata.types import Quote
from app.models import AlertRule, Portfolio, Position, Signal, WatchlistItem
from app.quant.signals import DETECTORS
from app.quant.text import num, price
from app.services.notify import notify
from app.services.splits import suspicious

COOLDOWN = timedelta(hours=6)


def _demo(is_demo: bool) -> str:
    return "[DEMO] " if is_demo else ""


def rule_hit(rule: AlertRule, quote: Quote) -> str | None:
    if rule.threshold is None:
        return None
    limit = float(rule.threshold)
    if rule.kind == "price_above" and quote.price >= limit:
        return f"Kurs {price(quote.price)} {quote.currency} liegt über {price(limit)}."
    if rule.kind == "price_below" and quote.price <= limit:
        return f"Kurs {price(quote.price)} {quote.currency} liegt unter {price(limit)}."
    if rule.kind == "change_pct" and quote.change_pct is not None and abs(quote.change_pct) >= limit:
        basis = "in 24 Stunden" if quote.change_basis == "24h" else "zum Vortag"
        return f"Bewegung von {num(quote.change_pct, sign=True)} % {basis}."
    return None


async def _open_markets(md: MarketData, symbols: list[str]) -> list[str]:
    """Bei geschlossenem Markt ändert sich nichts; das spart Abrufkontingent."""
    return [s for s in dict.fromkeys(symbols) if is_open(await md.instrument(s))]


def _ready(rule: AlertRule, now: datetime) -> bool:
    return rule.last_triggered_at is None or (rule.repeat and now - rule.last_triggered_at > COOLDOWN)


async def check_quotes(session: AsyncSession, md: MarketData, cache: Cache) -> None:
    now = datetime.now(UTC)
    rules = [
        r
        for r in await session.scalars(select(AlertRule).where(AlertRule.active, AlertRule.kind != "signal"))
        if r.symbol and _ready(r, now)
    ]
    quotes, _ = await md.quotes(await _open_markets(md, [r.symbol for r in rules if r.symbol]))
    for rule in rules:
        quote = quotes.get(rule.symbol or "")
        # Veraltete Kurse dürfen keinen Alarm auslösen.
        if quote is None or quote.stale or not (message := rule_hit(rule, quote)):
            continue
        if await suspicious(session, await md.instrument(quote.symbol), quote):
            continue
        rule.last_triggered_at, rule.active = now, rule.repeat
        await notify(
            session,
            cache,
            rule.user_id,
            "price",
            f"{_demo(quote.quality == 'demo')}Kursalarm {rule.symbol}",
            message,
            symbol=rule.symbol,
            severity="warning",
        )
    await session.commit()


async def check_manual_stops(session: AsyncSession, md: MarketData, cache: Cache) -> None:
    """In selbst gepflegten Depots wird nur gewarnt, nie verkauft. Höchstens einmal je Tag und Marke."""
    rows = list(
        await session.execute(
            select(Position, Portfolio.user_id, Portfolio.name)
            .join(Portfolio)
            .where(Portfolio.kind == "manual", Position.stop_loss.is_not(None) | Position.take_profit.is_not(None))
        )
    )
    quotes, _ = await md.quotes(await _open_markets(md, [p.symbol for p, _, _ in rows]))
    for position, user_id, name in rows:
        quote = quotes.get(position.symbol)
        if quote is None or quote.stale:
            continue
        hit = None
        if position.stop_loss is not None and quote.price <= float(position.stop_loss):
            hit = ("stop", "Stop-Loss erreicht", float(position.stop_loss), "critical")
        elif position.take_profit is not None and quote.price >= float(position.take_profit):
            hit = ("target", "Kursziel erreicht", float(position.take_profit), "success")
        if hit is None or await suspicious(session, await md.instrument(position.symbol), quote):
            continue
        if not await cache.redis.set(f"warned:{position.id}:{hit[0]}", "1", nx=True, ex=86400):
            continue
        await notify(
            session,
            cache,
            user_id,
            "position",
            f"{_demo(quote.quality == 'demo')}{hit[1]}: {position.symbol}",
            f"Kurs {price(quote.price)} {quote.currency}, Marke {price(hit[2])} im Depot „{name}“. Es wurde nichts verkauft.",
            symbol=position.symbol,
            severity=hit[3],
        )
    await session.commit()


async def announce_signals(session: AsyncSession, cache: Cache, signals: list[Signal]) -> None:
    """Meldet neue Signale an Benutzer mit passender Regel (Symbol oder gesamte Watchlist)."""
    rules = list(await session.scalars(select(AlertRule).where(AlertRule.active, AlertRule.kind == "signal")))
    if not rules or not signals:
        return
    watch: dict = {}
    for user_id, symbol in await session.execute(select(WatchlistItem.user_id, WatchlistItem.symbol)):
        watch.setdefault(user_id, set()).add(symbol)
    sent = set()
    for rule in rules:
        for s in signals:
            relevant = s.symbol == rule.symbol if rule.symbol else s.symbol in watch.get(rule.user_id, set())
            if (
                not relevant
                or s.quality < float(rule.threshold or 0)
                or (rule.timeframe and rule.timeframe != s.timeframe)
            ):
                continue
            if (rule.user_id, s.id) in sent:
                continue
            sent.add((rule.user_id, s.id))
            rule.last_triggered_at = datetime.now(UTC)
            arrow = {"long": "bullisch", "short": "bärisch"}.get(s.direction, "neutral")
            await notify(
                session,
                cache,
                rule.user_id,
                "signal",
                f"{_demo(s.is_demo)}{s.symbol} {s.timeframe}: {DETECTORS[s.kind][0]} ({arrow})",
                f"{s.data['reason']} Signalqualität {s.quality}/100. Kein sicherer Gewinn, Risiko prüfen.",
                symbol=s.symbol,
            )
    await session.commit()
