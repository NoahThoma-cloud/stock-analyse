"""Tests laufen gegen echtes PostgreSQL und Redis (eigene Datenbank `atlas_test`, Redis-DB 15)."""

import os

os.environ.update(
    APP_ENV="test",
    DATABASE_URL=os.environ.get("TEST_DATABASE_URL", "postgresql+asyncpg://atlas:atlas@localhost:5432/atlas_test"),
    REDIS_URL=os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15"),
    DATA_MODE="demo",
    LOG_LEVEL="ERROR",
    ANTHROPIC_API_KEY="",
    ALLOW_REGISTRATION="false",
)

import httpx
import pytest
import respx
from sqlalchemy import text

from app.ai.analyst import Analyst
from app.ai.claude import Claude
from app.api.ws import Hub
from app.cache import get_cache
from app.config import Settings, get_settings
from app.db import get_db
from app.main import app
from app.marketdata.service import MarketData
from app.models import Base

ORIGIN = "http://localhost:3000"


@pytest.fixture(scope="session")
async def _schema():
    async with get_db().engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    yield
    await get_db().close()


@pytest.fixture
async def services(_schema):
    """Leerer Zustand und frisch verdrahtete Dienste je Test."""
    names = ", ".join(t.name for t in Base.metadata.sorted_tables)
    async with get_db().engine.begin() as connection:
        await connection.execute(text(f"truncate {names} cascade"))
    cache, settings = get_cache(), get_settings()
    await cache.redis.flushdb()
    md = MarketData(settings, cache, get_db())
    app.state.md, app.state.hub = md, Hub(cache)
    app.state.analyst = Analyst(settings, get_db(), cache, md, Claude(settings))
    yield app.state
    await app.state.analyst.shutdown()
    await md.close()


@pytest.fixture
async def anon(services):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test/api", headers={"Origin": ORIGIN}) as client:
        yield client


@pytest.fixture
async def api(anon):
    """Angemeldeter Benutzer mit 5.000 EUR im Paper-Konto."""
    r = await anon.post("/auth/register", json={"email": "Trader@Example.org", "password": "korrekt-pferd-batterie"})
    assert r.status_code == 201, r.text
    return anon


@pytest.fixture
async def paper(api):
    return (await api.get("/portfolios")).json()[0]["id"]


@pytest.fixture
async def make(services):
    made = []

    def build(**kw) -> MarketData:
        md = MarketData(
            Settings(_env_file=None, **{"data_mode": "auto", "news_rss_feeds": "", "enable_sec": False, **kw}),
            get_cache(),
            get_db(),
        )
        made.append(md)
        return md

    yield build
    for md in made:
        await md.close()


@pytest.fixture
def net():
    with respx.mock(assert_all_called=False) as mock:
        yield mock
