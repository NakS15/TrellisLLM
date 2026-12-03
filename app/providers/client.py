"""OpenAI-compatible upstream calls with a single failover on transient errors."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx
from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import (
    AllProvidersUnavailableError,
    RateLimitError,
    UpstreamError,
    UpstreamTimeoutError,
)
from app.routing.complexity import Route
from app.schemas.gateway import ModelTier, ProviderName
from app.schemas.openai import ChatCompletionRequest, ChatCompletionResponse

logger = logging.getLogger(__name__)

# Rate limits, temporary upstream unavailability, and timeouts fail over; others do not.
_FAILOVER_STATUSES = frozenset({429, 502, 503, 504})


@dataclass(frozen=True)
class CompletionResult:
    response: ChatCompletionResponse
    route: Route
    failover_count: int = 0


async def complete(
    client: httpx.AsyncClient,
    settings: Settings,
    request: ChatCompletionRequest,
    route: Route,
    *,
    allow_failover: bool = True,
) -> CompletionResult:
    fallback = _fallback_route(settings, route) if allow_failover else None
    failover_count = 0
    try:
        response: httpx.Response | None = await _send(client, settings, request, route)
    except UpstreamTimeoutError:
        if fallback is None:
            raise
        response = None
    if fallback is not None and (response is None or response.status_code in _FAILOVER_STATUSES):
        logger.info(
            "provider_failover",
            extra={
                "provider": route.provider.value,
                "upstream_status": response.status_code if response is not None else "timeout",
                "fallback": fallback.provider.value,
            },
        )
        route = fallback
        failover_count = 1
        response = await _send(client, settings, request, route)
    assert response is not None

    if response.status_code == 429:
        retry_after = response.headers.get("retry-after")
        headers = {"Retry-After": retry_after} if retry_after else None
        raise RateLimitError("Upstream rate limit exceeded.", headers=headers)
    if not response.is_success:
        logger.warning(
            "upstream_error",
            extra={"provider": route.provider.value, "upstream_status": response.status_code},
        )
        raise UpstreamError("Upstream provider returned an error.")
    try:
        payload = response.json()
        if not isinstance(payload, dict) or not {
            "id",
            "object",
            "created",
            "model",
            "choices",
        }.issubset(payload):
            raise ValueError("Missing completion fields")
        completion = ChatCompletionResponse.model_validate(payload)
    except (ValueError, ValidationError):
        raise UpstreamError("Upstream provider returned an invalid response.") from None
    return CompletionResult(response=completion, route=route, failover_count=failover_count)


def _fallback_route(settings: Settings, route: Route) -> Route | None:
    provider, model = settings.tier_target(ModelTier.FALLBACK)
    if (provider, model) == (route.provider, route.model) or not settings.provider_api_key(
        provider
    ):
        return None
    return Route(provider, model, ModelTier.FALLBACK)


async def _send(
    client: httpx.AsyncClient, settings: Settings, request: ChatCompletionRequest, route: Route
) -> httpx.Response:
    key = settings.provider_api_key(route.provider)
    if key is None:
        raise AllProvidersUnavailableError(f"Provider '{route.provider.value}' is not configured.")
    headers = {"Authorization": f"Bearer {key.get_secret_value()}"}
    if route.provider == ProviderName.OPENROUTER:
        headers["HTTP-Referer"] = settings.openrouter_app_url
        headers["X-OpenRouter-Title"] = settings.openrouter_app_title
    try:
        return await client.post(
            f"{settings.provider_base_url(route.provider)}/chat/completions",
            headers=headers,
            json=request.upstream_payload(route.model),
            timeout=settings.upstream_timeout_seconds,
        )
    except httpx.TimeoutException:
        raise UpstreamTimeoutError("Upstream provider timed out.") from None
    except httpx.RequestError:
        raise UpstreamError("Could not reach upstream provider.") from None
