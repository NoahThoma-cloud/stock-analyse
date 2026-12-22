import asyncio
import contextlib
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable

import structlog
from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.ai.analyst import Analyst
from app.ai.claude import Claude
from app.api import alerts, analysis, auth, market, orders, portfolio, risk, scanner, ws
from app.cache import close_cache, get_cache
from app.config import get_settings
from app.db import close_db, get_db
from app.logging import configure_logging, log
from app.marketdata.service import MarketData
from app.marketdata.types import DataError
from app.services.portfolio import BookingError
from app.worker import Worker

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level, settings.app_env == "production")
    db, cache = get_db(), get_cache()
    md = MarketData(settings, cache, db)
    app.state.md = md
    app.state.analyst = Analyst(settings, db, cache, md, Claude(settings))
    app.state.hub = ws.Hub(cache)
    await app.state.analyst.recover()
    background = [asyncio.create_task(app.state.hub.run())]
    if settings.run_worker_in_api:
        background.append(asyncio.create_task(Worker(settings, db, cache, md).run()))
    log.info("api_started", env=settings.app_env, data_mode=settings.data_mode, active=md.mode())
    yield
    await app.state.analyst.shutdown()
    for task in background:
        task.cancel()
    await asyncio.gather(*background, return_exceptions=True)
    await md.close()
    await close_cache()
    await close_db()


def create_app() -> FastAPI:
    settings = get_settings()
    docs = None if settings.app_env == "production" else "/api/docs"
    app = FastAPI(
        title="ATLAS AI",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=docs,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs else None,
    )

    @app.middleware("http")
    async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        origin = request.headers.get("origin")
        if request.method in UNSAFE and origin and origin.rstrip("/") not in settings.origins:
            return JSONResponse({"detail": "Anfrage von einer fremden Seite abgelehnt."}, status_code=403)
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=uuid.uuid4().hex[:12])
        started = time.perf_counter()
        response = await call_next(request)
        elapsed = round((time.perf_counter() - started) * 1000)
        if request.url.path != "/api/health":
            log.info("request", method=request.method, path=request.url.path, status=response.status_code, ms=elapsed)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(DataError)
    async def data_error(_: Request, err: DataError) -> JSONResponse:
        return JSONResponse({"detail": str(err)}, status_code=503)

    @app.exception_handler(BookingError)
    async def booking_error(_: Request, err: BookingError) -> JSONResponse:
        return JSONResponse({"detail": str(err)}, status_code=409)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, err: RequestValidationError) -> JSONResponse:
        first = err.errors()[0]
        field = ".".join(str(p) for p in first["loc"][1:])
        message = str(first["msg"]).removeprefix("Value error, ")
        return JSONResponse({"detail": f"{field}: {message}" if field else message}, status_code=422)

    api = APIRouter(prefix="/api")
    for module in (auth, market, scanner, portfolio, risk, orders, alerts, analysis, ws):
        api.include_router(module.router)

    @api.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        async with get_db().session() as session:
            await session.execute(text("select 1"))
        await get_cache().redis.ping()
        return {"status": "ok"}

    app.include_router(api)
    return app


app = create_app()
