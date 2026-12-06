"""Measure retrieval relevance and warm API latency on five CodeAtlas queries."""

import argparse
import math
import statistics
from time import perf_counter

import httpx


CASES = [
    ("scan_repository", "backend/app/services/repository_scanner.py"),
    ("How is a public repository downloaded from GitHub?", "backend/app/services/github_repository.py"),
    ("How are repository snapshots written atomically?", "backend/app/services/repository_store.py"),
    ("How are code excerpts divided into overlapping lines?", "backend/app/services/code_index.py"),
    ("Where are Gemini citation IDs validated?", "backend/app/services/explanations.py"),
]
MODES = ("keyword", "semantic", "hybrid")


def search(client, mode, query):
    response = client.post("/api/search", json={
        "repository": "soul999cpu/codeatlas", "mode": mode, "query": query, "limit": 5,
    })
    response.raise_for_status()
    return response.json()


def benchmark(client, repeats):
    print(f"{len(CASES)} labeled queries × {repeats} timed runs per mode")
    print("mode      MRR@5  Recall@5  p50 ms  p95 ms")
    for mode in MODES:
        search(client, mode, CASES[0][0])  # Warm model and database connection path.
        elapsed = []
        reciprocal_ranks = []
        for query, expected in CASES:
            for run in range(repeats):
                start = perf_counter()
                result = search(client, mode, query)
                elapsed.append((perf_counter() - start) * 1000)
                if run == 0:
                    rank = next((rank for rank, hit in enumerate(result["results"], 1) if hit["path"] == expected), 0)
                    reciprocal_ranks.append(1 / rank if rank else 0)

        p95 = sorted(elapsed)[math.ceil(len(elapsed) * .95) - 1]
        recall = sum(rank > 0 for rank in reciprocal_ranks) / len(CASES)
        print(f"{mode:8} {statistics.mean(reciprocal_ranks):6.3f} {recall:9.1%} "
              f"{statistics.median(elapsed):7.1f} {p95:7.1f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")
    with httpx.Client(base_url=args.url, timeout=30) as client:
        benchmark(client, args.repeats)
