"""Tenant-scoped exact response cache."""

from __future__ import annotations

import hashlib
import json

from pydantic import BaseModel, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.errors import AllProvidersUnavailableError
from app.schemas.gateway import GuardrailFlag, ModelTier, ProviderName
from app.schemas.openai import ChatCompletionRequest, ChatCompletionResponse


class CachedCompletion(BaseModel):
    response: ChatCompletionResponse
    provider: ProviderName
    model: str
    tier: ModelTier
    output_flags: list[GuardrailFlag]


def exact_key(
    tenant_id: str, provider: ProviderName, model: str, body: ChatCompletionRequest
) -> str:
    payload = {
        "tenant": tenant_id,
        "provider": provider,
        "model": model,
        "request": body.upstream_payload(model),
    }
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "trellis:chat:v1:" + hashlib.sha256(serialized.encode("utf-8")).hexdigest()


async def get_exact(redis: Redis, key: str) -> CachedCompletion | None:
    try:
        payload = await redis.get(key)
    except RedisError:
        raise AllProvidersUnavailableError("Exact cache is unavailable.") from None
    if payload is None:
        return None
    try:
        return CachedCompletion.model_validate_json(payload)
    except (ValidationError, ValueError):
        raise AllProvidersUnavailableError("Exact cache contains an invalid entry.") from None


async def put_exact(redis: Redis, key: str, value: CachedCompletion, settings: Settings) -> None:
    try:
        await redis.set(key, value.model_dump_json(), ex=settings.exact_cache_ttl_seconds)
    except RedisError:
        raise AllProvidersUnavailableError("Exact cache is unavailable.") from None
