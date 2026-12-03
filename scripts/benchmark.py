"""Small gateway cache demonstration using non-sensitive prompts."""

from __future__ import annotations

import argparse
import asyncio
import os
import statistics
import time

import httpx


async def run(base_url: str, requests: int, cache_policy: str) -> None:
    headers = {"X-Cache-Policy": cache_policy}
    if tenant := os.environ.get("TRELLIS_TENANT_ID"):
        headers["X-Tenant-ID"] = tenant
    if key := os.environ.get("TRELLIS_API_KEY"):
        headers["Authorization"] = f"Bearer {key}"
    latencies = []
    saved = 0.0
    async with httpx.AsyncClient(base_url=base_url, timeout=120) as client:
        for index in range(requests):
            started = time.perf_counter()
            response = await client.post(
                "/v1/chat/completions",
                headers=headers,
                json={
                    "model": "auto",
                    "messages": [{"role": "user", "content": "What is the capital of France?"}],
                },
            )
            response.raise_for_status()
            elapsed = (time.perf_counter() - started) * 1000
            latencies.append(elapsed)
            saved += float(response.headers["X-Simulated-Cost-Saved"])
            print(
                f"{index + 1}: {response.headers['X-Cache-Status']} "
                f"{response.headers['X-Provider-Used']} {elapsed:.1f} ms"
            )
    print(f"Median: {statistics.median(latencies):.1f} ms; simulated saved: ${saved:.8f}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--requests", type=int, default=3)
    parser.add_argument("--cache", choices=["bypass", "exact", "semantic"], default="exact")
    args = parser.parse_args()
    if args.requests < 1:
        parser.error("--requests must be positive")
    asyncio.run(run(args.url, args.requests, args.cache))


if __name__ == "__main__":
    main()
