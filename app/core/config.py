"""Typed application settings loaded from environment / .env."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field, SecretStr, TypeAdapter, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.schemas.gateway import (
    TENANT_ID_PATTERN,
    CachePolicy,
    GuardrailsMode,
    ModelTier,
    ProviderName,
)

# Query params emitted by Neon/Supabase that asyncpg does not accept.
_UNSUPPORTED_PG_PARAMS = frozenset({"channel_binding", "options"})


def _csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        hide_input_in_errors=True,
    )

    # Service
    app_name: str = "TrellisLLM"
    environment: Literal["local", "dev", "staging", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_json: bool = True
    max_request_body_bytes: int = Field(default=1_048_576, ge=1024, le=10_485_760)
    default_tenant_id: str = "default"
    gateway_api_keys: SecretStr = SecretStr("")
    tenant_api_keys: SecretStr = SecretStr("{}")
    cors_allow_origins: str = "http://localhost:3000"
    allow_unguarded_requests: bool = False

    # Storage
    database_url: str = "postgresql+asyncpg://trellis:trellis@localhost:5432/trellis"
    database_pool_size: int = Field(default=5, ge=1, le=50)
    redis_url: str = "redis://localhost:6379/0"

    # Upstream providers
    groq_api_key: SecretStr | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    gemini_api_key: SecretStr | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_app_url: str = "http://localhost:8000"
    openrouter_app_title: str = "TrellisLLM"
    upstream_timeout_seconds: float = Field(default=30.0, gt=0)
    upstream_max_retries: int = Field(default=2, ge=0, le=10)

    # Model tiers
    fast_provider: ProviderName = ProviderName.GROQ
    fast_model: str = "openai/gpt-oss-20b"
    reasoning_provider: ProviderName = ProviderName.GEMINI
    reasoning_model: str = "gemini-3.8-flash"
    fallback_provider: ProviderName = ProviderName.OPENROUTER
    fallback_model: str = "nvidia/nemotron-3.5-lightning:free"
    judge_provider: ProviderName = ProviderName.GROQ
    judge_model: str = "openai/gpt-oss-120b"

    # Routing
    routing_complexity_threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    routing_long_prompt_tokens: int = Field(default=1200, ge=1)

    # Cache
    default_cache_policy: CachePolicy = CachePolicy.SEMANTIC
    exact_cache_ttl_seconds: int = Field(default=3600, ge=1)
    semantic_cache_ttl_seconds: int = Field(default=86400, ge=1)
    semantic_similarity_threshold: float = Field(default=0.92, ge=0.0, le=1.0)
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = Field(default=384, ge=1)

    # Guardrails
    default_guardrails_mode: GuardrailsMode = GuardrailsMode.ENFORCE
    allow_guardrail_audit_in_production: bool = False
    guardrails_embedding_enabled: bool = True
    guardrails_injection_similarity_threshold: float = Field(default=0.82, ge=0.0, le=1.0)
    guardrails_secret_entropy_threshold: float = Field(default=4.0, ge=0.0)

    # Rate limiting
    rate_limit_enabled: bool = True
    rate_limit_requests_per_minute: int = Field(default=60, ge=1)
    # JSON map of tenant ID to requests per minute, e.g. {"demo": 5}; others use the default.
    tenant_rate_limits: str = "{}"

    # Evals
    eval_worker_enabled: bool = True
    # Comma-separated tenants that may not submit evaluation jobs, e.g. a public demo tenant.
    eval_disabled_tenants: str = ""
    eval_worker_idle_poll_seconds: float = Field(default=3600.0, ge=1.0)
    eval_judge_concurrency: int = Field(default=2, ge=1, le=16)
    eval_judge_rpm: int = Field(default=25, ge=1)
    eval_max_retries: int = Field(default=5, ge=0, le=10)
    eval_dataset_dir: str = "data/golden"
    eval_regression_threshold: float = Field(default=0.05, ge=0.0, le=1.0)

    # Telemetry
    telemetry_enabled: bool = True
    data_retention_days: int = Field(default=30, ge=1, le=3650)
    # Simulated cost benchmark
    benchmark_model_name: str = "gpt-4o"
    benchmark_input_usd_per_1m: float = Field(default=2.50, ge=0.0)
    benchmark_output_usd_per_1m: float = Field(default=10.00, ge=0.0)

    @field_validator("database_url")
    @classmethod
    def _normalize_database_url(cls, value: str) -> str:
        """Accept raw Neon/Supabase URLs and rewrite them for SQLAlchemy + asyncpg."""
        parts = urlsplit(value.strip())
        scheme = parts.scheme
        if scheme in {"postgres", "postgresql", "postgresql+psycopg", "postgresql+psycopg2"}:
            scheme = "postgresql+asyncpg"
        if scheme != "postgresql+asyncpg":
            raise ValueError("DATABASE_URL must be a PostgreSQL URL.")

        query: list[tuple[str, str]] = []
        for key, val in parse_qsl(parts.query, keep_blank_values=True):
            if key in _UNSUPPORTED_PG_PARAMS:
                continue
            query.append(("ssl" if key == "sslmode" else key, val))
        return urlunsplit((scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))

    @property
    def cors_origins(self) -> list[str]:
        return _csv(self.cors_allow_origins)

    @property
    def api_keys(self) -> frozenset[str]:
        return frozenset(_csv(self.gateway_api_keys.get_secret_value()))

    @property
    def auth_enabled(self) -> bool:
        return bool(self.api_keys or self.tenant_keys)

    @property
    def tenant_rate_limit_overrides(self) -> dict[str, int]:
        return TypeAdapter(dict[str, int]).validate_json(self.tenant_rate_limits)

    def rate_limit_for(self, tenant: str) -> int:
        return self.tenant_rate_limit_overrides.get(tenant, self.rate_limit_requests_per_minute)

    def evals_allowed(self, tenant: str) -> bool:
        return tenant not in set(_csv(self.eval_disabled_tenants))

    @field_validator("tenant_rate_limits")
    @classmethod
    def _validate_tenant_rate_limits(cls, value: str) -> str:
        try:
            data = json.loads(value or "{}")
        except ValueError:
            raise ValueError("TENANT_RATE_LIMITS must be a JSON object.") from None
        if not isinstance(data, dict) or not all(
            isinstance(tenant, str)
            and TENANT_ID_PATTERN.fullmatch(tenant)
            and type(limit) is int
            and limit >= 1
            for tenant, limit in data.items()
        ):
            raise ValueError("TENANT_RATE_LIMITS must map tenant IDs to positive integers.")
        return value or "{}"

    @property
    def tenant_keys(self) -> dict[str, list[str]]:
        return TypeAdapter(dict[str, list[str]]).validate_json(
            self.tenant_api_keys.get_secret_value()
        )

    @model_validator(mode="after")
    def _validate_tenant_keys(self) -> Settings:
        try:
            data = json.loads(self.tenant_api_keys.get_secret_value())
        except ValueError:
            raise ValueError("TENANT_API_KEYS must be a JSON object.") from None
        if not isinstance(data, dict):
            raise ValueError("TENANT_API_KEYS must be a JSON object.")
        seen: set[str] = set(self.api_keys)
        for tenant, keys in data.items():
            if not isinstance(tenant, str) or not TENANT_ID_PATTERN.fullmatch(tenant):
                raise ValueError("TENANT_API_KEYS contains an invalid tenant ID.")
            if not isinstance(keys, list) or not keys:
                raise ValueError("Each tenant must have a nonempty array of keys.")
            for key in keys:
                if not isinstance(key, str) or not key or key.strip() != key or key in seen:
                    raise ValueError("Tenant API keys must be unique, nonempty strings.")
                seen.add(key)
        if self.environment == "production" and not data:
            raise ValueError("Production requires TENANT_API_KEYS.")
        if self.environment == "production" and self.allow_unguarded_requests:
            raise ValueError("Unguarded forwarding cannot be enabled in production.")
        if self.environment == "production":
            if self.api_keys:
                raise ValueError("Production does not allow legacy gateway keys.")
            if any(len(key.encode("utf-8")) < 32 for keys in data.values() for key in keys):
                raise ValueError("Production tenant keys must be at least 32 bytes.")
            if not self.rate_limit_enabled or not self.telemetry_enabled:
                raise ValueError("Production requires rate limiting and telemetry.")
            if not self.eval_worker_enabled:
                raise ValueError("Production requires the evaluation worker.")
            if not self.guardrails_embedding_enabled:
                raise ValueError("Production requires the embedding guardrail.")
            if self.default_guardrails_mode != GuardrailsMode.ENFORCE:
                raise ValueError("Production requires enforced guardrails by default.")
            if self.embedding_dim != 384:
                raise ValueError("Production requires 384-dimensional embeddings.")

            database = urlsplit(self.database_url)
            ssl_values = [
                value
                for key, value in parse_qsl(database.query, keep_blank_values=True)
                if key == "ssl"
            ]
            if not database.hostname or ssl_values != ["verify-full"]:
                raise ValueError("Production DATABASE_URL requires sslmode=verify-full.")
            redis = urlsplit(self.redis_url)
            redis_pairs = parse_qsl(redis.query, keep_blank_values=True)
            redis_params = dict(redis_pairs)
            if (
                redis.scheme != "rediss"
                or not redis.hostname
                or len(redis_params) != len(redis_pairs)
                or redis_params.get("ssl_cert_reqs", "required").lower() != "required"
                or redis_params.get("ssl_check_hostname", "true").lower() not in {"true", "1"}
            ):
                raise ValueError("Production REDIS_URL requires verified TLS.")
            for provider in ProviderName:
                parts = urlsplit(self.provider_base_url(provider))
                if (
                    parts.scheme != "https"
                    or not parts.hostname
                    or parts.username is not None
                    or parts.password is not None
                    or parts.query
                    or parts.fragment
                ):
                    raise ValueError("Production provider URLs must use HTTPS without credentials.")
            for origin in self.cors_origins:
                parts = urlsplit(origin)
                if (
                    parts.scheme != "https"
                    or not parts.hostname
                    or parts.username is not None
                    or parts.password is not None
                    or parts.path
                    or parts.query
                    or parts.fragment
                ):
                    raise ValueError("Production CORS origins must be explicit HTTPS origins.")
        return self

    def provider_api_key(self, provider: ProviderName) -> SecretStr | None:
        key: SecretStr | None = getattr(self, f"{provider.value}_api_key")
        return key if key and key.get_secret_value() else None

    def provider_base_url(self, provider: ProviderName) -> str:
        url: str = getattr(self, f"{provider.value}_base_url")
        return url.rstrip("/")

    def tier_target(self, tier: ModelTier) -> tuple[ProviderName, str]:
        provider: ProviderName = getattr(self, f"{tier.value}_provider")
        model: str = getattr(self, f"{tier.value}_model")
        return provider, model

    def simulated_cost_usd(self, prompt_tokens: int, completion_tokens: int) -> float:
        """Cost of the same token volume on the paid benchmark model."""
        return (
            prompt_tokens * self.benchmark_input_usd_per_1m
            + completion_tokens * self.benchmark_output_usd_per_1m
        ) / 1_000_000


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
