from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.core.errors import AllProvidersUnavailableError, RateLimitError
from app.evals.judge import Judge
from app.evals.worker import EvalWorker, LeaseLostError
from app.providers.client import CompletionResult
from app.routing.complexity import Route
from app.schemas.evals import (
    EvalMetric,
    EvalRunRequest,
    EvalRunStatus,
    EvalRunSummary,
    EvalSample,
    EvalSampleResult,
    MetricScores,
)
from app.schemas.gateway import ModelTier, ProviderName
from app.schemas.openai import ChatCompletionRequest, ChatCompletionResponse
from tests.test_chat import COMPLETION, GROQ


def test_eval_queues_sanitized_sample_before_returning(proxy: TestClient) -> None:
    jobs = proxy.app.state.eval_jobs
    jobs.enqueue = AsyncMock()
    with respx.mock:
        upstream = respx.post(GROQ).mock(return_value=httpx.Response(200, json=COMPLETION))
        response = proxy.post(
            "/v1/evals/run",
            json={
                "samples": [
                    {
                        "id": "sample-1",
                        "question": "Who can I contact?",
                        "contexts": ["Contact alice@example.com."],
                        "ground_truth": "Contact support.",
                        "answer": "Contact support.",
                    }
                ]
            },
        )
    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    assert not upstream.called
    jobs.enqueue.assert_awaited_once()
    _, _, payload, summary = jobs.enqueue.await_args.args
    assert "alice@example.com" not in payload.model_dump_json()
    assert summary.run_id == response.json()["run_id"]


def test_eval_submission_fails_when_queue_is_unavailable(proxy: TestClient) -> None:
    proxy.app.state.eval_jobs.enqueue = AsyncMock(
        side_effect=AllProvidersUnavailableError("Evaluation database is unavailable.")
    )
    response = proxy.post(
        "/v1/evals/run",
        json={
            "samples": [{"id": "1", "question": "Hello?", "answer": "Hi"}],
            "metrics": ["answer_relevance"],
        },
    )
    assert response.status_code == 503


def test_eval_rejects_ids_that_collide_after_redaction(proxy: TestClient) -> None:
    jobs = proxy.app.state.eval_jobs
    jobs.enqueue = AsyncMock()
    response = proxy.post(
        "/v1/evals/run",
        json={
            "samples": [
                {"id": "alice@example.com", "question": "One?", "answer": "One"},
                {"id": "bob@example.com", "question": "Two?", "answer": "Two"},
            ],
            "metrics": ["answer_relevance"],
        },
    )
    assert response.status_code == 400
    jobs.enqueue.assert_not_awaited()


def test_eval_polling_uses_authenticated_tenant(proxy: TestClient) -> None:
    proxy.app.state.settings = proxy.app.state.settings.model_copy(
        update={"tenant_api_keys": SecretStr('{"team-a":["key-a"],"team-b":["key-b"]}')}
    )
    jobs = proxy.app.state.eval_jobs
    jobs.get = AsyncMock(return_value=None)
    response = proxy.get("/v1/evals/runs/run-1", headers={"Authorization": "Bearer key-b"})
    assert response.status_code == 404
    jobs.get.assert_awaited_once_with("team-b", "run-1")


def test_eval_rejects_missing_context_without_provider_call(proxy: TestClient) -> None:
    with respx.mock:
        upstream = respx.post(GROQ).mock(return_value=httpx.Response(200, json=COMPLETION))
        response = proxy.post(
            "/v1/evals/run",
            json={"samples": [{"id": "sample-1", "question": "Hello?", "answer": "Hi"}]},
        )
    assert response.status_code == 400
    assert not upstream.called


def test_eval_endpoint_applies_tenant_rate_limit(proxy: TestClient) -> None:
    proxy.app.state.settings.rate_limit_enabled = True
    proxy.app.state.redis.eval = AsyncMock(return_value=9)
    response = proxy.post(
        "/v1/evals/run",
        json={
            "samples": [{"id": "sample-1", "question": "Hello?", "answer": "Hi"}],
            "metrics": ["answer_relevance"],
        },
    )
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "9"


@pytest.mark.asyncio
async def test_eval_rejects_out_of_range_judge_scores(settings: Settings) -> None:
    scored = {
        **COMPLETION,
        "choices": [{"message": {"content": '{"answer_relevance": 2}'}}],
    }
    async with httpx.AsyncClient() as client:
        judge = Judge(client, settings)
        judge.request = AsyncMock(  # type: ignore[method-assign]
            return_value=CompletionResult(
                response=ChatCompletionResponse.model_validate(scored),
                route=Route(ProviderName.GROQ, "model", ModelTier.JUDGE),
            )
        )
        result = await judge.score(
            EvalSample(id="sample-1", question="Hello?", answer="Hi"),
            [EvalMetric.ANSWER_RELEVANCE],
        )
    assert result.error == "Judge returned invalid scores."
    assert result.scores.answer_relevance is None


