"""Nachrichten aus öffentlichen RSS-Feeds ohne API-Schlüssel: Notenbanken für den Markt, Suchfeeds je Aktie.

Feeds je Aktie enthalten Platzhalter: `{symbol}` gilt nur für US-Notierungen, `{query}` ist der Firmenname.
"""

import asyncio
import html
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from textwrap import shorten
from urllib.parse import quote_plus

import httpx
from defusedxml import ElementTree

from app.logging import log
from app.marketdata.types import (
    AssetClass,
    Capability,
    DataUnavailable,
    Instrument,
    NewsItem,
    Provider,
    ProviderError,
)

_TAGS = re.compile(r"<[^>]+>")


def _clean(text: str | None, limit: int) -> str | None:
    if not text:
        return None
    return shorten(html.unescape(_TAGS.sub(" ", text)), limit, placeholder=" …") or None


class RssProvider(Provider):
    name = "rss"
    label = "Nachrichten (RSS)"

    def __init__(self, client: httpx.AsyncClient, feeds: list[tuple[str, str]]) -> None:
        self.client = client
        self.feeds = [f for f in feeds if "{" not in f[1]]
        self.stock_feeds = [f for f in feeds if "{" in f[1]]

    @property
    def has_market_news(self) -> bool:
        return bool(self.feeds)

    def _targets(self, inst: Instrument) -> list[tuple[str, str]]:
        """Adressen für dieses Instrument. Übertragen wird nur der Name des Wertpapiers."""
        if inst.asset_class is AssetClass.FOREX:
            return []
        kind = {AssetClass.STOCK: "Aktie", AssetClass.ETF: "ETF"}.get(inst.asset_class, "Kurs")
        query = quote_plus(f'"{inst.name.split(" (")[0]}" {kind}')
        out = []
        for name, url in self.stock_feeds:
            if "{symbol}" in url and (inst.currency != "USD" or inst.asset_class is AssetClass.CRYPTO):
                continue
            out.append((name, url.replace("{symbol}", quote_plus(inst.symbol)).replace("{query}", query)))
        return out

    def supports(self, inst: Instrument, cap: Capability) -> bool:
        return cap is Capability.NEWS and bool(self._targets(inst))

    async def _feed(self, name: str, url: str) -> list[NewsItem]:
        response = await self.client.get(url, headers={"Accept": "application/rss+xml, application/xml, text/xml"})
        response.raise_for_status()
        items = []
        for node in ElementTree.fromstring(response.content).iter("item"):
            title, link, stamp = _clean(node.findtext("title"), 280), node.findtext("link"), node.findtext("pubDate")
            if not title or not stamp:
                continue
            try:
                published = parsedate_to_datetime(stamp)
            except ValueError:
                continue
            # Sammelfeeds nennen das eigentliche Medium in <source> und hängen es an die Überschrift an.
            outlet = _clean(node.findtext("source"), 60)
            summary = _clean(node.findtext("description"), 300)
            if outlet:
                title, summary = title.removesuffix(f" - {outlet}"), None
            items.append(
                NewsItem(
                    title=title,
                    url=link.strip() if link and link.strip().startswith("https://") else None,
                    summary=summary,
                    source=outlet or name,
                    published_at=published if published.tzinfo else published.replace(tzinfo=UTC),
                )
            )
        return items

    async def news(self, inst: Instrument | None, limit: int) -> list[NewsItem]:
        feeds = self._targets(inst) if inst else self.feeds
        results = await asyncio.gather(*(self._feed(n, u) for n, u in feeds), return_exceptions=True)
        items: list[NewsItem] = []
        for (name, _), result in zip(feeds, results, strict=True):
            if isinstance(result, BaseException):
                log.warning("rss_failed", feed=name, error=type(result).__name__)
            else:
                items += result
        if not items:
            if any(not isinstance(r, BaseException) for r in results):
                raise DataUnavailable("Derzeit keine Meldungen.")
            raise ProviderError("Kein RSS-Feed erreichbar.")
        if inst:
            items = [i.model_copy(update={"symbols": [inst.symbol]}) for i in items]
        now = datetime.now(UTC)
        return sorted((i for i in items if i.published_at <= now), key=lambda i: i.published_at, reverse=True)[:limit]
