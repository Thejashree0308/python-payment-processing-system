import hashlib
import json
import logging

from redis import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.schemas.transaction import TransactionCreate

logger = logging.getLogger(__name__)


def request_fingerprint(request: TransactionCreate) -> str:
    canonical = json.dumps(
        request.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def cache_key(idempotency_key: str) -> str:
    key_digest = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()
    return f"payment:idempotency:{key_digest}"


def read_cached_transaction_id(
    redis_client: Redis,
    idempotency_key: str,
) -> tuple[str, str] | None:
    try:
        value = redis_client.get(cache_key(idempotency_key))
    except RedisError:
        logger.warning("Redis idempotency cache read failed", extra={"event": "redis_read"})
        return None

    if not value:
        return None
    try:
        fingerprint, transaction_id = value.split(":", maxsplit=1)
    except ValueError:
        logger.warning("Ignoring malformed idempotency cache entry", extra={"event": "redis_cache"})
        return None
    return fingerprint, transaction_id


def cache_transaction_id(
    redis_client: Redis,
    idempotency_key: str,
    fingerprint: str,
    transaction_id: str,
) -> None:
    try:
        redis_client.setex(
            cache_key(idempotency_key),
            get_settings().idempotency_ttl_seconds,
            f"{fingerprint}:{transaction_id}",
        )
    except RedisError:
        logger.warning("Redis idempotency cache write failed", extra={"event": "redis_write"})
