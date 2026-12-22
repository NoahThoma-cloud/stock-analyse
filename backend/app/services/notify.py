import uuid

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import Cache
from app.models import Notification


async def notify(
    session: AsyncSession,
    cache: Cache,
    user_id: uuid.UUID,
    kind: str,
    title: str,
    body: str,
    *,
    symbol: str | None = None,
    severity: str = "info",
    url: str | None = None,
    ref: str | None = None,
) -> bool:
    """Speichert eine Benachrichtigung und schickt sie sofort an offene Browserfenster.

    Mit `ref` erscheint derselbe Hinweis je Benutzer nur einmal; dann ist das Ergebnis False.
    """
    row = await session.scalar(
        insert(Notification)
        .values(
            user_id=user_id,
            kind=kind,
            title=title[:200],
            body=body,
            symbol=symbol,
            severity=severity,
            url=url,
            ref=ref,
        )
        .on_conflict_do_nothing(constraint="uq_notifications_ref")
        .returning(Notification)
    )
    if row is None:
        return False
    await cache.publish(
        {
            "type": "notification",
            "user_id": str(user_id),
            "data": {
                "id": str(row.id),
                "kind": kind,
                "severity": severity,
                "title": row.title,
                "body": body,
                "symbol": symbol,
                "url": url,
                "created_at": row.created_at,
                "read_at": None,
            },
        }
    )
    return True
