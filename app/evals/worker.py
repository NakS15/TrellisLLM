"""Single database-coordinated worker for resumable evaluation jobs."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.errors import InvalidRequestError, TrellisError
from app.evals.jobs import EvalJobs
from app.evals.judge import Judge
from app.evals.store import EvalStore
from app.guardrails.injection import InjectionDetector
from app.guardrails.scanner import scan_request, scan_response, scan_value
from app.routing.complexity import select_route
from app.schemas.evals import (
    EvalRunRequest,
    EvalRunStatus,
    EvalRunSummary,
    EvalSample,
    EvalSampleResult,
    MetricScores,
)
from app.schemas.gateway import GuardrailStage
from app.schemas.openai import ChatCompletionRequest, ChatMessage

logger = logging.getLogger(__name__)

_LEASE_SECONDS = 60
_HEARTBEAT_SECONDS = 15


class LeaseLostError(Exception):
    pass


async def _answer(
    sample: EvalSample,
    body: EvalRunRequest,
    settings: Settings,
    judge: Judge,
    detector: InjectionDetector,
) -> EvalSample:
    if sample.answer is not None:
        return sample
    request = ChatCompletionRequest(
        model=body.answer_model,
        messages=[
            ChatMessage(
                role="user",
                content=json.dumps(
                    {"question": sample.question, "contexts": sample.contexts}, ensure_ascii=False
                ),
            )
        ],
    )
    request, _ = scan_request(
        request, enforce=True, entropy_threshold=settings.guardrails_secret_entropy_threshold
    )
    result = await judge.request(request, select_route(request, settings))
    completion, _ = scan_response(
        result.response,
        enforce=True,
        entropy_threshold=settings.guardrails_secret_entropy_threshold,
    )
    if not completion.choices or not completion.choices[0].message.content:
        raise InvalidRequestError("Answer model returned no text.")
    answer_result = scan_value(
        completion.choices[0].message.content,
        stage=GuardrailStage.INPUT,
        enforce=True,
        entropy_threshold=settings.guardrails_secret_entropy_threshold,
    )
    if settings.guardrails_embedding_enabled:
        await detector.scan(
            ChatCompletionRequest(messages=[ChatMessage(role="user", content=answer_result.value)]),
            enforce=True,
        )
    return sample.model_copy(update={"answer": answer_result.value})


class EvalWorker:
    def __init__(
        self,
        jobs: EvalJobs,
        store: EvalStore,
        settings: Settings,
        judge: Judge,
        detector: InjectionDetector,
    ) -> None:
        self.jobs = jobs
        self.store = store
        self.settings = settings
        self.judge = judge
        self.detector = detector
        self.task: asyncio.Task[None] | None = None
        self.healthy = False
        self.owner = uuid.uuid4().hex
        self._wake = asyncio.Event()

    def notify(self) -> None:
        self._wake.set()

    def start(self) -> None:
        self.task = asyncio.create_task(self._run())

    async def close(self) -> None:
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def _run(self) -> None:
        while True:
            try:
                await self.jobs.ensure_schema()
                await self.store.ensure_schema()
                # Clear before claiming so a submission during the query is not missed.
                self._wake.clear()
                async with self.jobs.engine.begin() as conn:
                    row = (
                        (
                            await conn.execute(
                                text(
                                    """UPDATE eval_jobs SET status='running', lease_owner=:owner,
                                    lease_until=clock_timestamp() + (:seconds * interval '1 second')
                                    WHERE run_id=(SELECT run_id FROM eval_jobs
                                    WHERE status='queued' OR
                                    (status='running' AND lease_until < clock_timestamp())
                                    ORDER BY created_at, run_id FOR UPDATE SKIP LOCKED LIMIT 1)
                                    RETURNING tenant_id, comparison_key, payload::text,
                                    summary::text"""
                                ),
                                {"owner": self.owner, "seconds": _LEASE_SECONDS},
                            )
                        )
                        .mappings()
                        .one_or_none()
                    )
                self.healthy = True
                if row is None:
                    # Idle without querying so serverless Postgres can scale to zero.
                    try:
                        async with asyncio.timeout(self.settings.eval_worker_idle_poll_seconds):
                            await self._wake.wait()
                    except TimeoutError:
                        pass
                    continue
                body = EvalRunRequest.model_validate_json(row["payload"])
                summary = EvalRunSummary.model_validate_json(row["summary"])
                work = asyncio.create_task(
                    self._process(row["tenant_id"], row["comparison_key"], body, summary)
                )
                heartbeat = asyncio.create_task(self._heartbeat(summary.run_id))
                try:
                    done, _ = await asyncio.wait(
                        (work, heartbeat), return_when=asyncio.FIRST_COMPLETED
                    )
                    if work in done:
                        work.result()
                    else:
                        heartbeat.result()
                finally:
                    work.cancel()
                    heartbeat.cancel()
                    await asyncio.gather(work, heartbeat, return_exceptions=True)
                    await self._release(summary.run_id)
            except Exception:
                self.healthy = False
                logger.exception("eval_worker_failed")
                await asyncio.sleep(5)

    async def _release(self, run_id: str) -> None:
        try:
            async with asyncio.timeout(3), self.jobs.engine.begin() as conn:
                await conn.execute(
                    text(
                        """UPDATE eval_jobs SET lease_until=clock_timestamp()
                        WHERE run_id=:id AND status='running' AND lease_owner=:owner"""
                    ),
                    {"id": run_id, "owner": self.owner},
                )
        except (SQLAlchemyError, OSError, TimeoutError):
            logger.warning("eval_worker_lease_release_failed")

    async def _heartbeat(self, run_id: str) -> None:
        while True:
            await asyncio.sleep(_HEARTBEAT_SECONDS)
            async with self.jobs.engine.begin() as conn:
                updated = await conn.scalar(
                    text(
                        """UPDATE eval_jobs SET
                        lease_until=clock_timestamp() + (:seconds * interval '1 second')
                        WHERE run_id=:id AND status='running' AND lease_owner=:owner
                        AND lease_until > clock_timestamp() RETURNING run_id"""
                    ),
                    {"id": run_id, "owner": self.owner, "seconds": _LEASE_SECONDS},
                )
                if updated is None:
                    raise LeaseLostError("Evaluation lease expired.")

    async def _process(
        self,
        tenant: str,
        key: str,
        body: EvalRunRequest,
        summary: EvalRunSummary,
    ) -> None:
        assert body.samples is not None
        summary.status = EvalRunStatus.RUNNING
        await self._save_progress(summary)
        done = {result.sample_id for result in summary.results}
        for sample in body.samples:
            if sample.id in done:
                continue
            try:
                answered = await _answer(sample, body, self.settings, self.judge, self.detector)
                result = await self.judge.score(answered, body.metrics)
            except TrellisError:
                result = EvalSampleResult(
                    sample_id=sample.id, scores=MetricScores(), error="Answer generation failed."
                )
            summary.results.append(result)
            summary.failed_count = sum(item.error is not None for item in summary.results)
            await self._save_progress(summary)

        async with self.jobs.engine.connect() as conn:
            baseline_json = await conn.scalar(
                text(
                    """SELECT result::text FROM eval_runs
                    WHERE tenant_id=:tenant AND comparison_key=:key
                    AND result->>'status' = 'completed'
                    ORDER BY finished_at DESC LIMIT 1"""
                ),
                {"tenant": tenant, "key": key},
            )
        baseline = EvalRunSummary.model_validate_json(baseline_json) if baseline_json else None
        for metric in body.metrics:
            values = [
                getattr(result.scores, metric.value)
                for result in summary.results
                if result.error is None
            ]
            numbers = [value for value in values if value is not None]
            if numbers:
                setattr(summary.mean_scores, metric.value, sum(numbers) / len(numbers))
            if baseline:
                previous = getattr(baseline.mean_scores, metric.value)
                current = getattr(summary.mean_scores, metric.value)
                if (
                    previous is not None
                    and current is not None
                    and previous - current > self.settings.eval_regression_threshold
                ):
                    summary.regressions[metric] = current - previous
        summary.baseline_run_id = baseline.run_id if baseline else None
        summary.status = EvalRunStatus.FAILED if summary.failed_count else EvalRunStatus.COMPLETED
        summary.finished_at = datetime.now(UTC)
        async with self.jobs.engine.begin() as conn:
            updated = await conn.scalar(
                text(
                    """UPDATE eval_jobs SET summary=CAST(:summary AS jsonb), status=:status,
                    updated_at=now(), lease_owner=NULL, lease_until=NULL
                    WHERE run_id=:id AND status='running' AND lease_owner=:owner
                    AND lease_until > clock_timestamp() RETURNING run_id"""
                ),
                {
                    "summary": summary.model_dump_json(),
                    "status": summary.status,
                    "id": summary.run_id,
                    "owner": self.owner,
                },
            )
            if updated is None:
                raise LeaseLostError("Evaluation lease expired before completion.")
            await conn.execute(
                text(
                    """INSERT INTO eval_runs
                    (run_id, tenant_id, comparison_key, finished_at, result)
                    VALUES (:id, :tenant, :key, :finished, CAST(:result AS jsonb))"""
                ),
                {
                    "id": summary.run_id,
                    "tenant": tenant,
                    "key": key,
                    "finished": summary.finished_at,
                    "result": summary.model_dump_json(),
                },
            )

    async def _save_progress(self, summary: EvalRunSummary) -> None:
        async with self.jobs.engine.begin() as conn:
            updated = await conn.scalar(
                text(
                    """UPDATE eval_jobs SET summary=CAST(:summary AS jsonb), updated_at=now()
                    WHERE run_id=:id AND status='running' AND lease_owner=:owner
                    AND lease_until > clock_timestamp() RETURNING run_id"""
                ),
                {"summary": summary.model_dump_json(), "id": summary.run_id, "owner": self.owner},
            )
            if updated is None:
                raise LeaseLostError("Evaluation lease expired.")
