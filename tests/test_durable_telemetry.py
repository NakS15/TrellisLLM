from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from tests.test_chat import COMPLETION, GROQ, prompt


def test_durable_trace_is_written_before_success(proxy: TestClient) -> None:
    proxy.app.state.settings = proxy.app.state.settings.model_copy(
        update={"telemetry_enabled": True}
    )
    writer = MagicMock()
    writer.write_durable = AsyncMock(return_value=True)
    proxy.app.state.telemetry = writer
    with respx.mock:
        respx.post(GROQ).mock(return_value=httpx.Response(200, json=COMPLETION))
        response = proxy.post("/v1/chat/completions", json=prompt())
    assert response.status_code == 200
    writer.write_durable.assert_awaited_once()
    assert writer.write_durable.await_args.args[0].status_code == 200


def test_durable_trace_failure_replaces_success_with_openai_error(proxy: TestClient) -> None:
    proxy.app.state.settings = proxy.app.state.settings.model_copy(
        update={"telemetry_enabled": True}
    )
    writer = MagicMock()
    writer.write_durable = AsyncMock(return_value=False)
    proxy.app.state.telemetry = writer
    with respx.mock:
        respx.post(GROQ).mock(return_value=httpx.Response(200, json=COMPLETION))
        response = proxy.post(
            "/v1/chat/completions",
            json=prompt(),
            headers={"Origin": "http://localhost:3000"},
        )
    assert response.status_code == 503
    assert response.json()["error"]["type"] == "service_unavailable_error"
    assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:3000"
    assert "X-Cache-Status" not in response.headers


@pytest.mark.parametrize("stream", [False, True])
def test_durable_trace_covers_validation_and_streaming(proxy: TestClient, stream: bool) -> None:
    proxy.app.state.settings = proxy.app.state.settings.model_copy(
        update={"telemetry_enabled": True}
    )
    writer = MagicMock()
    writer.write_durable = AsyncMock(return_value=True)
    proxy.app.state.telemetry = writer
    with respx.mock:
        respx.post(GROQ).mock(return_value=httpx.Response(200, json=COMPLETION))
        invalid = proxy.post("/v1/chat/completions", json={})
        response = proxy.post("/v1/chat/completions", json={**prompt(), "stream": stream})
    assert invalid.status_code == 400
    assert response.status_code == 200
    assert [call.args[0].status_code for call in writer.write_durable.await_args_list] == [400, 200]
    if stream:
        assert response.headers["content-type"].startswith("text/event-stream")


def test_unhandled_error_is_persisted_before_response(
    proxy: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    proxy.app.state.settings = proxy.app.state.settings.model_copy(
        update={"telemetry_enabled": True}
    )
    writer = MagicMock()
    writer.write_durable = AsyncMock(return_value=True)
    proxy.app.state.telemetry = writer
    monkeypatch.setattr("app.api.chat.complete", AsyncMock(side_effect=RuntimeError("secret")))
    response = proxy.post("/v1/chat/completions", json=prompt())
    assert response.status_code == 500
    assert "secret" not in response.text
    assert writer.write_durable.await_args.args[0].status_code == 500
