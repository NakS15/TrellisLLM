from __future__ import annotations

import json
from collections.abc import Awaitable, Callable

import pytest
from fastapi.testclient import TestClient
from starlette.types import Message, Scope

from app.core.body_limit import RequestBodyLimitMiddleware
from app.core.config import Settings
from app.main import create_app


@pytest.mark.asyncio
async def test_chunked_request_cannot_exceed_limit() -> None:
    called = False
    sent: list[Message] = []
    incoming: list[Message] = [
        {"type": "http.request", "body": b"abc", "more_body": True},
        {"type": "http.request", "body": b"def", "more_body": False},
    ]

    async def app(scope: Scope, receive: Callable[[], Awaitable[Message]], send: object) -> None:
        nonlocal called
        called = True

    async def receive() -> Message:
        return incoming.pop(0)

    async def send(message: Message) -> None:
        sent.append(message)

    middleware = RequestBodyLimitMiddleware(app, max_bytes=5)  # type: ignore[arg-type]
    await middleware({"type": "http", "method": "POST", "headers": []}, receive, send)
    assert not called
    assert sent[0]["status"] == 413
    assert json.loads(sent[1]["body"])["error"]["type"] == "invalid_request_error"


def test_body_limit_returns_openai_error_with_trace_id(settings: Settings) -> None:
    settings = settings.model_copy(update={"max_request_body_bytes": 1024})
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/v1/chat/completions",
            content=b"x" * 1025,
            headers={"content-type": "application/json", "origin": "http://localhost:3000"},
        )
    assert response.status_code == 413
    assert response.json()["error"]["type"] == "invalid_request_error"
    assert "X-Trace-ID" in response.headers
    assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:3000"
