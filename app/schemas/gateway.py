"""Gateway-specific enums, header contracts and shared models."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field


class CachePolicy(StrEnum):
    BYPASS = "bypass"
    EXACT = "exact"
    SEMANTIC = "semantic"  # exact lookup first, then semantic


class GuardrailsMode(StrEnum):
    ENFORCE = "enforce"
    AUDIT = "audit"


class CacheStatus(StrEnum):
    HIT_EXACT = "HIT-EXACT"
    HIT_SEMANTIC = "HIT-SEMANTIC"
    MISS = "MISS"
    BYPASS = "BYPASS"


class ProviderName(StrEnum):
    GROQ = "groq"
    GEMINI = "gemini"
    OPENROUTER = "openrouter"


class ModelTier(StrEnum):
    FAST = "fast"
    REASONING = "reasoning"
    FALLBACK = "fallback"
    JUDGE = "judge"


class GuardrailCategory(StrEnum):
    PII = "pii"
    SECRET = "secret"  # noqa: S105
    PROMPT_INJECTION = "prompt_injection"
    POLICY = "policy"


class GuardrailAction(StrEnum):
    BLOCKED = "blocked"
    MASKED = "masked"
    FLAGGED = "flagged"


class GuardrailStage(StrEnum):
    INPUT = "input"
    OUTPUT = "output"


class RequestHeaders:
    TENANT_ID = "x-tenant-id"
    CACHE_POLICY = "x-cache-policy"
    GUARDRAILS_MODE = "x-guardrails-mode"
    REQUEST_ID = "x-request-id"


class ResponseHeaders:
    TRACE_ID = "X-Trace-ID"
    CACHE_STATUS = "X-Cache-Status"
    PROVIDER_USED = "X-Provider-Used"
    MODEL_USED = "X-Model-Used"
    ROUTE_TIER = "X-Route-Tier"
    LATENCY_MS = "X-Latency-Ms"
    SIMULATED_COST_SAVED = "X-Simulated-Cost-Saved"
    GUARDRAIL_FLAGS = "X-Guardrail-Flags"
    CACHE_SIMILARITY = "X-Cache-Similarity"

    ALL: tuple[str, ...] = (
        TRACE_ID,
        CACHE_STATUS,
        PROVIDER_USED,
        MODEL_USED,
        ROUTE_TIER,
        LATENCY_MS,
        SIMULATED_COST_SAVED,
        GUARDRAIL_FLAGS,
        CACHE_SIMILARITY,
    )


TENANT_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")


class HeaderParseError(ValueError):
    def __init__(self, header: str, message: str) -> None:
        super().__init__(message)
        self.header = header


class GatewayRequestOptions(BaseModel):
    """Per-request gateway controls resolved from custom headers."""

    model_config = ConfigDict(frozen=True)

    tenant_id: str
    cache_policy: CachePolicy
    guardrails_mode: GuardrailsMode

    @classmethod
    def from_headers(
        cls,
        headers: Mapping[str, str],
        *,
        default_tenant_id: str,
        default_cache_policy: CachePolicy,
        default_guardrails_mode: GuardrailsMode,
    ) -> GatewayRequestOptions:
        tenant_id = (headers.get(RequestHeaders.TENANT_ID) or default_tenant_id).strip()
        if not TENANT_ID_PATTERN.fullmatch(tenant_id):
            raise HeaderParseError(
                RequestHeaders.TENANT_ID,
                "X-Tenant-ID must be 1-64 chars of [A-Za-z0-9._:-] starting with an alphanumeric.",
            )
        return cls(
            tenant_id=tenant_id,
            cache_policy=_parse_enum(
                headers, RequestHeaders.CACHE_POLICY, CachePolicy, default_cache_policy
            ),
            guardrails_mode=_parse_enum(
                headers, RequestHeaders.GUARDRAILS_MODE, GuardrailsMode, default_guardrails_mode
            ),
        )


E = TypeVar("E", bound=StrEnum)


def _parse_enum(headers: Mapping[str, str], header: str, enum_cls: type[E], default: E) -> E:
    raw = headers.get(header)
    if raw is None or not raw.strip():
        return default
    try:
        return enum_cls(raw.strip().lower())
    except ValueError:
        allowed = " | ".join(m.value for m in enum_cls)
        raise HeaderParseError(header, f"Invalid {header} '{raw}'. Allowed: {allowed}.") from None


class GuardrailFlag(BaseModel):
    stage: GuardrailStage
    category: GuardrailCategory
    action: GuardrailAction
    detector: str = Field(description="Detector that fired, e.g. 'regex:email' or 'entropy'.")
    count: int = Field(default=1, ge=1)
    score: float | None = Field(default=None, ge=0.0, le=1.0)


class TraceRecord(BaseModel):
    """One request's telemetry row, written asynchronously to Postgres."""

    trace_id: str
    tenant_id: str
    created_at: datetime
    provider: ProviderName | None
    model: str | None
    route_tier: ModelTier | None
    cache_status: CacheStatus
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    latency_ms: float = Field(ge=0.0)
    upstream_latency_ms: float | None = Field(default=None, ge=0.0)
    simulated_cost_usd: float = Field(default=0.0, ge=0.0)
    simulated_cost_saved_usd: float = Field(default=0.0, ge=0.0)
    failover_count: int = Field(default=0, ge=0)
    status_code: int
    error_type: str | None = None
    guardrail_flags: list[GuardrailFlag] = Field(default_factory=list)


class ProviderStatus(BaseModel):
    configured: bool
    base_url: str


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: str
    version: str
    environment: str
    providers: dict[ProviderName, ProviderStatus]
