"""Atomic per-tenant sliding-window request limiter."""

from __future__ import annotations

import hashlib
import uuid

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.errors import AllProvidersUnavailableError, RateLimitError

_SCRIPT = """
local now = redis.call('TIME')
local ms = now[1] * 1000 + math.floor(now[2] / 1000)
local window = 60000
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ms - window)
local count = redis.call('ZCARD', KEYS[1])
if count >= tonumber(ARGV[1]) then
    local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
    return math.max(1, math.ceil((tonumber(oldest[2]) + window - ms) / 1000))
end
redis.call('ZADD', KEYS[1], ms, ARGV[2])
redis.call('PEXPIRE', KEYS[1], window)
return 0
"""


async def check_rate_limit(redis: Redis, tenant_id: str, limit: int) -> None:
    key = "trellis:rate:v1:" + hashlib.sha256(tenant_id.encode()).hexdigest()
    try:
        retry = await redis.eval(_SCRIPT, 1, key, limit, uuid.uuid4().hex)
    except RedisError:
        raise AllProvidersUnavailableError("Rate limiter is unavailable.") from None
    if not isinstance(retry, int):
        raise AllProvidersUnavailableError("Rate limiter returned an invalid response.")
    if retry > 0:
        raise RateLimitError("Tenant rate limit exceeded.", headers={"Retry-After": str(retry)})
