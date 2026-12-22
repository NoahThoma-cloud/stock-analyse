import uuid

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
) -> None:
    """Speichert eine Benachrichtigung und schickt sie sofort an offene Browserfenster."""
    row = Notification(user_id=user_id, kind=kind, title=title[:200], body=body, symbol=symbol, severity=severity)
    session.add(row)
    await session.flush()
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
                "created_at": row.created_at,
                "read_at": None,
            },
        }
    )
