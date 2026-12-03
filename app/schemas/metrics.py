"""Response contract for GET /v1/metrics/summary."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.evals import MetricScores
from app.schemas.gateway import GuardrailCategory, ProviderName


class CacheMetrics(BaseModel):
    hit_exact: int = 0
    hit_semantic: int = 0
    miss: int = 0
    bypass: int = 0
    hit_rate: float = Field(default=0.0, ge=0.0, le=1.0)


class CostMetrics(BaseModel):
    benchmark_model: str
    simulated_cost_usd: float = 0.0
    simulated_cost_saved_usd: float = 0.0
    actual_cost_usd: float | None = None


class LatencyMetrics(BaseModel):
    p50_ms: float | None = None
    p95_ms: float | None = None
    p99_ms: float | None = None


class ProviderMetrics(BaseModel):
    requests: int = 0
    errors: int = 0
    rate_limited: int = 0
    failovers_from: int = 0


class GuardrailMetrics(BaseModel):
    blocked: int = 0
    masked: int = 0
    flagged: int = 0
    by_category: dict[GuardrailCategory, int] = Field(default_factory=dict)


class EvalMetricsSnapshot(BaseModel):
    latest_run_id: str | None = None
    latest_scores: MetricScores = Field(default_factory=MetricScores)
    previous_scores: MetricScores = Field(default_factory=MetricScores)
    regression_detected: bool = False


class MetricsSummary(BaseModel):
    window_start: datetime
    window_end: datetime
    tenant_id: str | None = None
    total_requests: int = 0
    error_requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cache: CacheMetrics = Field(default_factory=CacheMetrics)
    cost: CostMetrics
    latency: LatencyMetrics = Field(default_factory=LatencyMetrics)
    providers: dict[ProviderName, ProviderMetrics] = Field(default_factory=dict)
    failover_count: int = 0
    guardrails: GuardrailMetrics = Field(default_factory=GuardrailMetrics)
    evals: EvalMetricsSnapshot = Field(default_factory=EvalMetricsSnapshot)
