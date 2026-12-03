from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.telemetry.retention import RetentionCleaner


@pytest.mark.asyncio
async def test_retention_retries_after_database_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    cleaner = RetentionCleaner(MagicMock(), MagicMock(), MagicMock(), MagicMock(), 30)
    cleaner.cleanup = AsyncMock(side_effect=[SQLAlchemyError("unavailable"), None])  # type: ignore[method-assign]
    sleeper = AsyncMock(side_effect=[None, asyncio.CancelledError()])
    monkeypatch.setattr("app.telemetry.retention.asyncio.sleep", sleeper)
    with pytest.raises(asyncio.CancelledError):
        await cleaner._run()
    assert cleaner.healthy is True
    assert cleaner.cleanup.await_count == 2  # type: ignore[attr-defined]
