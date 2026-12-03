from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import ValidationError
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.main import create_app
from tests.test_chat import COMPLETION, GROQ, prompt


def production_settings(**overrides: object) -> Settings:
    config: dict[str, object] = {
        "environment": "production",
        "tenant_api_keys": json.dumps({"team-a": ["a" * 40]}),
        "database_url": "postgresql://user:pass@db.example/app?sslmode=verify-full",
        "redis_url": "rediss://default:pass@redis.example:6379/0",
        "cors_allow_origins": "https://dashboard.example",
        **overrides,
    }
    return Settings(_env_file=None, **config)  # type: ignore[arg-type,call-arg]


def test_valid_managed_production_configuration() -> None:
    settings = production_settings()
    assert settings.environment == "production"
    assert "ssl=verify-full" in settings.database_url


@pytest.mark.parametrize(
    "overrides",
    [
        {"tenant_api_keys": '{"team-a":["short"]}'},
        {"gateway_api_keys": "legacy-key"},
        {"database_url": "postgresql://user:pass@db.example/app?sslmode=require"},
        {"database_url": "postgresql://user:pass@db.example/app?ssl=&sslmode=verify-full"},
        {"redis_url": "redis://redis.example:6379/0"},
        {"redis_url": "rediss://redis.example:6379/0?ssl_cert_reqs=none"},
        {"redis_url": "rediss://redis.example:6379/0?ssl_check_hostname=false"},
        {"redis_url": "rediss://redis.example/0?ssl_check_hostname=false&ssl_check_hostname=true"},
        {"cors_allow_origins": "http://dashboard.example"},
        {"groq_base_url": "http://provider.example/v1"},
        {"groq_base_url": "https://user:secret@provider.example/v1"},
        {"rate_limit_enabled": False},
        {"telemetry_enabled": False},
        {"eval_worker_enabled": False},
        {"guardrails_embedding_enabled": False},
        {"default_guardrails_mode": "audit"},
        {"embedding_dim": 128},
    ],
)
def test_production_rejects_unsafe_configuration(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        production_settings(**overrides)


def test_validation_error_does_not_render_database_credentials() -> None:
    with pytest.raises(ValidationError) as error:
        production_settings(database_url="postgresql://user:sensitive-secret@db.example/app")
    assert "sensitive-secret" not in str(error.value)


def test_production_redis_client_verifies_hostname(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = MagicMock()
    redis.aclose = AsyncMock()
    factory = MagicMock(return_value=redis)
    monkeypatch.setattr("app.main.Redis.from_url", factory)
    monkeypatch.setattr(
        "app.cache.semantic.LocalEmbedder.embed", AsyncMock(return_value=[0.0] * 384)
    )
    settings = production_settings()
    with TestClient(create_app(settings)):
        pass
    factory.assert_called_once_with(settings.redis_url, ssl_check_hostname=True)


def test_production_readiness_checks_schema_permissions(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeEngine:
        dispose = AsyncMock()

        @asynccontextmanager
        async def connect(self):  # type: ignore[no-untyped-def]
            yield type("Connection", (), {"scalar": AsyncMock(return_value=True)})()

    redis = MagicMock()
    redis.ping = AsyncMock(return_value=True)
    redis.aclose = AsyncMock()
    monkeypatch.setattr("app.main.Redis.from_url", MagicMock(return_value=redis))
    monkeypatch.setattr("app.main.create_async_engine", MagicMock(return_value=FakeEngine()))
    monkeypatch.setattr(
        "app.cache.semantic.LocalEmbedder.embed", AsyncMock(return_value=[0.0] * 384)
    )
    monkeypatch.setattr("app.telemetry.retention.RetentionCleaner.cleanup", AsyncMock())
    schema = AsyncMock()
    monkeypatch.setattr("app.cache.semantic.SemanticCache.ensure_schema", schema)
    monkeypatch.setattr("app.evals.store.EvalStore.ensure_schema", AsyncMock())
    monkeypatch.setattr("app.evals.jobs.EvalJobs.ensure_schema", AsyncMock())

    async def healthy_worker(worker):  # type: ignore[no-untyped-def]
        worker.healthy = True
        await asyncio.Event().wait()

    monkeypatch.setattr("app.evals.worker.EvalWorker._run", healthy_worker)
    monkeypatch.setattr("app.telemetry.writer.TraceWriter.ensure_schema", AsyncMock())
    monkeypatch.setattr("app.telemetry.retention.RetentionCleaner.cleanup", AsyncMock())
    settings = production_settings(
        groq_api_key="test", gemini_api_key="test", openrouter_api_key="test"
    )
    with TestClient(create_app(settings)) as client:
        ready = client.get("/readyz")
        assert ready.status_code == 200
        monkeypatch.setattr("app.main.trace_write_permissions_ready", AsyncMock(return_value=False))
        denied = client.get("/readyz")
        assert denied.status_code == 503
        assert denied.json()["checks"]["postgres"] is False
        schema.side_effect = SQLAlchemyError("sensitive database detail")
        failed = client.get("/readyz")
        assert failed.status_code == 503
        assert failed.json()["checks"]["postgres"] is False
        assert "sensitive database detail" not in failed.text


def test_production_audit_mode_requires_explicit_opt_in(proxy: TestClient) -> None:
    proxy.app.state.settings = proxy.app.state.settings.model_copy(
        update={"environment": "production"}
    )
    with respx.mock:
        upstream = respx.post(GROQ).mock(return_value=httpx.Response(200, json=COMPLETION))
        response = proxy.post(
            "/v1/chat/completions",
            json=prompt(),
            headers={"X-Guardrails-Mode": "audit"},
        )
    assert response.status_code == 400
    assert not upstream.called


def test_production_can_explicitly_enable_audit_mode(proxy: TestClient) -> None:
    proxy.app.state.settings = proxy.app.state.settings.model_copy(
        update={
            "environment": "production",
            "allow_guardrail_audit_in_production": True,
            "guardrails_embedding_enabled": True,
            "allow_unguarded_requests": False,
        }
    )
    writer = MagicMock()
    writer.last_write_failed = False
    proxy.app.state.telemetry = writer
    retention = MagicMock()
    retention.task.done.return_value = False
    retention.healthy = True
    proxy.app.state.retention = retention
    proxy.app.state.injection_detector.scan = AsyncMock(return_value=[])
    with respx.mock:
        upstream = respx.post(GROQ).mock(return_value=httpx.Response(200, json=COMPLETION))
        response = proxy.post(
            "/v1/chat/completions",
            json=prompt(),
            headers={"X-Guardrails-Mode": "audit"},
        )
    assert response.status_code == 200
    assert upstream.called


def test_readiness_checks_dependencies_without_leaking_errors(proxy: TestClient) -> None:
    class FakeEngine:
        @asynccontextmanager
        async def connect(self):  # type: ignore[no-untyped-def]
            yield type("Connection", (), {"scalar": AsyncMock(return_value=True)})()

    proxy.app.state.semantic_cache.engine = FakeEngine()
    proxy.app.state.redis.ping = AsyncMock(return_value=True)
    ready = proxy.get("/readyz")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"

    proxy.app.state.redis.ping = AsyncMock(side_effect=RedisConnectionError("secret detail"))
    failed = proxy.get("/readyz")
    assert failed.status_code == 503
    assert failed.json()["checks"]["redis"] is False
    assert "secret detail" not in failed.text


def test_production_does_not_send_requests_when_telemetry_is_unavailable(proxy: TestClient) -> None:
    proxy.app.state.settings = proxy.app.state.settings.model_copy(
        update={"environment": "production"}
    )
    with respx.mock:
        upstream = respx.post(GROQ).mock(return_value=httpx.Response(200, json=COMPLETION))
        response = proxy.post("/v1/chat/completions", json=prompt())
    assert response.status_code == 503
    assert not upstream.called


def test_production_evaluations_require_healthy_retention(proxy: TestClient) -> None:
    proxy.app.state.settings = proxy.app.state.settings.model_copy(
        update={"environment": "production"}
    )
    writer = MagicMock()
    writer.last_write_failed = False
    proxy.app.state.telemetry = writer
    retention = MagicMock()
    retention.task.done.return_value = False
    retention.healthy = False
    proxy.app.state.retention = retention
    response = proxy.post(
        "/v1/evals/run",
        json={
            "samples": [{"id": "sample-1", "question": "Hello?", "answer": "Hi"}],
            "metrics": ["answer_relevance"],
        },
    )
    assert response.status_code == 503
