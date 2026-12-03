"""Durable evaluation submissions and tenant-scoped polling."""

from __future__ import annotations

import asyncio

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.errors import AllProvidersUnavailableError
from app.schemas.evals import EvalRunRequest, EvalRunSummary


class EvalJobs:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine
        self._initialized = False
        self._lock = asyncio.Lock()

    async def ensure_schema(self) -> None:
        if self._initialized:
            return
        async with self._lock:
            if self._initialized:
                return
            async with self.engine.begin() as conn:
                await conn.execute(
                    text(
                        """CREATE TABLE IF NOT EXISTS eval_jobs (
                        run_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL,
                        comparison_key TEXT NOT NULL, payload JSONB NOT NULL,
                        summary JSONB NOT NULL, status TEXT NOT NULL,
                        created_at TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL,
                        lease_owner TEXT, lease_until TIMESTAMPTZ)"""
                    )
                )
                await conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS eval_jobs_status_time_idx "
                        "ON eval_jobs (status, created_at)"
                    )
                )
                await conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS eval_jobs_retention_idx "
                        "ON eval_jobs (updated_at, run_id) "
                        "WHERE status IN ('completed', 'failed')"
                    )
                )
            self._initialized = True

    async def enqueue(
        self, tenant: str, key: str, payload: EvalRunRequest, summary: EvalRunSummary
    ) -> None:
        try:
            await self.ensure_schema()
            async with self.engine.begin() as conn:
                await conn.execute(
                    text(
                        """INSERT INTO eval_jobs
                        (run_id, tenant_id, comparison_key, payload, summary, status,
                         created_at, updated_at)
                        VALUES (:id, :tenant, :key, CAST(:payload AS jsonb),
                                CAST(:summary AS jsonb), 'queued', :created, :created)"""
                    ),
                    {
                        "id": summary.run_id,
                        "tenant": tenant,
                        "key": key,
                        "payload": payload.model_dump_json(),
                        "summary": summary.model_dump_json(),
                        "created": summary.started_at,
                    },
                )
        except (SQLAlchemyError, OSError):
            raise AllProvidersUnavailableError("Evaluation database is unavailable.") from None

    async def get(self, tenant: str, run_id: str) -> EvalRunSummary | None:
        try:
            await self.ensure_schema()
            async with self.engine.connect() as conn:
                result = await conn.scalar(
                    text(
                        "SELECT summary::text FROM eval_jobs WHERE tenant_id=:tenant AND run_id=:id"
                    ),
                    {"tenant": tenant, "id": run_id},
                )
            return EvalRunSummary.model_validate_json(result) if result is not None else None
        except (SQLAlchemyError, OSError, ValueError):
            raise AllProvidersUnavailableError("Evaluation database is unavailable.") from None
