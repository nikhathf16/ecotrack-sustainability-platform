from dataclasses import dataclass
from functools import lru_cache
from uuid import uuid4

from redis import Redis
from redis.exceptions import RedisError

from app.config import get_settings


_SLIDING_WINDOW_SCRIPT = """
local time_parts = redis.call('TIME')
local now_ms = tonumber(time_parts[1]) * 1000 + math.floor(tonumber(time_parts[2]) / 1000)
local window_ms = tonumber(ARGV[1])
local cutoff_ms = now_ms - window_ms
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', '(' .. tostring(cutoff_ms))
local count = redis.call('ZCARD', KEYS[1])
if count >= tonumber(ARGV[2]) then
    local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
    local retry_after = math.max(1, math.ceil((tonumber(oldest[2]) + window_ms - now_ms) / 1000))
    return {0, retry_after}
end
redis.call('ZADD', KEYS[1], now_ms, ARGV[3])
redis.call('PEXPIRE', KEYS[1], window_ms)
return {1, 0}
"""


class RateLimiterUnavailable(Exception):
    pass


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    retry_after: int = 0


@lru_cache(maxsize=1)
def get_redis_client() -> Redis:
    redis_url = get_settings().redis_connection_url
    if not redis_url:
        raise RateLimiterUnavailable("REDIS_URL is not configured")
    try:
        connection_options = {
            "decode_responses": True,
            "socket_connect_timeout": 1,
            "socket_timeout": 1,
            "health_check_interval": 30,
        }
        if redis_url.lower().startswith("rediss://"):
            connection_options["ssl_check_hostname"] = True
        return Redis.from_url(
            redis_url,
            **connection_options,
        )
    except (TypeError, ValueError):
        raise RateLimiterUnavailable("REDIS_URL is invalid") from None


def close_redis_client() -> None:
    cache_info = getattr(get_redis_client, "cache_info", None)
    cache_clear = getattr(get_redis_client, "cache_clear", None)
    if cache_info is None or cache_clear is None or cache_info().currsize == 0:
        return
    try:
        get_redis_client().close()
    finally:
        cache_clear()


def check_redis() -> None:
    try:
        if not get_redis_client().ping():
            raise RateLimiterUnavailable("Redis rate-limit service is unavailable")
    except RedisError:
        raise RateLimiterUnavailable(
            "Redis rate-limit service is unavailable"
        ) from None


def consume_rate_limit(
    key: str,
    limit: int,
    window_seconds: float = 60,
) -> RateLimitDecision:
    if limit <= 0 or window_seconds <= 0:
        raise ValueError("Rate limit and window must be positive")
    window_ms = max(1, int(window_seconds * 1000))
    try:
        allowed, retry_after = get_redis_client().eval(
            _SLIDING_WINDOW_SCRIPT,
            1,
            key,
            window_ms,
            limit,
            uuid4().hex,
        )
    except RedisError:
        raise RateLimiterUnavailable(
            "Redis rate-limit service is unavailable"
        ) from None
    return RateLimitDecision(bool(int(allowed)), int(retry_after))


def clear_rate_limit(key: str) -> int:
    try:
        return int(get_redis_client().delete(key))
    except RedisError:
        raise RateLimiterUnavailable(
            "Redis rate-limit service is unavailable"
        ) from None
