"""Durable PostgreSQL trace writer."""

from __future__ import annotations

import asyncio
import json
import logging

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.schemas.gateway import TraceRecord

logger = logging.getLogger(__name__)


class TraceWriter:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine
        self._initialized = False
        self._init_lock = asyncio.Lock()
        self.last_write_failed = False

    async def write_durable(self, record: TraceRecord) -> bool:
        try:
            async with asyncio.timeout(10):
                return await self._write([record])
        except TimeoutError:
            self.last_write_failed = True
            logger.error("telemetry_write_timeout", extra={"trace_id": record.trace_id})
            return False

    async def ensure_schema(self) -> None:
        if self._initialized:
            return
        async with self._init_lock:
            if self._initialized:
                return
            async with self.engine.begin() as conn:
                await conn.execute(
                    text(
                        """CREATE TABLE IF NOT EXISTS gateway_traces (
                        id BIGSERIAL PRIMARY KEY, trace_id TEXT NOT NULL, tenant_id TEXT NOT NULL,
                        created_at TIMESTAMPTZ NOT NULL, provider TEXT, model TEXT,
                        route_tier TEXT, cache_status TEXT NOT NULL, prompt_tokens INTEGER NOT NULL,
                        completion_tokens INTEGER NOT NULL, latency_ms DOUBLE PRECISION NOT NULL,
                        simulated_cost_usd DOUBLE PRECISION NOT NULL,
                        simulated_cost_saved_usd DOUBLE PRECISION NOT NULL,
                        failover_count INTEGER NOT NULL, status_code INTEGER NOT NULL,
                        guardrail_flags JSONB NOT NULL)"""
                    )
                )
                await conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS gateway_traces_tenant_time_idx "
                        "ON gateway_traces (tenant_id, created_at)"
                    )
                )
                await conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS gateway_traces_retention_idx "
                        "ON gateway_traces (created_at, id)"
                    )
                )
            self._initialized = True

    async def _write(self, batch: list[TraceRecord]) -> bool:
        try:
            await self.ensure_schema()
            async with self.engine.begin() as conn:
                await conn.execute(
                    text(
                        """INSERT INTO gateway_traces
                        (trace_id, tenant_id, created_at, provider, model, route_tier, cache_status,
                         prompt_tokens, completion_tokens, latency_ms, simulated_cost_usd,
                         simulated_cost_saved_usd, failover_count, status_code, guardrail_flags)
                        VALUES (:trace_id, :tenant_id, :created_at, :provider, :model, :route_tier,
                         :cache_status, :prompt_tokens, :completion_tokens, :latency_ms,
                         :simulated_cost_usd, :simulated_cost_saved_usd, :failover_count,
                         :status_code, CAST(:guardrail_flags AS jsonb))"""
                    ),
                    [
                        {
                            **record.model_dump(mode="json", exclude={"guardrail_flags"}),
                            "created_at": record.created_at,
                            "guardrail_flags": json.dumps(
                                [flag.model_dump(mode="json") for flag in record.guardrail_flags]
                            ),
                        }
                        for record in batch
                    ],
                )
            self.last_write_failed = False
            return True
        except (SQLAlchemyError, OSError):
            self.last_write_failed = True
            logger.exception("telemetry_write_failed", extra={"record_count": len(batch)})
            return False
