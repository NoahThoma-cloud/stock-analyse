"""Nachrichten aus öffentlichen RSS-Feeds (EZB, Federal Reserve, CoinDesk) – ohne API-Schlüssel."""

import asyncio
import html
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx
from defusedxml import ElementTree

from app.logging import log
from app.marketdata.types import Instrument, NewsItem, Provider, ProviderError

_TAGS = re.compile(r"<[^>]+>")


def _clean(text: str | None, limit: int) -> str | None:
    if not text:
        return None
    return " ".join(html.unescape(_TAGS.sub(" ", text)).split())[:limit] or None


class RssProvider(Provider):
    name = "rss"
    label = "RSS"

    def __init__(self, client: httpx.AsyncClient, feeds: list[tuple[str, str]]) -> None:
        self.client, self.feeds = client, feeds

    @property
    def has_market_news(self) -> bool:
        return bool(self.feeds)

    async def _feed(self, name: str, url: str) -> list[NewsItem]:
        response = await self.client.get(url, headers={"Accept": "application/rss+xml, application/xml, text/xml"})
        response.raise_for_status()
        items = []
        for node in ElementTree.fromstring(response.content).iter("item"):
            title, link, stamp = _clean(node.findtext("title"), 220), node.findtext("link"), node.findtext("pubDate")
            if not title or not stamp:
                continue
            try:
                published = parsedate_to_datetime(stamp)
            except ValueError:
                continue
            items.append(
                NewsItem(
                    title=title,
                    url=link.strip() if link and link.strip().startswith("https://") else None,
                    summary=_clean(node.findtext("description"), 300),
                    source=name,
                    published_at=published if published.tzinfo else published.replace(tzinfo=UTC),
                )
            )
        return items

    async def news(self, inst: Instrument | None, limit: int) -> list[NewsItem]:
        results = await asyncio.gather(*(self._feed(n, u) for n, u in self.feeds), return_exceptions=True)
        items: list[NewsItem] = []
        for (name, _), result in zip(self.feeds, results, strict=True):
            if isinstance(result, BaseException):
                log.warning("rss_failed", feed=name, error=type(result).__name__)
            else:
                items += result
        if not items:
            raise ProviderError("Kein RSS-Feed erreichbar.")
        now = datetime.now(UTC)
        return sorted((i for i in items if i.published_at <= now), key=lambda i: i.published_at, reverse=True)[:limit]
