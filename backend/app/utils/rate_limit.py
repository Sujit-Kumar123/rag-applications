"""Redis fixed-window rate limiter used as a FastAPI dependency."""

from __future__ import annotations

import time

from fastapi import Request

from app.utils.errors import RateLimitedError
from app.utils.logging import get_logger
from app.utils.redis_client import get_redis

log = get_logger(__name__)


async def check_rate_limit(key: str, limit: int, window_seconds: int = 60) -> None:
    if limit <= 0:
        return
    bucket = int(time.time() // window_seconds)
    redis_key = f"ratelimit:{key}:{bucket}"
    try:
        redis = get_redis()
        count = await redis.incr(redis_key)
        if count == 1:
            await redis.expire(redis_key, window_seconds + 1)
    except Exception as exc:  # pragma: no cover - fail open if Redis is down
        log.warning("rate_limit_unavailable", error=str(exc))
        return
    if count > limit:
        raise RateLimitedError(f"Rate limit exceeded: {limit} requests per {window_seconds}s")


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
