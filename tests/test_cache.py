from __future__ import annotations

from unittest.mock import AsyncMock

import fakeredis.aioredis
import httpx
import respx
from fastapi.testclient import TestClient

from app.cache.exact import CachedCompletion
from app.routing.complexity import select_route
from app.schemas.gateway import ModelTier, ProviderName
from app.schemas.openai import ChatCompletionRequest, ChatCompletionResponse
from tests.test_chat import COMPLETION, GROQ, prompt


def test_exact_cache_isolates_tenants_and_request_parameters(proxy: TestClient) -> None:
    proxy.app.state.redis = fakeredis.aioredis.FakeRedis()
    headers = {"X-Cache-Policy": "exact", "X-Tenant-ID": "tenant-a"}
    with respx.mock:
        upstream = respx.post(GROQ).mock(return_value=httpx.Response(200, json=COMPLETION))
        first = proxy.post("/v1/chat/completions", json=prompt(), headers=headers)
        hit = proxy.post("/v1/chat/completions", json=prompt(), headers=headers)
        other_tenant = proxy.post(
            "/v1/chat/completions",
            json=prompt(),
            headers={**headers, "X-Tenant-ID": "tenant-b"},
        )
        other_parameters = proxy.post(
            "/v1/chat/completions", json=prompt(temperature=0.4), headers=headers
        )
    assert first.status_code == hit.status_code == 200
    assert first.headers["X-Cache-Status"] == "MISS"
    assert hit.headers["X-Cache-Status"] == "HIT-EXACT"
    assert float(hit.headers["X-Simulated-Cost-Saved"]) > 0
    assert other_tenant.headers["X-Cache-Status"] == "MISS"
    assert other_parameters.headers["X-Cache-Status"] == "MISS"
    assert upstream.call_count == 3


def test_semantic_hit_and_context_partition(proxy: TestClient) -> None:
    proxy.app.state.redis = fakeredis.aioredis.FakeRedis()
    semantic = proxy.app.state.semantic_cache
    entry = CachedCompletion(
        response=ChatCompletionResponse.model_validate(COMPLETION),
        provider=ProviderName.GROQ,
        model="openai/gpt-oss-20b",
        tier=ModelTier.FAST,
        output_flags=[],
    )
    semantic.embedder.embed = AsyncMock(return_value=[1.0] + [0.0] * 383)
    semantic.lookup = AsyncMock(return_value=(entry, 0.95678))
    with respx.mock:
        upstream = respx.post(GROQ).mock(return_value=httpx.Response(200, json=COMPLETION))
        response = proxy.post(
            "/v1/chat/completions",
            json=prompt(),
            headers={"X-Cache-Policy": "semantic", "X-Tenant-ID": "tenant-a"},
        )
    assert response.status_code == 200
    assert response.headers["X-Cache-Status"] == "HIT-SEMANTIC"
    assert response.headers["X-Cache-Similarity"] == "0.9568"
    assert not upstream.called
    assert semantic.lookup.await_args.args[0] == "tenant-a"


def test_semantic_scope_changes_with_context_parameters_and_tenant(proxy_settings: object) -> None:
    from app.cache.semantic import semantic_input
    from app.core.config import Settings

    assert isinstance(proxy_settings, Settings)
    original = ChatCompletionRequest.model_validate(prompt("Hello", temperature=0.1))
    similar = ChatCompletionRequest.model_validate(prompt("Hi", temperature=0.1))
    changed = ChatCompletionRequest.model_validate(prompt("Hi", temperature=0.8))
    route = select_route(original, proxy_settings)
    scope, _ = semantic_input("a", route, original, proxy_settings.embedding_model)
    assert semantic_input("a", route, similar, proxy_settings.embedding_model)[0] == scope
    assert semantic_input("a", route, changed, proxy_settings.embedding_model)[0] != scope
    assert semantic_input("b", route, original, proxy_settings.embedding_model)[0] != scope
