"""Pure-ASGI request context middleware (safe for SSE streaming)."""

from __future__ import annotations

import logging
import re
import time
import uuid
from datetime import UTC, datetime

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.context import trace_id_var
from app.core.errors import error_response
from app.schemas.gateway import CacheStatus, RequestHeaders, ResponseHeaders, TraceRecord

logger = logging.getLogger("trellis.access")

_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")


class RequestContextMiddleware:
    """Assigns a trace id, echoes it in X-Trace-ID, and emits one access log per request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = _header(scope, RequestHeaders.REQUEST_ID.encode())
        if incoming and _SAFE_REQUEST_ID.fullmatch(incoming):
            trace_id = incoming
        else:
            trace_id = uuid.uuid4().hex
        # Not reset on exit: each request runs in its own task, and the outer
        # ServerErrorMiddleware needs the id when logging unhandled errors.
        trace_id_var.set(trace_id)
        scope.setdefault("state", {})["trace_id"] = trace_id

        start = time.perf_counter()
        created_at = datetime.now(UTC)
        status_code = 500
        response_started = False
        response_replaced = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, response_started, response_replaced
            if response_replaced:
                return
            if message["type"] == "http.response.start":
                status_code = message["status"]
                MutableHeaders(scope=message)[ResponseHeaders.TRACE_ID] = trace_id
                app = scope.get("app")
                state = getattr(app, "state", None)
                settings = getattr(state, "settings", None)
                if (
                    scope.get("path") == "/v1/chat/completions"
                    and scope.get("method") == "POST"
                    and settings is not None
                    and settings.telemetry_enabled
                ):
                    writer = getattr(state, "telemetry", None)
                    details = scope["state"].get("telemetry", {})
                    record = TraceRecord(
                        trace_id=trace_id,
                        tenant_id=details.get("tenant_id", "unauthenticated"),
                        created_at=created_at,
                        provider=details.get("provider"),
                        model=details.get("model"),
                        route_tier=details.get("route_tier"),
                        cache_status=details.get("cache_status", CacheStatus.BYPASS),
                        prompt_tokens=details.get("prompt_tokens", 0),
                        completion_tokens=details.get("completion_tokens", 0),
                        latency_ms=(time.perf_counter() - start) * 1000,
                        simulated_cost_usd=details.get("simulated_cost_usd", 0),
                        simulated_cost_saved_usd=details.get("simulated_cost_saved_usd", 0),
                        failover_count=details.get("failover_count", 0),
                        status_code=status_code,
                        guardrail_flags=details.get("guardrail_flags", []),
                    )
                    try:
                        persisted = writer is not None and await writer.write_durable(record)
                    except Exception:
                        logger.exception("telemetry_persistence_error")
                        persisted = False
                    if not persisted:
                        status_code = 503
                        error = error_response(503, "Telemetry persistence is unavailable.")
                        message["status"] = 503
                        headers = MutableHeaders(scope=message)
                        for name in ResponseHeaders.ALL:
                            if name.lower() != ResponseHeaders.TRACE_ID.lower() and name in headers:
                                del headers[name]
                        headers["content-type"] = "application/json"
                        headers["content-length"] = str(len(error.body))
                        response_started = True
                        response_replaced = True
                        await send(message)
                        await send({"type": "http.response.body", "body": error.body})
                        return
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            if response_started:
                raise
            logger.exception("unhandled_error")
            response = error_response(500, "Internal server error.")
            await response(scope, receive, send_wrapper)
        finally:
            logger.info(
                "request",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status": status_code,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 2),
                },
            )


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", ()):
        if key == name:
            decoded: str = value.decode("latin-1").strip()
            return decoded
    return None
