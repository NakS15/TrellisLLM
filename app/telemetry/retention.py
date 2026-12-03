"""Scheduled, bounded retention cleanup for telemetry and evaluation records."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.evals.jobs import EvalJobs
from app.evals.store import EvalStore
from app.telemetry.writer import TraceWriter

logger = logging.getLogger(__name__)
_BATCH_SIZE = 500
_INTERVAL_SECONDS = 86_400


async def cleanup_batch(conn: AsyncConnection, cutoff: datetime) -> tuple[int, int, int]:
    traces = await conn.execute(
        text(
            """DELETE FROM gateway_traces WHERE id IN
            (SELECT id FROM gateway_traces WHERE created_at < :cutoff
             ORDER BY created_at LIMIT :batch_size) RETURNING id"""
        ),
        {"cutoff": cutoff, "batch_size": _BATCH_SIZE},
    )
    evals = await conn.execute(
        text(
            """DELETE FROM eval_runs WHERE run_id IN
            (SELECT run_id FROM eval_runs WHERE finished_at < :cutoff
             ORDER BY finished_at LIMIT :batch_size) RETURNING run_id"""
        ),
        {"cutoff": cutoff, "batch_size": _BATCH_SIZE},
    )
    jobs = await conn.execute(
        text(
            """DELETE FROM eval_jobs WHERE run_id IN
            (SELECT run_id FROM eval_jobs WHERE status IN ('completed', 'failed')
             AND updated_at < :cutoff ORDER BY updated_at LIMIT :batch_size) RETURNING run_id"""
        ),
        {"cutoff": cutoff, "batch_size": _BATCH_SIZE},
    )
    return len(traces.scalars().all()), len(evals.scalars().all()), len(jobs.scalars().all())


class RetentionCleaner:
    def __init__(
        self,
        engine: AsyncEngine,
        traces: TraceWriter,
        evals: EvalStore,
        jobs: EvalJobs,
        retention_days: int,
    ) -> None:
        self.engine = engine
        self.traces = traces
        self.evals = evals
        self.jobs = jobs
        self.retention_days = retention_days
        self.healthy = False
        self.task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self.task = asyncio.create_task(self._run())

    async def close(self) -> None:
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def cleanup(self) -> None:
        await self.traces.ensure_schema()
        await self.evals.ensure_schema()
        await self.jobs.ensure_schema()
        cutoff = datetime.now(UTC) - timedelta(days=self.retention_days)
        total_traces = 0
        total_evals = 0
        total_jobs = 0
        while True:
            async with self.engine.begin() as conn:
                traces, evals, jobs = await cleanup_batch(conn, cutoff)
            total_traces += traces
            total_evals += evals
            total_jobs += jobs
            if traces < _BATCH_SIZE and evals < _BATCH_SIZE and jobs < _BATCH_SIZE:
                break
            await asyncio.sleep(0)
        logger.info(
            "retention_cleanup_completed",
            extra={"trace_count": total_traces, "eval_count": total_evals, "job_count": total_jobs},
        )

    async def _run(self) -> None:
        failures = 0
        while True:
            try:
                await self.cleanup()
                self.healthy = True
                failures = 0
                await asyncio.sleep(_INTERVAL_SECONDS)
            except Exception:
                self.healthy = False
                failures += 1
                logger.exception("retention_cleanup_failed")
                await asyncio.sleep(min(2 ** min(failures - 1, 10), 3600))