@pytest.mark.asyncio
async def test_eval_worker_resumes_after_completed_sample(settings: Settings) -> None:
    samples = [
        EvalSample(id="1", question="A?", answer="A"),
        EvalSample(id="2", question="B?", answer="B"),
    ]
    body = EvalRunRequest(samples=samples, metrics=[EvalMetric.ANSWER_RELEVANCE])
    summary = EvalRunSummary(
        run_id="run",
        status=EvalRunStatus.RUNNING,
        dataset=None,
        judge_provider="groq",
        judge_model="judge",
        sample_count=2,
        mean_scores=MetricScores(),
        started_at=datetime.now(UTC),
        results=[EvalSampleResult(sample_id="1", scores=MetricScores(answer_relevance=0.8))],
    )
    judge = MagicMock()
    judge.score = AsyncMock(
        return_value=EvalSampleResult(sample_id="2", scores=MetricScores(answer_relevance=1.0))
    )
    conn = MagicMock()
    conn.scalar = AsyncMock(side_effect=["run", "run", None, "run"])
    conn.execute = AsyncMock()

    @asynccontextmanager
    async def connection():  # type: ignore[no-untyped-def]
        yield conn

    jobs = MagicMock()
    jobs.engine.begin.side_effect = connection
    jobs.engine.connect.side_effect = connection
    worker = EvalWorker(jobs, MagicMock(), settings, judge, MagicMock())
    await worker._process("tenant", "comparison", body, summary)
    judge.score.assert_awaited_once_with(samples[1], body.metrics)
    assert summary.status == EvalRunStatus.COMPLETED
    assert summary.mean_scores.answer_relevance == pytest.approx(0.9)
    assert conn.scalar.await_count == 4


@pytest.mark.asyncio
async def test_expired_worker_cannot_persist_progress(settings: Settings) -> None:
    conn = MagicMock()
    conn.scalar = AsyncMock(return_value=None)

    @asynccontextmanager
    async def connection():  # type: ignore[no-untyped-def]
        yield conn

    jobs = MagicMock()
    jobs.engine.begin.side_effect = connection
    worker = EvalWorker(jobs, MagicMock(), settings, MagicMock(), MagicMock())
    summary = EvalRunSummary(
        run_id="run",
        status=EvalRunStatus.RUNNING,
        dataset=None,
        judge_provider="groq",
        judge_model="judge",
        sample_count=1,
        mean_scores=MetricScores(),
        started_at=datetime.now(UTC),
    )
    with pytest.raises(LeaseLostError):
        await worker._save_progress(summary)


@pytest.mark.asyncio
async def test_judge_respects_provider_retry_after(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    route = Route(ProviderName.GROQ, "model", ModelTier.JUDGE)
    result = CompletionResult(
        response=ChatCompletionResponse.model_validate(COMPLETION), route=route
    )
    upstream = AsyncMock(
        side_effect=[RateLimitError("limited", headers={"Retry-After": "120"}), result]
    )
    sleeper = AsyncMock()
    monkeypatch.setattr("app.evals.judge.complete", upstream)
    monkeypatch.setattr("app.evals.judge.asyncio.sleep", sleeper)
    async with httpx.AsyncClient() as client:
        judge = Judge(client, settings)
        judge._wait_for_slot = AsyncMock()  # type: ignore[method-assign]
        request = ChatCompletionRequest.model_validate(
            {"messages": [{"role": "user", "content": "test"}]}
        )
        await judge.request(request, route)
    sleeper.assert_awaited_once_with(120)


def test_eval_submission_wakes_worker(proxy: TestClient) -> None:
    proxy.app.state.eval_jobs.enqueue = AsyncMock()
    worker = MagicMock()
    proxy.app.state.eval_worker = worker
    response = proxy.post(
        "/v1/evals/run",
        json={
            "samples": [{"id": "1", "question": "Hello?", "answer": "Hi"}],
            "metrics": ["answer_relevance"],
        },
    )
    assert response.status_code == 202
    worker.notify.assert_called_once()


@pytest.mark.asyncio
async def test_idle_worker_waits_for_notification_instead_of_polling(
    settings: Settings,
) -> None:
    claims = 0
    claimed = asyncio.Event()

    class Result:
        def mappings(self) -> Result:
            return self

        def one_or_none(self) -> None:
            return None

    async def execute(*_: object, **__: object) -> Result:
        nonlocal claims
        claims += 1
        claimed.set()
        return Result()

    conn = MagicMock()
    conn.execute = AsyncMock(side_effect=execute)

    @asynccontextmanager
    async def connection():  # type: ignore[no-untyped-def]
        yield conn

    jobs = MagicMock()
    jobs.ensure_schema = AsyncMock()
    jobs.engine.begin.side_effect = connection
    store = MagicMock()
    store.ensure_schema = AsyncMock()
    worker = EvalWorker(jobs, store, settings, MagicMock(), MagicMock())
    worker.start()
    try:
        await asyncio.wait_for(claimed.wait(), timeout=2)
        await asyncio.sleep(0.2)
        assert claims == 1
        claimed.clear()
        worker.notify()
        await asyncio.wait_for(claimed.wait(), timeout=0.5)
        assert claims == 2
    finally:
        await worker.close()


def test_eval_submission_is_denied_for_disabled_tenant(proxy: TestClient) -> None:
    proxy.app.state.settings = proxy.app.state.settings.model_copy(
        update={"eval_disabled_tenants": "demo"}
    )
    proxy.app.state.eval_jobs.enqueue = AsyncMock()
    response = proxy.post(
        "/v1/evals/run",
        headers={"X-Tenant-ID": "demo"},
        json={
            "samples": [{"id": "1", "question": "Hello?", "answer": "Hi"}],
            "metrics": ["answer_relevance"],
        },
    )
    assert response.status_code == 403
    assert response.json()["error"]["type"] == "permission_error"
    proxy.app.state.eval_jobs.enqueue.assert_not_awaited()
