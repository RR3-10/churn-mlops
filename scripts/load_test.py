"""A small load test for the churn assistant (no k6 needed): N requests with C at a time, a mix of
prediction, policy, Arabic and blocked questions from the golden set.

    python scripts/load_test.py --url http://$(minikube ip):30081 --requests 40 --concurrency 4

Prints throughput, errors and latency, and feeds the Grafana dashboard while it runs."""

import argparse
import asyncio
import json
import statistics
import time
from pathlib import Path

import httpx

CASES = Path(__file__).resolve().parents[1] / "eval" / "golden_set.jsonl"


async def run(url: str, n: int, concurrency: int) -> None:
    questions = [json.loads(line)["question"] for line in CASES.read_text(encoding="utf-8").splitlines() if line]
    sem = asyncio.Semaphore(concurrency)
    results = []

    async with httpx.AsyncClient(timeout=300) as client:

        async def one(i: int):
            async with sem:
                start = time.perf_counter()
                try:
                    r = await client.post(f"{url.rstrip('/')}/chat", json={"message": questions[i % len(questions)]})
                    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
                    results.append(
                        (
                            r.status_code,
                            time.perf_counter() - start,
                            body.get("prompt_tokens", 0) + body.get("completion_tokens", 0),
                        )
                    )
                except httpx.HTTPError:
                    results.append((0, time.perf_counter() - start, 0))

        t0 = time.perf_counter()
        await asyncio.gather(*(one(i) for i in range(n)))
        wall = time.perf_counter() - t0

    lat = sorted(r[1] for r in results)
    errors = sum(1 for r in results if r[0] != 200)
    print(f"requests {n}, concurrency {concurrency}, wall time {wall:.1f}s, throughput {n / wall:.2f} req/s")
    print(
        f"errors {errors} ({errors / n:.0%}); latency p50 {statistics.median(lat):.1f}s, "
        f"p95 {lat[max(0, int(len(lat) * 0.95) - 1)]:.1f}s; tokens {sum(r[2] for r in results)}"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8001")
    ap.add_argument("--requests", type=int, default=40)
    ap.add_argument("--concurrency", type=int, default=4)
    a = ap.parse_args()
    asyncio.run(run(a.url, a.requests, a.concurrency))


if __name__ == "__main__":
    main()
