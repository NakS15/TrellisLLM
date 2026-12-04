"""Postgres vector cache, with local embeddings loaded on first use."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.cache.exact import CachedCompletion
from app.core.config import Settings
from app.core.errors import AllProvidersUnavailableError, InvalidRequestError
from app.routing.complexity import Route
from app.schemas.openai import ChatCompletionRequest


class LocalEmbedder:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._model: object | None = None
        self._lock = threading.Lock()

    @property
    def ready(self) -> bool:
        return self._model is not None

    def _embed(self, value: str) -> list[float]:
        from fastembed import TextEmbedding

        with self._lock:
            if self._model is None:
                self._model = TextEmbedding(model_name=self.settings.embedding_model)
            if not isinstance(self._model, TextEmbedding):
                raise RuntimeError("Embedding model has an unexpected type.")
            return [float(item) for item in next(iter(self._model.embed([value])))]

    async def embed(self, value: str) -> list[float]:
        vector = await asyncio.to_thread(self._embed, value)
        if len(vector) != 384:
            raise AllProvidersUnavailableError("Embedding model must produce 384 dimensions.")
        return vector


def semantic_input(
    tenant_id: str, route: Route, body: ChatCompletionRequest, embedding_model: str
) -> tuple[str, str]:
    if not body.messages or body.messages[-1].role != "user":
        raise InvalidRequestError("Semantic cache requires a final user message.")
    content = body.messages[-1].content
    if not isinstance(content, str) or not content.strip():
        raise InvalidRequestError(
            "Semantic cache requires a nonempty plain-text final user message."
        )
    payload = body.upstream_payload(route.model)
    payload["messages"][-1]["content"] = ""
    scope = {
        "tenant": tenant_id,
        "provider": route.provider,
        "model": route.model,
        "embedding_model": embedding_model,
        "request": payload,
    }
    encoded = json.dumps(scope, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode()).hexdigest(), content


class SemanticCache:
    def __init__(self, engine: AsyncEngine, settings: Settings) -> None:
        self.engine = engine
        self.settings = settings
        self.embedder = LocalEmbedder(settings)
        self._initialized = False
        self._init_lock = asyncio.Lock()

    async def ensure_schema(self) -> None:
        if self._initialized:
            return
        async with self._init_lock:
            if self._initialized:
                return
            async with self.engine.begin() as conn:
                await conn.execute(
                    text(
                        """CREATE TABLE IF NOT EXISTS semantic_cache (
                        cache_key TEXT PRIMARY KEY, tenant_id TEXT NOT NULL,
                        provider TEXT NOT NULL, model TEXT NOT NULL, scope TEXT NOT NULL,
                        embedding vector(384) NOT NULL, completion JSONB NOT NULL,
                        expires_at TIMESTAMPTZ NOT NULL)"""
                    )
                )
                await conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS semantic_cache_scope_idx "
                        "ON semantic_cache (tenant_id, provider, model, scope)"
                    )
                )
            self._initialized = True

    async def lookup(
        self, tenant: str, route: Route, scope: str, vector: list[float]
    ) -> tuple[CachedCompletion, float] | None:
        """Return the closest cached completion at or above the threshold, with its similarity."""
        try:
            await self.ensure_schema()
            async with self.engine.connect() as conn:
                result = await conn.execute(
                    text(
                        """SELECT completion::text,
                        1 - (embedding <=> CAST(:embedding AS vector)) AS similarity
                        FROM semantic_cache
                        WHERE tenant_id=:tenant AND provider=:provider AND model=:model
                        AND scope=:scope AND expires_at > now()
                        AND 1 - (embedding <=> CAST(:embedding AS vector)) >= :threshold
                        ORDER BY embedding <=> CAST(:embedding AS vector) LIMIT 1"""
                    ),
                    {
                        "tenant": tenant,
                        "provider": route.provider.value,
                        "model": route.model,
                        "scope": scope,
                        "embedding": json.dumps(vector),
                        "threshold": self.settings.semantic_similarity_threshold,
                    },
                )
                row = result.one_or_none()
        except SQLAlchemyError:
            raise AllProvidersUnavailableError("Semantic cache is unavailable.") from None
        if row is None:
            return None
        try:
            return CachedCompletion.model_validate_json(row[0]), float(row[1])
        except ValueError:
            raise AllProvidersUnavailableError(
                "Semantic cache contains an invalid entry."
            ) from None

    async def store(
        self,
        key: str,
        tenant: str,
        route: Route,
        scope: str,
        vector: list[float],
        value: CachedCompletion,
    ) -> None:
        try:
            await self.ensure_schema()
            async with self.engine.begin() as conn:
                await conn.execute(
                    text(
                        """INSERT INTO semantic_cache
                        (cache_key, tenant_id, provider, model, scope, embedding,
                         completion, expires_at)
                        VALUES (:key, :tenant, :provider, :model, :scope,
                        CAST(:embedding AS vector),
                        CAST(:completion AS jsonb), now() + :ttl * interval '1 second')
                        ON CONFLICT (cache_key) DO UPDATE SET embedding=EXCLUDED.embedding,
                        completion=EXCLUDED.completion, expires_at=EXCLUDED.expires_at"""
                    ),
                    {
                        "key": key,
                        "tenant": tenant,
                        "provider": route.provider.value,
                        "model": route.model,
                        "scope": scope,
                        "embedding": json.dumps(vector),
                        "completion": value.model_dump_json(),
                        "ttl": self.settings.semantic_cache_ttl_seconds,
                    },
                )
        except SQLAlchemyError:
            raise AllProvidersUnavailableError("Semantic cache is unavailable.") from None
