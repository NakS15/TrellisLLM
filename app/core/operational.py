"""Fail closed when required production background services are unhealthy."""

from __future__ import annotations

from fastapi import Request

from app.core.config import Settings
from app.core.errors import AllProvidersUnavailableError
from app.telemetry.retention import RetentionCleaner
from app.telemetry.writer import TraceWriter


def require_operational(request: Request, settings: Settings) -> None:
    if settings.environment != "production":
        return
    writer: TraceWriter | None = getattr(request.app.state, "telemetry", None)
    if writer is None:
        raise AllProvidersUnavailableError("Telemetry is unavailable.")
    retention: RetentionCleaner | None = getattr(request.app.state, "retention", None)
    if (
        retention is None
        or retention.task is None
        or retention.task.done()
        or not retention.healthy
    ):
        raise AllProvidersUnavailableError("Data retention cleanup is unavailable.")
