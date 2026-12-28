from uuid import uuid4

from redis.exceptions import RedisError

from app.config import get_settings
from app.core.chat_rate_limit import RateLimiterUnavailable, get_redis_client


_KEY_PREFIX = "ecotrack:rate-limit:login:"
_WINDOW_MS = 60_000


def _key(client_key: str) -> str:
    # Keep client identifiers inside the key rather than trusting user-supplied
    # forwarding headers. Proxy trust is configured separately at the ASGI edge.
    return f"{_KEY_PREFIX}{client_key}"


def _prune(key: str) -> None:
    redis = get_redis_client()
    now = redis.time()
    now_ms = int(now[0]) * 1000 + int(now[1]) // 1000
    redis.zremrangebyscore(key, "-inf", now_ms - _WINDOW_MS)


def is_login_limited(client_key: str) -> bool:
    try:
        key = _key(client_key)
        _prune(key)
        return int(get_redis_client().zcard(key)) >= get_settings().rate_limit_login_per_minute
    except RedisError:
        raise RateLimiterUnavailable("Redis login rate-limit service is unavailable") from None


def record_login_failure(client_key: str) -> None:
    try:
        redis = get_redis_client()
        key = _key(client_key)
        now = redis.time()
        now_ms = int(now[0]) * 1000 + int(now[1]) // 1000
        redis.zadd(key, {uuid4().hex: now_ms})
        redis.pexpire(key, _WINDOW_MS)
    except RedisError:
        raise RateLimiterUnavailable("Redis login rate-limit service is unavailable") from None


def clear_login_failures(client_key: str) -> None:
    try:
        get_redis_client().delete(_key(client_key))
    except RedisError:
        raise RateLimiterUnavailable("Redis login rate-limit service is unavailable") from None

def consume_login_attempt(client_key: str):
    """Atomically reserve a login attempt in the shared Redis sliding window."""
    from app.core.chat_rate_limit import consume_rate_limit

    return consume_rate_limit(
        _key(client_key),
        get_settings().rate_limit_login_per_minute,
    )
