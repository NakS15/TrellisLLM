from __future__ import annotations

import json
from unittest.mock import AsyncMock

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.main import create_app
from app.schemas.gateway import CachePolicy

GROQ = "https://api.groq.com/openai/v1/chat/completions"
GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
COMPLETION = {
    "id": "chatcmpl-test",
    "object": "chat.completion",
    "created": 123,
    "model": "upstream-model",
    "choices": [{"index": 0, "message": {"role": "assistant", "content": "hello"}}],
    "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3},
    "provider_extension": "kept",
}


def prompt(text: str = "Hello", **fields: object) -> dict[str, object]:
    return {"messages": [{"role": "user", "content": text}], **fields}


def test_unguarded_forwarding_is_disabled_by_default(client: TestClient) -> None:
    response = client.post("/v1/chat/completions", json=prompt())
    assert response.status_code == 503
    assert "Unguarded forwarding is disabled" in response.json()["error"]["message"]


@pytest.mark.parametrize(
    ("text", "url", "model", "tier"),
    [
        ("Hello", GROQ, "openai/gpt-oss-20b", "fast"),
        ("Analyze these trade-offs", GEMINI, "gemini-3.8-flash", "reasoning"),
        ("a" * 4800, GEMINI, "gemini-3.8-flash", "reasoning"),
    ],
)
def test_auto_routing_and_passthrough(
    proxy: TestClient, text: str, url: str, model: str, tier: str
) -> None:
    with respx.mock:
        upstream = respx.post(url).mock(return_value=httpx.Response(200, json=COMPLETION))
        response = proxy.post(
            "/v1/chat/completions",
            json=prompt(text, temperature=0.2, provider_extension="value"),
            headers={"X-Tenant-ID": "tenant-1"},
        )
    assert response.status_code == 200
    sent = json.loads(upstream.calls.last.request.content)
    assert sent["model"] == model
    assert sent["provider_extension"] == "value"
    assert response.json() == COMPLETION
    assert response.headers["X-Route-Tier"] == tier
    assert response.headers["X-Model-Used"] == model
    assert response.headers["X-Cache-Status"] == "BYPASS"
    assert float(response.headers["X-Simulated-Cost-Saved"]) == 0
    assert float(response.headers["X-Latency-Ms"]) >= 0


def test_explicit_configured_model_and_unknown_model(proxy: TestClient) -> None:
    with respx.mock:
        upstream = respx.post(GEMINI).mock(return_value=httpx.Response(200, json=COMPLETION))
        response = proxy.post("/v1/chat/completions", json=prompt(model="gemini-3.8-flash"))
        unknown = proxy.post("/v1/chat/completions", json=prompt(model="other"))
    assert response.status_code == 200
    assert upstream.called
    assert unknown.status_code == 400
    assert unknown.json()["error"]["param"] == "model"


@pytest.mark.parametrize("status", [429, 502, 503, 504])
def test_failover_on_transient_errors_uses_fallback_credentials(
    proxy: TestClient, status: int
) -> None:
    with respx.mock:
        primary = respx.post(GROQ).mock(return_value=httpx.Response(status))
        fallback = respx.post(OPENROUTER).mock(return_value=httpx.Response(200, json=COMPLETION))
        response = proxy.post("/v1/chat/completions", json=prompt())
    assert primary.call_count == fallback.call_count == 1
    assert fallback.calls.last.request.headers["Authorization"] == "Bearer openrouter-test"
    assert json.loads(fallback.calls.last.request.content)["model"].endswith(":free")
    assert response.status_code == 200
    assert response.headers["X-Provider-Used"] == "openrouter"
    assert response.headers["X-Route-Tier"] == "fallback"


def test_timeout_fails_over_once(proxy: TestClient) -> None:
    with respx.mock:
        primary = respx.post(GROQ).mock(side_effect=httpx.ReadTimeout("slow"))
        fallback = respx.post(OPENROUTER).mock(return_value=httpx.Response(200, json=COMPLETION))
        response = proxy.post("/v1/chat/completions", json=prompt())
    assert primary.call_count == fallback.call_count == 1
    assert response.status_code == 200
    assert response.headers["X-Provider-Used"] == "openrouter"


