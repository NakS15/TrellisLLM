from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.main import create_app
from app.schemas.gateway import CachePolicy


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        log_json=True,
        groq_api_key="gsk_test",  # type: ignore[arg-type]
        gemini_api_key=None,
        openrouter_api_key=None,
        rate_limit_enabled=False,
        guardrails_embedding_enabled=False,
        telemetry_enabled=False,
        eval_worker_enabled=False,
    )


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings), raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def proxy_settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "allow_unguarded_requests": True,
            "default_cache_policy": CachePolicy.BYPASS,
            "gemini_api_key": SecretStr("gemini-test"),
            "openrouter_api_key": SecretStr("openrouter-test"),
        }
    )


@pytest.fixture
def proxy(proxy_settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(proxy_settings), raise_server_exceptions=False) as test_client:
        yield test_client
