"""Chat completions endpoint for the routing-only development stage."""

from __future__ import annotations

import time

import httpx
from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis

from app.api.streaming import completion_events
from app.cache.exact import CachedCompletion, exact_key, get_exact, put_exact
from app.cache.semantic import SemanticCache, semantic_input
from app.core.auth import authorize
from app.core.config import Settings
from app.core.errors import (
    AllProvidersUnavailableError,
    GuardrailViolationError,
    InvalidRequestError,
)
from app.core.operational import require_operational
from app.guardrails.injection import InjectionDetector
from app.guardrails.scanner import scan_request, scan_response
from app.providers.client import complete
from app.ratelimit.sliding_window import check_rate_limit
from app.routing.complexity import select_route
from app.schemas.gateway import (
    CachePolicy,
    GatewayRequestOptions,
    GuardrailAction,
    GuardrailCategory,
    GuardrailFlag,
    GuardrailsMode,
    GuardrailStage,
    HeaderParseError,
    RequestHeaders,
    ResponseHeaders,
)
from app.schemas.openai import ChatCompletionRequest, ChatCompletionResponse

router = APIRouter()


@router.post(
    "/v1/chat/completions",
    response_model=ChatCompletionResponse,
    response_model_exclude_unset=True,
    tags=["chat"],
)
async def chat_completions(
    body: ChatCompletionRequest, request: Request, response: Response
) -> ChatCompletionResponse | StreamingResponse:
    started = time.perf_counter()
    settings: Settings = request.app.state.settings
    try:
        options = GatewayRequestOptions.from_headers(
            request.headers,
            default_tenant_id=settings.default_tenant_id,
            default_cache_policy=settings.default_cache_policy,
            default_guardrails_mode=settings.default_guardrails_mode,
        )
    except HeaderParseError as exc:
        raise InvalidRequestError(str(exc), param=exc.header) from None
    options = authorize(request, settings, options)
    if (
        settings.environment == "production"
        and options.guardrails_mode == GuardrailsMode.AUDIT
        and not settings.allow_guardrail_audit_in_production
    ):
        raise InvalidRequestError(
            "Audit mode is disabled in production.", param=RequestHeaders.GUARDRAILS_MODE
        )
    trace = request.scope["state"].setdefault("telemetry", {})
    trace["tenant_id"] = options.tenant_id
    require_operational(request, settings)
    if not settings.guardrails_embedding_enabled and not settings.allow_unguarded_requests:
        raise AllProvidersUnavailableError(
            "Embedding guardrail is disabled. Unguarded forwarding is disabled."
        )
    redis: Redis = request.app.state.redis
    if settings.rate_limit_enabled:
        await check_rate_limit(redis, options.tenant_id, settings.rate_limit_for(options.tenant_id))
    stream = body.stream
    include_usage = bool(body.stream_options and body.stream_options.get("include_usage"))
    if stream:
        body = body.model_copy(update={"stream": False, "stream_options": None})

    enforce = options.guardrails_mode == GuardrailsMode.ENFORCE
    try:
        body, input_flags = scan_request(
            body, enforce=enforce, entropy_threshold=settings.guardrails_secret_entropy_threshold
        )
        if settings.guardrails_embedding_enabled:
            detector: InjectionDetector = request.app.state.injection_detector
            input_flags.extend(await detector.scan(body, enforce=enforce))
    except GuardrailViolationError as exc:
        trace["guardrail_flags"] = [
            GuardrailFlag(
                stage=GuardrailStage.INPUT,
                category=(
                    GuardrailCategory.PROMPT_INJECTION
                    if "injection" in exc.message.lower()
                    else GuardrailCategory.POLICY
                ),
                action=GuardrailAction.BLOCKED,
                detector="input_gate",
            )
        ]
        raise
    route = select_route(body, settings)
    trace.update(
        provider=route.provider,
        model=route.model,
        route_tier=route.tier,
        cache_status="BYPASS" if options.cache_policy == CachePolicy.BYPASS else "MISS",
    )
    key = exact_key(options.tenant_id, route.provider, route.model, body)
    cached = await get_exact(redis, key) if options.cache_policy != CachePolicy.BYPASS else None
    cache_status = "HIT-EXACT"
    semantic: SemanticCache = request.app.state.semantic_cache
    vector: list[float] | None = None
    scope: str | None = None
    similarity: float | None = None
    if cached is None and options.cache_policy == CachePolicy.SEMANTIC:
        scope, text = semantic_input(options.tenant_id, route, body, settings.embedding_model)
        vector = await semantic.embedder.embed(text)
        match = await semantic.lookup(options.tenant_id, route, scope, vector)
        if match is not None:
            cached, similarity = match
        cache_status = "HIT-SEMANTIC"
    if cached is not None:
        completion = cached.response
        output_flags = cached.output_flags
        provider, model, tier = cached.provider, cached.model, cached.tier
    else:
        client: httpx.AsyncClient = request.app.state.http_client
        result = await complete(client, settings, body, route)
        completion, output_flags = scan_response(
            result.response,
            enforce=enforce,
            entropy_threshold=settings.guardrails_secret_entropy_threshold,
        )
        provider, model, tier = result.route.provider, result.route.model, result.route.tier
        cache_status = "BYPASS" if options.cache_policy == CachePolicy.BYPASS else "MISS"
        trace["failover_count"] = result.failover_count
        if options.cache_policy != CachePolicy.BYPASS and result.route == route:
            entry = CachedCompletion(
                response=completion,
                provider=provider,
                model=model,
                tier=tier,
                output_flags=output_flags,
            )
            if options.cache_policy == CachePolicy.SEMANTIC:
                assert scope is not None and vector is not None
                await semantic.store(key, options.tenant_id, route, scope, vector, entry)
            await put_exact(redis, key, entry, settings)
    response.headers[ResponseHeaders.CACHE_STATUS] = cache_status
    if cache_status == "HIT-SEMANTIC" and similarity is not None:
        response.headers[ResponseHeaders.CACHE_SIMILARITY] = f"{similarity:.4f}"
    response.headers[ResponseHeaders.PROVIDER_USED] = provider.value
    response.headers[ResponseHeaders.MODEL_USED] = model
    response.headers[ResponseHeaders.ROUTE_TIER] = tier.value
    response.headers[ResponseHeaders.LATENCY_MS] = f"{(time.perf_counter() - started) * 1000:.2f}"
    usage = completion.usage
    saved = (
        settings.simulated_cost_usd(usage.prompt_tokens, usage.completion_tokens)
        if cached is not None and usage is not None
        else 0.0
    )
    response.headers[ResponseHeaders.SIMULATED_COST_SAVED] = f"{saved:.8f}"
    response.headers[ResponseHeaders.GUARDRAIL_FLAGS] = ",".join(
        sorted(
            {f"{flag.stage}:{flag.category}:{flag.action}" for flag in input_flags + output_flags}
        )
    )
    trace.update(
        provider=provider,
        model=model,
        route_tier=tier,
        cache_status=cache_status,
        prompt_tokens=usage.prompt_tokens if usage else 0,
        completion_tokens=usage.completion_tokens if usage else 0,
        simulated_cost_usd=(
            settings.simulated_cost_usd(usage.prompt_tokens, usage.completion_tokens)
            if usage and cached is None
            else 0.0
        ),
        simulated_cost_saved_usd=saved,
        guardrail_flags=input_flags + output_flags,
    )
    if stream:
        headers = {key: value for key, value in response.headers.items()}
        return StreamingResponse(
            completion_events(completion, include_usage=include_usage),
            media_type="text/event-stream",
            headers=headers,
        )
    return completion
