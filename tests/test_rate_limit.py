from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis

from app.core.errors import RateLimitError
from app.ratelimit.sliding_window import check_rate_limit


@pytest.mark.asyncio
async def test_rate_limit_reports_retry_after() -> None:
    redis = Redis()
    redis.eval = AsyncMock(return_value=4)
    with pytest.raises(RateLimitError) as error:
        await check_rate_limit(redis, "tenant", 1)
    assert error.value.headers["Retry-After"] == "4"
