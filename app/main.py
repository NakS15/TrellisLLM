"""TrellisLLM FastAPI application factory."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine

from app import __version__
from app.api.chat import router as chat_router
from app.api.evals import router as evals_router
from app.api.metrics import router as metrics_router
from app.cache.semantic import SemanticCache
from app.core.body_limit import RequestBodyLimitMiddleware
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.readiness import postgres_ready, redis_ready, trace_write_permissions_ready
from app.evals.jobs import EvalJobs
from app.evals.judge import Judge
from app.evals.store import EvalStore
from app.evals.worker import EvalWorker
from app.guardrails.injection import InjectionDetector
from app.schemas.gateway import (
    HealthResponse,
    ModelTier,
    ProviderName,
    ProviderStatus,
    RequestHeaders,
    ResponseHeaders,
)
from app.telemetry.retention import RetentionCleaner
from app.telemetry.writer import TraceWriter

logger = logging.getLogger("trellis")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, json_output=settings.log_json)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "startup",
            extra={
                "version": __version__,
                "environment": settings.environment,
                "auth_enabled": settings.auth_enabled,
                "providers_configured": [
                    p.value for p in ProviderName if settings.provider_api_key(p)
                ],
                "tiers": {t.value: "/".join(settings.tier_target(t)) for t in ModelTier},
            },
        )
        async with httpx.AsyncClient() as client:
            app.state.http_client = client
            redis = (
                Redis.from_url(settings.redis_url, ssl_check_hostname=True)
                if settings.environment == "production"
                else Redis.from_url(settings.redis_url)
            )
            app.state.redis = redis
            # Pre-ping replaces pooled connections closed while serverless Postgres slept.
            engine = create_async_engine(
                settings.database_url, pool_size=settings.database_pool_size, pool_pre_ping=True
            )
            app.state.semantic_cache = SemanticCache(engine, settings)
            app.state.eval_store = EvalStore(engine)
            app.state.eval_jobs = EvalJobs(engine)
            app.state.judge = Judge(client, settings)
            app.state.injection_detector = InjectionDetector(
                app.state.semantic_cache.embedder,
                settings.guardrails_injection_similarity_threshold,
            )
            if settings.eval_worker_enabled:
                app.state.eval_worker = EvalWorker(
                    app.state.eval_jobs,
                    app.state.eval_store,
                    settings,
                    app.state.judge,
                    app.state.injection_detector,
                )
                app.state.eval_worker.start()
            if settings.telemetry_enabled:
                app.state.telemetry = TraceWriter(engine)
            if settings.environment == "production":
                app.state.retention = RetentionCleaner(
                    engine,
                    app.state.telemetry,
                    app.state.eval_store,
                    app.state.eval_jobs,
                    settings.data_retention_days,
                )
                app.state.retention.start()

            app.state.embedding_warmed = False

            async def warmup_model() -> None:
                failures = 0
                while True:
                    try:
                        await app.state.semantic_cache.embedder.embed("readiness probe")
                        app.state.embedding_warmed = True
                        return
                    except Exception:
                        logger.exception("embedding_warmup_failed")
                        failures += 1
                        await asyncio.sleep(min(2 ** min(failures - 1, 6), 60))

            warmup = (
                asyncio.create_task(warmup_model())
                if settings.environment == "production"
                else None
            )
            try:
                yield
            finally:
                if warmup is not None and not warmup.done():
                    warmup.cancel()
                    await asyncio.gather(warmup, return_exceptions=True)
                if settings.environment == "production":
                    await app.state.retention.close()
                if settings.eval_worker_enabled:
                    await app.state.eval_worker.close()
                await redis.aclose()
                await engine.dispose()
        logger.info("shutdown")

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="Zero-cost LLMOps gateway, guardrails and evaluation proxy.",
        lifespan=lifespan,
    )
    app.state.settings = settings

    app.add_middleware(RequestBodyLimitMiddleware, max_bytes=settings.max_request_body_bytes)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            RequestHeaders.TENANT_ID,
            RequestHeaders.CACHE_POLICY,
            RequestHeaders.GUARDRAILS_MODE,
            RequestHeaders.REQUEST_ID,
        ],
        expose_headers=list(ResponseHeaders.ALL),
    )
    # Added last so it is outermost: every response (incl. CORS/errors) gets X-Trace-ID.
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)
    app.include_router(chat_router)
    app.include_router(evals_router)
    app.include_router(metrics_router)

    @app.get("/healthz", response_model=HealthResponse, tags=["ops"])
    async def healthz(request: Request) -> HealthResponse:
        cfg: Settings = request.app.state.settings
        providers = {
            p: ProviderStatus(
                configured=cfg.provider_api_key(p) is not None,
                base_url=cfg.provider_base_url(p),
            )
            for p in ProviderName
        }
        return HealthResponse(
            status="ok" if any(s.configured for s in providers.values()) else "degraded",
            service=cfg.app_name,
            version=__version__,
            environment=cfg.environment,
            providers=providers,
        )

    @app.get("/readyz", tags=["ops"])
    async def readyz(request: Request) -> JSONResponse:
        cfg: Settings = request.app.state.settings
        semantic: SemanticCache = request.app.state.semantic_cache
        redis: Redis = request.app.state.redis
        postgres_ok, redis_ok = await asyncio.gather(
            postgres_ready(semantic.engine), redis_ready(redis)
        )
        if postgres_ok and cfg.environment == "production":
            try:
                async with asyncio.timeout(3):
                    await semantic.ensure_schema()
                    await request.app.state.eval_store.ensure_schema()
                    await request.app.state.eval_jobs.ensure_schema()
                    await request.app.state.telemetry.ensure_schema()
                    postgres_ok = await trace_write_permissions_ready(semantic.engine)
            except (SQLAlchemyError, OSError, TimeoutError):
                logger.warning("readiness_schema_unavailable")
                postgres_ok = False
        requires_embedding = (
            cfg.guardrails_embedding_enabled or cfg.default_cache_policy.value == "semantic"
        )
        writer: TraceWriter | None = getattr(request.app.state, "telemetry", None)
        retention: RetentionCleaner | None = getattr(request.app.state, "retention", None)
        eval_worker: EvalWorker | None = getattr(request.app.state, "eval_worker", None)
        checks = {
            "postgres": postgres_ok,
            "redis": redis_ok,
            "providers": all(
                cfg.provider_api_key(cfg.tier_target(tier)[0]) is not None for tier in ModelTier
            ),
            "embedding": not requires_embedding
            or (
                bool(request.app.state.embedding_warmed)
                if cfg.environment == "production"
                else semantic.embedder.ready
            ),
            "telemetry": not cfg.telemetry_enabled or writer is not None,
            "retention": cfg.environment != "production"
            or bool(
                retention and retention.task and not retention.task.done() and retention.healthy
            ),
            "eval_worker": not cfg.eval_worker_enabled
            or bool(
                eval_worker
                and eval_worker.task
                and not eval_worker.task.done()
                and eval_worker.healthy
            ),
        }
        ready = all(checks.values())
        return JSONResponse(
            status_code=200 if ready else 503,
            content={"status": "ready" if ready else "not_ready", "checks": checks},
        )

    return app


app = create_app()
