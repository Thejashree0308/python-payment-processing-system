import secrets

from fastapi import Header, HTTPException, Request
from redis import Redis

from app.core.config import get_settings


def require_api_key(
    request: Request,
    api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    configured_key = get_settings().api_key
    if configured_key is None:
        raise HTTPException(status_code=503, detail="API authentication is not configured.")
    if api_key is None or not secrets.compare_digest(
        api_key,
        configured_key.get_secret_value(),
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key.",
            headers={"WWW-Authenticate": "ApiKey"},
        )


def get_redis(request: Request) -> Redis:
    return request.app.state.redis
