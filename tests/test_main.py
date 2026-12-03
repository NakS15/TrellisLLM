from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import RateLimitError
from app.main import create_app


def test_healthz_reports_configured_providers(client: TestClient) -> None:
    resp = client.get("/healthz")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == "TrellisLLM"
    assert body["providers"]["groq"]["configured"] is True
    assert body["providers"]["gemini"]["configured"] is False
    assert len(resp.headers["X-Trace-ID"]) == 32


def test_healthz_degraded_without_any_provider_key() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        groq_api_key=None,
        gemini_api_key=None,
        openrouter_api_key=None,
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/healthz").json()["status"] == "degraded"


@pytest.mark.parametrize(
    ("incoming", "echoed"),
    [("client-req-12345", True), ("bad id with spaces", False)],
)
def test_request_id_is_echoed_only_when_safe(
    client: TestClient, incoming: str, echoed: bool
) -> None:
    resp = client.get("/healthz", headers={"X-Request-ID": incoming})

    assert (resp.headers["X-Trace-ID"] == incoming) is echoed


def test_unknown_route_returns_openai_error_shape(client: TestClient) -> None:
    resp = client.get("/v1/does-not-exist")

    assert resp.status_code == 404
    assert resp.json() == {
        "error": {"message": "Not Found", "type": "not_found_error", "param": None, "code": None}
    }
    assert "X-Trace-ID" in resp.headers


def test_gateway_errors_and_unhandled_errors_use_openai_shape(settings: Settings) -> None:
    app = create_app(settings)

    @app.get("/boom/ratelimit")
    async def _ratelimited() -> None:
        raise RateLimitError("Tenant quota exceeded.", headers={"Retry-After": "7"})

    @app.get("/boom/crash")
    async def _crash() -> None:
        raise RuntimeError("secret internal detail")

    with TestClient(app, raise_server_exceptions=False) as client:
        limited = client.get("/boom/ratelimit")
        crashed = client.get("/boom/crash")

    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "7"
    assert limited.json()["error"] == {
        "message": "Tenant quota exceeded.",
        "type": "rate_limit_error",
        "param": None,
        "code": "rate_limit_exceeded",
    }
    assert crashed.status_code == 500
    assert crashed.json()["error"]["message"] == "Internal server error."
    assert "secret" not in crashed.text