def test_timeout_without_fallback_returns_504(settings: Settings) -> None:
    settings = settings.model_copy(
        update={"allow_unguarded_requests": True, "default_cache_policy": CachePolicy.BYPASS}
    )
    with respx.mock, TestClient(create_app(settings)) as client:
        respx.post(GROQ).mock(side_effect=httpx.ReadTimeout("slow"))
        response = client.post("/v1/chat/completions", json=prompt())
    assert response.status_code == 504
    assert response.json()["error"]["type"] == "timeout_error"


def test_429_after_failover_preserves_retry_after(proxy: TestClient) -> None:
    with respx.mock:
        respx.post(GROQ).mock(return_value=httpx.Response(429))
        respx.post(OPENROUTER).mock(return_value=httpx.Response(429, headers={"Retry-After": "9"}))
        response = proxy.post("/v1/chat/completions", json=prompt())
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "9"
    assert response.json()["error"]["type"] == "rate_limit_error"


def test_missing_fallback_returns_original_429(settings: Settings) -> None:
    settings = settings.model_copy(
        update={"allow_unguarded_requests": True, "default_cache_policy": CachePolicy.BYPASS}
    )
    with respx.mock, TestClient(create_app(settings)) as client:
        respx.post(GROQ).mock(return_value=httpx.Response(429, headers={"Retry-After": "3"}))
        response = client.post("/v1/chat/completions", json=prompt())
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "3"


def test_missing_selected_provider_fails_without_network(settings: Settings) -> None:
    settings = settings.model_copy(
        update={"allow_unguarded_requests": True, "default_cache_policy": CachePolicy.BYPASS}
    )
    with respx.mock, TestClient(create_app(settings)) as client:
        response = client.post("/v1/chat/completions", json=prompt("Analyze this"))
    assert response.status_code == 503
    assert "gemini" in response.json()["error"]["message"]


def test_explicit_model_ambiguous_across_providers_is_rejected(proxy_settings: Settings) -> None:
    settings = proxy_settings.model_copy(update={"reasoning_model": proxy_settings.fast_model})
    with respx.mock, TestClient(create_app(settings)) as client:
        response = client.post("/v1/chat/completions", json=prompt(model=settings.fast_model))
    assert response.status_code == 400
    assert response.json()["error"]["param"] == "model"


@pytest.mark.parametrize("status", [400, 401, 404, 500])
def test_other_upstream_errors_are_sanitized_without_failover(
    proxy: TestClient, status: int
) -> None:
    with respx.mock:
        respx.post(GROQ).mock(return_value=httpx.Response(status, text="sensitive upstream detail"))
        fallback = respx.post(OPENROUTER).mock(return_value=httpx.Response(200, json=COMPLETION))
        response = proxy.post("/v1/chat/completions", json=prompt())
    assert response.status_code == 502
    assert "sensitive" not in response.text
    assert not fallback.called


def test_timeout_and_invalid_upstream_response(proxy: TestClient) -> None:
    with respx.mock:
        upstream = respx.post(GROQ).mock(side_effect=httpx.ReadTimeout("timeout"))
        respx.post(OPENROUTER).mock(side_effect=httpx.ReadTimeout("timeout"))
        timeout = proxy.post("/v1/chat/completions", json=prompt())
        upstream.mock(return_value=httpx.Response(200, json={"choices": []}))
        invalid = proxy.post("/v1/chat/completions", json=prompt())
    assert timeout.status_code == 504
    assert invalid.status_code == 502


def test_connection_error_is_sanitized(proxy: TestClient) -> None:
    with respx.mock:
        respx.post(GROQ).mock(side_effect=httpx.ConnectError("sensitive connection detail"))
        response = proxy.post("/v1/chat/completions", json=prompt())
    assert response.status_code == 502
    assert "sensitive" not in response.text


