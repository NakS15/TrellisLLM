"""Tenant-scoped telemetry summary."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Query, Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.auth import authorize
from app.core.config import Settings
from app.core.errors import AllProvidersUnavailableError, InvalidRequestError
from app.evals.store import EvalStore
from app.schemas.evals import MetricScores
from app.schemas.gateway import GatewayRequestOptions, HeaderParseError, ProviderName
from app.schemas.metrics import (
    CacheMetrics,
    CostMetrics,
    EvalMetricsSnapshot,
    GuardrailMetrics,
    LatencyMetrics,
    MetricsSummary,
    ProviderMetrics,
)
from app.telemetry.writer import TraceWriter

router = APIRouter()


@router.get("/v1/metrics/summary", response_model=MetricsSummary, tags=["metrics"])
async def metrics_summary(
    request: Request, hours: int = Query(default=24, ge=1, le=720)
) -> MetricsSummary:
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
    tenant = authorize(request, settings, options).tenant_id
    if not settings.telemetry_enabled:
        raise AllProvidersUnavailableError("Telemetry is disabled.")
    writer: TraceWriter = request.app.state.telemetry
    eval_store: EvalStore = request.app.state.eval_store
    end = datetime.now(UTC)
    start = end - timedelta(hours=hours)
    params = {"tenant": tenant, "start": start, "end": end}
    try:
        await writer.ensure_schema()
        async with writer.engine.connect() as conn:
            row = (
                (
                    await conn.execute(
                        text(
                            """SELECT count(*) AS total,
                        count(*) FILTER (WHERE status_code >= 400) AS errors,
                        count(*) FILTER (WHERE cache_status = 'HIT-EXACT') AS exact,
                        count(*) FILTER (WHERE cache_status = 'HIT-SEMANTIC') AS semantic,
                        count(*) FILTER (WHERE cache_status = 'MISS') AS miss,
                        count(*) FILTER (WHERE cache_status = 'BYPASS') AS bypass,
                        COALESCE(sum(prompt_tokens), 0) AS prompt_tokens,
                        COALESCE(sum(completion_tokens), 0) AS completion_tokens,
                        COALESCE(sum(simulated_cost_usd), 0) AS cost,
                        COALESCE(sum(simulated_cost_saved_usd), 0) AS saved,
                        COALESCE(sum(failover_count), 0) AS failovers,
                        percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms) AS p50,
                        percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95,
                        percentile_cont(0.99) WITHIN GROUP (ORDER BY latency_ms) AS p99
                        FROM gateway_traces
                        WHERE tenant_id=:tenant AND created_at>=:start AND created_at<=:end"""
                        ),
                        params,
                    )
                )
                .mappings()
                .one()
            )
            providers = (
                (
                    await conn.execute(
                        text(
                            """SELECT provider, count(*) AS requests,
                        count(*) FILTER (WHERE status_code>=400) AS errors,
                        count(*) FILTER (WHERE status_code=429) AS limited
                        FROM gateway_traces WHERE tenant_id=:tenant
                        AND created_at>=:start AND created_at<=:end AND provider IS NOT NULL
                        GROUP BY provider"""
                        ),
                        params,
                    )
                )
                .mappings()
                .all()
            )
            flags = (
                (
                    await conn.execute(
                        text(
                            """SELECT flag->>'action' AS action, flag->>'category' AS category,
                        count(*) AS count FROM gateway_traces,
                        LATERAL jsonb_array_elements(guardrail_flags) AS flag
                        WHERE tenant_id=:tenant AND created_at>=:start AND created_at<=:end
                        GROUP BY flag->>'action', flag->>'category'"""
                        ),
                        params,
                    )
                )
                .mappings()
                .all()
            )
    except SQLAlchemyError:
        raise AllProvidersUnavailableError("Telemetry database is unavailable.") from None
    latest, previous = await eval_store.snapshot(tenant)

    hit_count = row["exact"] + row["semantic"]
    eligible = hit_count + row["miss"]
    guardrails = GuardrailMetrics()
    for flag in flags:
        action, category, count = flag["action"], flag["category"], flag["count"]
        if action in {"blocked", "masked", "flagged"}:
            setattr(guardrails, action, getattr(guardrails, action) + count)
        guardrails.by_category[category] = guardrails.by_category.get(category, 0) + count
    return MetricsSummary(
        window_start=start,
        window_end=end,
        tenant_id=tenant,
        total_requests=row["total"],
        error_requests=row["errors"],
        prompt_tokens=row["prompt_tokens"],
        completion_tokens=row["completion_tokens"],
        cache=CacheMetrics(
            hit_exact=row["exact"],
            hit_semantic=row["semantic"],
            miss=row["miss"],
            bypass=row["bypass"],
            hit_rate=hit_count / eligible if eligible else 0,
        ),
        cost=CostMetrics(
            benchmark_model=settings.benchmark_model_name,
            simulated_cost_usd=row["cost"],
            simulated_cost_saved_usd=row["saved"],
        ),
        latency=LatencyMetrics(p50_ms=row["p50"], p95_ms=row["p95"], p99_ms=row["p99"]),
        providers={
            ProviderName(item["provider"]): ProviderMetrics(
                requests=item["requests"], errors=item["errors"], rate_limited=item["limited"]
            )
            for item in providers
        },
        failover_count=row["failovers"],
        guardrails=guardrails,
        evals=EvalMetricsSnapshot(
            latest_run_id=latest.run_id if latest else None,
            latest_scores=latest.mean_scores,
            previous_scores=previous.mean_scores if previous else MetricScores(),
            regression_detected=bool(latest and latest.regressions),
        )
        if latest
        else EvalMetricsSnapshot(),
    )
