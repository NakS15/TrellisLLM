from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.schemas.gateway import CacheStatus, TraceRecord
from app.telemetry.writer import TraceWriter


@pytest.mark.asyncio
async def test_failed_durable_write_can_be_retried_by_caller(
    settings: Settings,
) -> None:
    engine = create_async_engine(settings.database_url)
    writer = TraceWriter(engine)
    writer._write = AsyncMock(side_effect=[False, True])  # type: ignore[method-assign]
    record = TraceRecord(
        trace_id="trace",
        tenant_id="tenant",
        created_at=datetime.now(UTC),
        provider=None,
        model=None,
        route_tier=None,
        cache_status=CacheStatus.BYPASS,
        latency_ms=1,
        status_code=200,
    )
    assert not await writer.write_durable(record)
    assert await writer.write_durable(record)
    assert writer._write.await_count == 2  # type: ignore[attr-defined]
    await engine.dispose()
