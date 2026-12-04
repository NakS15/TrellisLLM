"""Rate-limited evaluation endpoint."""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError
from redis.asyncio import Redis

from app.core.auth import authorize
from app.core.config import Settings
from app.core.errors import AllProvidersUnavailableError, InvalidRequestError, PermissionDeniedError
from app.core.operational import require_operational
from app.evals.jobs import EvalJobs
from app.guardrails.injection import InjectionDetector
from app.guardrails.scanner import scan_value
from app.ratelimit.sliding_window import check_rate_limit
from app.schemas.evals import (
    EvalMetric,
    EvalRunRequest,
    EvalRunStatus,
    EvalRunSummary,
    EvalSample,
    MetricScores,
)
from app.schemas.gateway import GatewayRequestOptions, GuardrailStage, HeaderParseError, ModelTier
from app.schemas.openai import ChatCompletionRequest, ChatMessage

router = APIRouter()


def _read_dataset(directory: str, name: str) -> list[EvalSample]:
    root = Path(directory).resolve()
    try:
        path = (root / name).resolve(strict=True)
        if path.parent != root or path.stat().st_size > 2_000_000:
            raise InvalidRequestError(
                "Dataset must be a file inside the dataset directory under 2 MB."
            )
        lines = path.read_text(encoding="utf-8").splitlines()
        if len(lines) > 500:
            raise InvalidRequestError("Dataset cannot exceed 500 samples.")
        return [EvalSample.model_validate_json(line) for line in lines if line.strip()]
    except (OSError, UnicodeError, ValidationError):
        raise InvalidRequestError("Dataset could not be read or contains invalid JSONL.") from None


def _validate_samples(samples: list[EvalSample], metrics: list[EvalMetric]) -> None:
    if not samples or len({sample.id for sample in samples}) != len(samples):
        raise InvalidRequestError("Samples must be nonempty and have unique IDs.")
    for sample in samples:
        if (EvalMetric.FAITHFULNESS in metrics or EvalMetric.CONTEXT_RECALL in metrics) and not any(
            context.strip() for context in sample.contexts
        ):
            raise InvalidRequestError("Faithfulness and context recall require contexts.")
        if EvalMetric.CONTEXT_RECALL in metrics and not sample.ground_truth:
            raise InvalidRequestError("Context recall requires ground_truth.")


@router.post("/v1/evals/run", response_model=EvalRunSummary, status_code=202, tags=["evals"])
async def run_eval(body: EvalRunRequest, request: Request) -> EvalRunSummary:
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
    if not settings.evals_allowed(tenant):
        raise PermissionDeniedError("Evaluation jobs are disabled for this tenant.")
    require_operational(request, settings)
    if "tenant_id" in body.model_fields_set and body.tenant_id != tenant:
        raise InvalidRequestError("Evaluation tenant does not match the authorized tenant.")
    if not settings.guardrails_embedding_enabled and not settings.allow_unguarded_requests:
        raise AllProvidersUnavailableError("Unguarded evaluation forwarding is disabled.")
    if len(set(body.metrics)) != len(body.metrics):
        raise InvalidRequestError("Evaluation metrics must not contain duplicates.")
    if settings.rate_limit_enabled:
        redis: Redis = request.app.state.redis
        await check_rate_limit(redis, tenant, settings.rate_limit_for(tenant))
    samples = (
        await asyncio.to_thread(_read_dataset, settings.eval_dataset_dir, body.dataset)
        if body.dataset is not None
        else list(body.samples or [])
    )
    if body.max_samples is not None:
        samples = samples[: body.max_samples]
    _validate_samples(samples, body.metrics)
    sanitized = []
    detector: InjectionDetector = request.app.state.injection_detector
    for sample in samples:
        result = scan_value(
            sample.model_dump(mode="json"),
            stage=GuardrailStage.INPUT,
            enforce=True,
            entropy_threshold=settings.guardrails_secret_entropy_threshold,
        )
        clean = EvalSample.model_validate(result.value)
        if settings.guardrails_embedding_enabled:
            await detector.scan(
                ChatCompletionRequest(
                    messages=[ChatMessage(role="user", content=clean.model_dump_json())]
                ),
                enforce=True,
            )
        sanitized.append(clean)
    _validate_samples(sanitized, body.metrics)
    comparison = {
        "samples": [sample.model_dump(exclude={"answer"}) for sample in sanitized],
        "metrics": sorted(body.metrics),
        "answer_model": body.answer_model,
        "judge": settings.tier_target(ModelTier.JUDGE),
    }
    key = hashlib.sha256(json.dumps(comparison, sort_keys=True).encode()).hexdigest()
    provider, model = settings.tier_target(ModelTier.JUDGE)
    summary = EvalRunSummary(
        run_id=uuid.uuid4().hex,
        status=EvalRunStatus.QUEUED,
        dataset=body.dataset,
        judge_provider=provider.value,
        judge_model=model,
        sample_count=len(sanitized),
        mean_scores=MetricScores(),
        started_at=datetime.now(UTC),
    )
    payload = body.model_copy(
        update={"dataset": None, "samples": sanitized, "max_samples": None, "tenant_id": tenant}
    )
    jobs: EvalJobs = request.app.state.eval_jobs
    await jobs.enqueue(tenant, key, payload, summary)
    worker = getattr(request.app.state, "eval_worker", None)
    if worker is not None:
        worker.notify()
    return summary


@router.get("/v1/evals/runs/{run_id}", response_model=EvalRunSummary, tags=["evals"])
async def get_eval(run_id: str, request: Request) -> EvalRunSummary:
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
    if settings.rate_limit_enabled:
        redis: Redis = request.app.state.redis
        await check_rate_limit(redis, tenant, settings.rate_limit_for(tenant))
    jobs: EvalJobs = request.app.state.eval_jobs
    summary = await jobs.get(tenant, run_id)
    if summary is None:
        raise HTTPException(status_code=404, detail="Evaluation run not found.")
    return summary
