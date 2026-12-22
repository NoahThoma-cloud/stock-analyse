"""Redis: Cache mit Frische-Information, Kontingente, Rate-Limits, Pub/Sub."""

import json
import time
from typing import Any

import redis.asyncio as aioredis

EVENTS_CHANNEL = "atlas:events"
SYMBOLS_KEY = "atlas:live-symbols"

# Atomar: beide Fenster prüfen, dann beide erhöhen. Gibt 1 zurück, wenn das Kontingent reicht.
_BUDGET_LUA = """
for i, key in ipairs(KEYS) do
  local used = tonumber(redis.call('GET', key) or '0')
  if used + tonumber(ARGV[1]) > tonumber(ARGV[1 + i]) then return 0 end
end
for i, key in ipairs(KEYS) do
  redis.call('INCRBY', key, ARGV[1])
  redis.call('EXPIRE', key, ARGV[1 + #KEYS + i], 'NX')
end
return 1
"""

# Bucht so viele Abrufe wie möglich, höchstens ARGV[1]. Gibt die gebuchte Anzahl zurück.
_TAKE_LUA = """
local n = tonumber(ARGV[1])
for i, key in ipairs(KEYS) do
  n = math.min(n, tonumber(ARGV[1 + i]) - tonumber(redis.call('GET', key) or '0'))
end
if n <= 0 then return 0 end
for i, key in ipairs(KEYS) do
  redis.call('INCRBY', key, n)
  redis.call('EXPIRE', key, ARGV[1 + #KEYS + i], 'NX')
end
return n
"""


class Cache:
    def __init__(self, url: str) -> None:
        self.redis: aioredis.Redis = aioredis.from_url(url, decode_responses=True)

    async def close(self) -> None:
        await self.redis.aclose()

    async def put(self, key: str, payload: Any, keep_seconds: int) -> None:
        await self.redis.set(key, json.dumps({"at": time.time(), "v": payload}), ex=keep_seconds)

    async def get(self, key: str) -> tuple[Any, float] | None:
        """Liefert (Wert, Alter in Sekunden) oder None."""
        raw = await self.redis.get(key)
        return self._unpack(raw)

    async def get_many(self, keys: list[str]) -> list[tuple[Any, float] | None]:
        if not keys:
            return []
        return [self._unpack(raw) for raw in await self.redis.mget(keys)]

    @staticmethod
    def _unpack(raw: str | bytes | None) -> tuple[Any, float] | None:
        if raw is None:
            return None
        doc = json.loads(raw)
        return doc["v"], max(0.0, time.time() - doc["at"])

    async def spend(self, name: str, cost: int, *, per_minute: int | None = None, per_day: int | None = None) -> bool:
        """Bucht `cost` Abrufe auf das Kontingent eines Anbieters. False = Limit erreicht."""
        keys, limits, ttls = self._windows(name, per_minute, per_day)
        if not keys:
            return True
        return bool(await self.redis.eval(_BUDGET_LUA, len(keys), *keys, cost, *limits, *ttls))

    async def take(self, name: str, wanted: int, *, per_minute: int | None = None, per_day: int | None = None) -> int:
        """Bucht bis zu `wanted` Abrufe und liefert, wie viele noch frei waren."""
        keys, limits, ttls = self._windows(name, per_minute, per_day)
        if not keys:
            return wanted
        return int(await self.redis.eval(_TAKE_LUA, len(keys), *keys, wanted, *limits, *ttls))

    @staticmethod
    def _windows(name: str, per_minute: int | None, per_day: int | None) -> tuple[list[str], list[int], list[int]]:
        now = int(time.time())
        keys: list[str] = []
        limits: list[int] = []
        ttls: list[int] = []
        if per_minute:
            keys.append(f"budget:{name}:m:{now // 60}")
            limits.append(per_minute)
            ttls.append(120)
        if per_day:
            keys.append(f"budget:{name}:d:{now // 86400}")
            limits.append(per_day)
            ttls.append(90000)
        return keys, limits, ttls

    async def budget_used(self, name: str) -> int:
        return int(await self.redis.get(f"budget:{name}:d:{int(time.time()) // 86400}") or 0)

    async def hit(self, key: str, limit: int, window: int) -> bool:
        """Fixed-Window-Rate-Limit. True = erlaubt."""
        full = f"rl:{key}:{int(time.time()) // window}"
        async with self.redis.pipeline() as pipe:
            pipe.incr(full)
            pipe.expire(full, window)
            count, _ = await pipe.execute()
        return count <= limit

    async def publish(self, event: dict[str, Any]) -> None:
        await self.redis.publish(EVENTS_CHANNEL, json.dumps(event, default=str))


_cache: Cache | None = None


def get_cache() -> Cache:
    global _cache
    if _cache is None:
        from app.config import get_settings

        _cache = Cache(get_settings().redis_url)
    return _cache


async def close_cache() -> None:
    global _cache
    if _cache is not None:
        await _cache.close()
        _cache = None
