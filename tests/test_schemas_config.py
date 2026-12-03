from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.schemas.evals import EvalRunRequest, EvalSample
from app.schemas.gateway import (
    CachePolicy,
    GatewayRequestOptions,
    GuardrailsMode,
    HeaderParseError,
)
from app.schemas.openai import ChatCompletionRequest

_DEFAULTS = {
    "default_tenant_id": "default",
    "default_cache_policy": CachePolicy.SEMANTIC,
    "default_guardrails_mode": GuardrailsMode.ENFORCE,
}


def test_gateway_options_defaults_and_case_insensitive_parsing() -> None:
    assert GatewayRequestOptions.from_headers({}, **_DEFAULTS) == GatewayRequestOptions(
        tenant_id="default",
        cache_policy=CachePolicy.SEMANTIC,
        guardrails_mode=GuardrailsMode.ENFORCE,
    )
    opts = GatewayRequestOptions.from_headers(
        {"x-tenant-id": "acme-prod", "x-cache-policy": "BYPASS", "x-guardrails-mode": " audit "},
        **_DEFAULTS,
    )
    assert (opts.tenant_id, opts.cache_policy, opts.guardrails_mode) == (
        "acme-prod",
        CachePolicy.BYPASS,
        GuardrailsMode.AUDIT,
    )


@pytest.mark.parametrize(
    ("headers", "bad_header"),
    [
        ({"x-cache-policy": "forever"}, "x-cache-policy"),
        ({"x-guardrails-mode": "off"}, "x-guardrails-mode"),
        ({"x-tenant-id": "../etc"}, "x-tenant-id"),
        ({"x-tenant-id": "a" * 65}, "x-tenant-id"),
    ],
)
def test_gateway_options_reject_invalid_headers(headers: dict[str, str], bad_header: str) -> None:
    with pytest.raises(HeaderParseError) as exc_info:
        GatewayRequestOptions.from_headers(headers, **_DEFAULTS)
    assert exc_info.value.header == bad_header


def test_chat_request_passthrough_and_text_content() -> None:
    req = ChatCompletionRequest.model_validate(
        {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "hello"},
                        {"type": "image_url", "image_url": {"url": "https://x/y.png"}},
                        {"type": "text", "text": "world"},
                    ],
                }
            ],
            "reasoning_effort": "low",
        }
    )

    assert req.model == "auto"
    assert req.messages[0].text_content() == "hello\nworld"
    payload = req.upstream_payload("openai/gpt-oss-20b")
    assert payload["model"] == "openai/gpt-oss-20b"
    assert payload["reasoning_effort"] == "low"
    assert payload["messages"][0]["content"][1]["image_url"]["url"] == "https://x/y.png"
    assert "temperature" not in payload


def test_chat_request_requires_messages() -> None:
    with pytest.raises(ValidationError):
        ChatCompletionRequest.model_validate({"model": "x", "messages": []})


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "postgres://u:p@ep-x.neon.tech/db?sslmode=require&channel_binding=require",
            "postgresql+asyncpg://u:p@ep-x.neon.tech/db?ssl=require",
        ),
        (
            "postgresql://u:p@db.supabase.co:5432/postgres",
            "postgresql+asyncpg://u:p@db.supabase.co:5432/postgres",
        ),
    ],
)
def test_database_url_is_normalized_for_asyncpg(raw: str, expected: str) -> None:
    assert Settings(_env_file=None, database_url=raw).database_url == expected  # type: ignore[call-arg]


def test_database_url_rejects_non_postgres() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url="mysql://u:p@h/db")  # type: ignore[call-arg]


def test_settings_helpers() -> None:
    s = Settings(
        _env_file=None,  # type: ignore[call-arg]
        gateway_api_keys=" k1, ,k2 ",  # type: ignore[arg-type]
        groq_api_key="",  # type: ignore[arg-type]
    )
    assert s.api_keys == frozenset({"k1", "k2"})
    assert s.provider_api_key(s.fast_provider) is None
    assert s.simulated_cost_usd(1_000_000, 1_000_000) == pytest.approx(12.50)


@pytest.mark.parametrize(
    "keys",
    ['{"a":["same"],"b":["same"]}', '{"bad/tenant":["key"]}', '{"a":[]}', "[]"],
)
def test_tenant_keys_reject_ambiguous_or_invalid_mappings(keys: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, tenant_api_keys=keys)  # type: ignore[call-arg,arg-type]


def test_production_requires_tenant_keys() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, environment="production")  # type: ignore[call-arg]


@pytest.mark.parametrize("dataset", ["../secrets.jsonl", "/etc/passwd", "golden.json", "a/b.jsonl"])
def test_eval_request_rejects_unsafe_dataset_names(dataset: str) -> None:
    with pytest.raises(ValidationError):
        EvalRunRequest(dataset=dataset)


def test_eval_request_requires_exactly_one_source() -> None:
    sample = EvalSample(id="1", question="q")
    with pytest.raises(ValidationError):
        EvalRunRequest()
    with pytest.raises(ValidationError):
        EvalRunRequest(dataset="golden.jsonl", samples=[sample])
    assert EvalRunRequest(dataset="golden.jsonl").dataset == "golden.jsonl"
