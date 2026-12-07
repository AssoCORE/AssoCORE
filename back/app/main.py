import logging
import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .core import redis_client
from .core import retention  # noqa: F401  (registers the retention purge pollers)
from .core.nextcloud import warn_if_admin_login_reserved
from .core.rate_limit import limiter, warn_if_unconfigured
from .core.polls import warn_if_query_logs_on
from .core.worker import worker
from .db import init_db
from .db.database import async_session, get_session
from .db.seed import seed_all
from .routes import api_router

log = logging.getLogger("assocore.access")


@asynccontextmanager
async def lifespan(_: FastAPI):
    warn_if_unconfigured()
    warn_if_admin_login_reserved()
    await init_db()
    await seed_all()
    async with async_session() as session:
        await warn_if_query_logs_on(session)
    await redis_client.ping()
    # After seeding: pollers may read the seeded roles and accounts.
    worker.start()
    yield
    await worker.stop()
    await redis_client.close()


def docs_urls(environment: str | None) -> dict:
    """Public API docs in development only. In production the schema would map
    every route for an attacker, so only admins get it, at /admin/openapi.json."""
    if environment == "production":
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}


app = FastAPI(lifespan=lifespan, **docs_urls(os.getenv("ENVIRONMENT")))
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    ms = (time.perf_counter() - start) * 1000
    log.info(
        "%s %s %d %.1fms", request.method, request.url.path, response.status_code, ms
    )
    return response


@app.get("/")
def read_root():
    return {"message": "AssoCORE API"}


@app.get("/health", tags=["health"], summary="Liveness probe")
def health():
    """Deliberately static — the Kubernetes liveness probe points here.

    Checking the database would restart otherwise-healthy pods during a DB blip.
    The worker's heartbeat is reported, not judged: a stalled loop shows up as
    a growing `seconds_since_tick` without failing the probe.
    """
    return {"status": "ok", "worker": worker.heartbeat()}


@app.get("/ready", tags=["health"], summary="Readiness probe — checks DB and redis")
async def ready():
    errors = {}

    async for session in get_session():
        try:
            await session.execute(text("SELECT 1"))
        except Exception as e:
            errors["db"] = str(e)

    try:
        await redis_client.get_redis().ping()
    except Exception as e:
        errors["redis"] = str(e)

    if errors:
        return JSONResponse(
            status_code=503, content={"status": "degraded", "errors": errors}
        )
    return {"status": "ok"}