def test_streaming_is_buffered_and_scanned_before_delivery(proxy: TestClient) -> None:
    completion = {
        **COMPLETION,
        "choices": [{"index": 0, "message": {"content": "sk-abcdefghijklmnopqrstuv"}}],
    }
    with respx.mock:
        upstream = respx.post(GROQ).mock(return_value=httpx.Response(200, json=completion))
        response = proxy.post(
            "/v1/chat/completions",
            json=prompt(stream=True, stream_options={"include_usage": True}),
        )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert json.loads(upstream.calls.last.request.content)["stream"] is False
    events = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[-1] == "[DONE]"
    assert json.loads(events[0])["choices"][0]["delta"]["content"] == "[REDACTED]"
    assert json.loads(events[0])["choices"][0]["delta"]["role"] == "assistant"
    assert json.loads(events[-2])["usage"]["prompt_tokens"] == 2
    assert "sk-abcdefghijklmnopqrstuv" not in response.text


@pytest.mark.parametrize(
    ("body", "headers", "param"),
    [
        (prompt(), {"X-Tenant-ID": "../bad"}, "x-tenant-id"),
    ],
)
def test_unimplemented_options_are_rejected(
    proxy: TestClient, body: dict[str, object], headers: dict[str, str], param: str
) -> None:
    response = proxy.post("/v1/chat/completions", json=body, headers=headers)
    assert response.status_code == 400
    assert response.json()["error"]["param"] == param


def test_gateway_auth_is_enforced(proxy_settings: Settings) -> None:
    settings = proxy_settings.model_copy(update={"gateway_api_keys": SecretStr("client-key")})
    with respx.mock, TestClient(create_app(settings)) as client:
        upstream = respx.post(GROQ).mock(return_value=httpx.Response(200, json=COMPLETION))
        denied = client.post("/v1/chat/completions", json=prompt())
        wrong = client.post(
            "/v1/chat/completions", json=prompt(), headers={"Authorization": "Bearer wrong"}
        )
        allowed = client.post(
            "/v1/chat/completions", json=prompt(), headers={"Authorization": "Bearer client-key"}
        )
    assert denied.status_code == 401
    assert wrong.status_code == 401
    assert allowed.status_code == 200
    assert upstream.call_count == 1


def test_tenant_keys_cannot_select_another_tenant(proxy_settings: Settings) -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        tenant_api_keys='{"team-a":["key-a"],"team-b":["key-b"]}',  # type: ignore[arg-type]
        allow_unguarded_requests=True,
        default_cache_policy=CachePolicy.BYPASS,
        rate_limit_enabled=False,
        guardrails_embedding_enabled=False,
        telemetry_enabled=False,
        groq_api_key="test-key",  # type: ignore[arg-type]
    )
    with respx.mock, TestClient(create_app(settings)) as client:
        upstream = respx.post(GROQ).mock(return_value=httpx.Response(200, json=COMPLETION))
        denied = client.post(
            "/v1/chat/completions",
            json=prompt(),
            headers={"Authorization": "Bearer key-a", "X-Tenant-ID": "team-b"},
        )
        allowed = client.post(
            "/v1/chat/completions", json=prompt(), headers={"Authorization": "Bearer key-a"}
        )
    assert denied.status_code == 401
    assert allowed.status_code == 200
    assert upstream.call_count == 1


def test_tenant_rate_limit_override_applies_only_to_that_tenant(proxy: TestClient) -> None:
    proxy.app.state.settings = proxy.app.state.settings.model_copy(
        update={"rate_limit_enabled": True, "tenant_rate_limits": '{"demo": 5}'}
    )
    proxy.app.state.redis.eval = AsyncMock(return_value=0)
    with respx.mock:
        respx.post(GROQ).mock(return_value=httpx.Response(200, json=COMPLETION))
        for tenant in ("demo", "team-a"):
            proxy.post("/v1/chat/completions", json=prompt(), headers={"X-Tenant-ID": tenant})
    limits = [call.args[3] for call in proxy.app.state.redis.eval.await_args_list]
    assert limits == [5, proxy.app.state.settings.rate_limit_requests_per_minute]


@pytest.mark.parametrize(
    "value", ['{"demo": 0}', '{"demo": "5"}', '{"demo": true}', '{"bad id": 5}', "[]"]
)
def test_invalid_tenant_rate_limits_are_rejected(value: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, tenant_rate_limits=value)  # type: ignore[call-arg]
