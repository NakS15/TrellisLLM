"""Dependency readiness checks without exposing connection details."""

from __future__ import annotations

import asyncio
import logging

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)


async def redis_ready(redis: Redis) -> bool:
    try:
        async with asyncio.timeout(2):
            return bool(await redis.ping())
    except (RedisError, OSError, TimeoutError):
        logger.warning("readiness_redis_unavailable")
        return False


async def postgres_ready(engine: AsyncEngine) -> bool:
    try:
        async with asyncio.timeout(2), engine.connect() as conn:
            installed = await conn.scalar(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
            )
            return bool(installed)
    except (SQLAlchemyError, OSError, TimeoutError):
        logger.warning("readiness_postgres_unavailable")
        return False


async def trace_write_permissions_ready(engine: AsyncEngine) -> bool:
    try:
        async with asyncio.timeout(2), engine.connect() as conn:
            allowed = await conn.scalar(
                text(
                    """SELECT has_table_privilege('gateway_traces', 'INSERT')
                    AND (has_sequence_privilege(
                        pg_get_serial_sequence('gateway_traces', 'id'), 'USAGE')
                    OR has_sequence_privilege(
                        pg_get_serial_sequence('gateway_traces', 'id'), 'UPDATE'))"""
                )
            )
            return bool(allowed)
    except (SQLAlchemyError, OSError, TimeoutError):
        logger.warning("readiness_telemetry_permissions_unavailable")
        return False
