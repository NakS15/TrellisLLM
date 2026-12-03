"""Persistence for completed evaluation runs."""

from __future__ import annotations

import asyncio

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.errors import AllProvidersUnavailableError
from app.schemas.evals import EvalRunSummary


class EvalStore:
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
                        """CREATE TABLE IF NOT EXISTS eval_runs (
                        run_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL,
                        comparison_key TEXT NOT NULL,
                        finished_at TIMESTAMPTZ NOT NULL, result JSONB NOT NULL)"""
                    )
                )
                await conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS eval_runs_tenant_key_idx "
                        "ON eval_runs (tenant_id, comparison_key, finished_at DESC)"
                    )
                )
                await conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS eval_runs_retention_idx "
                        "ON eval_runs (finished_at, run_id)"
                    )
                )
            self._initialized = True

    async def latest(self, tenant: str, comparison_key: str) -> EvalRunSummary | None:
        try:
            await self.ensure_schema()
            async with self.engine.connect() as conn:
                data = await conn.scalar(
                    text(
                        """SELECT result::text FROM eval_runs
                        WHERE tenant_id=:tenant AND comparison_key=:key
                        AND result->>'status' = 'completed'
                        ORDER BY finished_at DESC LIMIT 1"""
                    ),
                    {"tenant": tenant, "key": comparison_key},
                )
        except SQLAlchemyError:
            raise AllProvidersUnavailableError("Evaluation database is unavailable.") from None
        if data is None:
            return None
        try:
            return EvalRunSummary.model_validate_json(data)
        except ValueError:
            raise AllProvidersUnavailableError("Stored evaluation is invalid.") from None

    async def snapshot(self, tenant: str) -> tuple[EvalRunSummary | None, EvalRunSummary | None]:
        try:
            await self.ensure_schema()
            async with self.engine.connect() as conn:
                row = (
                    (
                        await conn.execute(
                            text(
                                """SELECT current.result::text AS current,
                            previous.result::text AS previous FROM
                            (SELECT result FROM eval_runs WHERE tenant_id=:tenant
                             ORDER BY finished_at DESC LIMIT 1) current
                            LEFT JOIN eval_runs previous ON previous.tenant_id=:tenant
                            AND previous.run_id=current.result->>'baseline_run_id'"""
                            ),
                            {"tenant": tenant},
                        )
                    )
                    .mappings()
                    .one_or_none()
                )
        except SQLAlchemyError:
            raise AllProvidersUnavailableError("Evaluation database is unavailable.") from None
        if row is None:
            return None, None
        try:
            current = EvalRunSummary.model_validate_json(row["current"])
            previous = (
                EvalRunSummary.model_validate_json(row["previous"]) if row["previous"] else None
            )
            return current, previous
        except ValueError:
            raise AllProvidersUnavailableError("Stored evaluation is invalid.") from None

    async def save(self, tenant: str, comparison_key: str, summary: EvalRunSummary) -> None:
        try:
            await self.ensure_schema()
            async with self.engine.begin() as conn:
                await conn.execute(
                    text(
                        """INSERT INTO eval_runs
                        (run_id, tenant_id, comparison_key, finished_at, result)
                        VALUES (:id, :tenant, :key, :finished, CAST(:result AS jsonb))"""
                    ),
                    {
                        "id": summary.run_id,
                        "tenant": tenant,
                        "key": comparison_key,
                        "finished": summary.finished_at,
                        "result": summary.model_dump_json(),
                    },
                )
        except SQLAlchemyError:
            raise AllProvidersUnavailableError("Evaluation database is unavailable.") from None
