import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.routes.transactions import router as transactions_router
from app.core.config import get_settings
from app.core.logging import RequestTimingMiddleware, configure_logging
from app.db.session import engine
from app.services.errors import (
    IdempotencyConflict,
    InvalidRefundAmount,
    InvalidTransactionState,
    TransactionNotFound,
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    app.state.redis = Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=1,
        socket_timeout=1,
    )
    try:
        yield
    finally:
        app.state.redis.close()


app = FastAPI(
    title="Payment Processing Simulator",
    description=(
        "An educational payment simulator. It does not connect to banks, card networks, "
        "or process real money."
    ),
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(RequestTimingMiddleware)
app.include_router(transactions_router, prefix="/api/v1")


@app.exception_handler(TransactionNotFound)
async def transaction_not_found_handler(
    request: Request,
    exc: TransactionNotFound,
) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(IdempotencyConflict)
async def idempotency_conflict_handler(
    request: Request,
    exc: IdempotencyConflict,
) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(InvalidTransactionState)
async def invalid_transaction_state_handler(
    request: Request,
    exc: InvalidTransactionState,
) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(InvalidRefundAmount)
async def invalid_refund_amount_handler(
    request: Request,
    exc: InvalidRefundAmount,
) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.get("/health/live", tags=["health"])
def liveness() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/health/ready", tags=["health"], response_model=None)
def readiness() -> JSONResponse | dict[str, object]:
    database_healthy = True
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        database_healthy = False
        logger.exception("Database readiness check failed", extra={"event": "health_check"})

    redis_healthy = True
    try:
        app.state.redis.ping()
    except RedisError:
        redis_healthy = False
        logger.warning("Redis readiness check failed", extra={"event": "health_check"})

    if not database_healthy:
        status_text = "unavailable"
    elif not redis_healthy:
        status_text = "degraded"
    else:
        status_text = "ok"
    health = {
        "status": status_text,
        "database": database_healthy,
        "redis": redis_healthy,
    }
    if not database_healthy:
        return JSONResponse(status_code=503, content=health)
    return health
