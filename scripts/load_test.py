"""
Controlled Non-Production Load & Concurrency Benchmark for Parallax API.

Simulates 10, 50, and 100 concurrent users executing realistic read workloads
against a local/staging FastAPI server without mutating database records.

Usage:
    PYTHONPATH=. .venv/bin/python scripts/load_test.py --base-url http://127.0.0.1:8011
"""

import argparse
import asyncio
import statistics
import time
from typing import Dict, List, Tuple

import httpx

WORKLOAD_PATHS: List[Tuple[str, str]] = [
    ("health_live", "/health/live"),
    ("health_ready", "/health/ready"),
    ("dashboard", "/api/v1/dashboard/summary"),
    ("articles", "/api/v1/articles?limit=20"),
    ("stories", "/api/v1/stories?limit=20"),
    ("sources", "/api/v1/sources"),
    ("comparisons", "/api/v1/comparisons"),
    ("reports", "/api/v1/reports"),
]


def _percentile(sorted_values: List[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    idx = min(len(sorted_values) - 1, max(0, int(len(sorted_values) * pct)))
    return sorted_values[idx]


async def _run_stage(base_url: str, concurrency: int, requests_per_user: int) -> Dict:
    latencies_ms: List[float] = []
    by_endpoint: Dict[str, List[float]] = {name: [] for name, _ in WORKLOAD_PATHS}
    status_counts: Dict[int, int] = {}
    errors: int = 0

    limits = httpx.Limits(max_connections=concurrency + 20, max_keepalive_connections=concurrency)
    async with httpx.AsyncClient(base_url=base_url, timeout=15.0, limits=limits, trust_env=False) as client:
        async def worker(worker_id: int):
            nonlocal errors
            for i in range(requests_per_user):
                ep_name, path = WORKLOAD_PATHS[(worker_id + i) % len(WORKLOAD_PATHS)]
                t0 = time.perf_counter()
                try:
                    resp = await client.get(path)
                    dt_ms = (time.perf_counter() - t0) * 1000.0
                    latencies_ms.append(dt_ms)
                    by_endpoint[ep_name].append(dt_ms)
                    status_counts[resp.status_code] = status_counts.get(resp.status_code, 0) + 1
                    if resp.status_code != 200:
                        errors += 1
                except Exception:
                    errors += 1

        t_start = time.perf_counter()
        await asyncio.gather(*(worker(w) for w in range(concurrency)))
        total_elapsed = time.perf_counter() - t_start

    total_reqs = concurrency * requests_per_user
    latencies_ms.sort()
    rps = total_reqs / total_elapsed if total_elapsed > 0 else 0.0
    error_rate = (errors / total_reqs) * 100.0 if total_reqs else 0.0

    ep_p95 = {}
    for ep_name, vals in by_endpoint.items():
        if vals:
            vals.sort()
            ep_p95[ep_name] = round(_percentile(vals, 0.95), 2)

    return {
        "concurrency": concurrency,
        "total_requests": total_reqs,
        "elapsed_s": round(total_elapsed, 3),
        "rps": round(rps, 2),
        "p50_ms": round(_percentile(latencies_ms, 0.50), 2),
        "p95_ms": round(_percentile(latencies_ms, 0.95), 2),
        "p99_ms": round(_percentile(latencies_ms, 0.99), 2),
        "mean_ms": round(statistics.mean(latencies_ms), 2) if latencies_ms else 0.0,
        "errors": errors,
        "error_rate_pct": round(error_rate, 3),
        "status_counts": status_counts,
        "endpoint_p95_ms": ep_p95,
    }


async def main():
    parser = argparse.ArgumentParser(description="Parallax Controlled Load Test")
    parser.add_argument("--base-url", default="http://127.0.0.1:8011")
    args = parser.parse_args()

    stages = [(10, 5), (50, 4), (100, 3)]
    for conc, rpu in stages:
        res = await _run_stage(args.base_url, conc, rpu)
        print(
            f"STAGE concurrency={res['concurrency']:3d} reqs={res['total_requests']:3d} "
            f"elapsed={res['elapsed_s']:.3f}s rps={res['rps']:.1f} "
            f"p50={res['p50_ms']:.1f}ms p95={res['p95_ms']:.1f}ms p99={res['p99_ms']:.1f}ms "
            f"err={res['errors']} ({res['error_rate_pct']:.2f}%) statuses={res['status_counts']}"
        )
        print(f"  endpoint_p95_ms={res['endpoint_p95_ms']}")


if __name__ == "__main__":
    asyncio.run(main())
