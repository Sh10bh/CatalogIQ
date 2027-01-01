"""A small development-only comparison. No relevance grades are assumed."""
import argparse
from dataclasses import asdict
from importlib.metadata import version
import json
import math
from pathlib import Path
import platform
import random
from statistics import median
from time import perf_counter_ns

from .retrieval.bm25 import KeywordIndex


def compare(folder: Path, queries: Path, passes: int = 10):
    if passes < 1:
        raise ValueError("At least one timing pass is required")
    rows = [json.loads(line) for line in queries.read_text(encoding="utf-8").splitlines()]
    if not rows or any(row["split"] != "dev" for row in rows):
        raise ValueError("Expected only development queries")
    if len({row["query_id"] for row in rows}) != len(rows):
        raise ValueError("Duplicate query IDs")

    report = {
        "python": platform.python_version(),
        "platform": platform.system() + " " + platform.machine(),
        "rank_bm25": version("rank-bm25"), "numpy": version("numpy"),
        "queries": len(rows), "passes": passes, "top_k": 10,
        "scoring": "BM25 positive IDF, k1=1.5, b=0.75",
        "timing": "Single-process sequential warm searches, including tokenization and top-k",
        "runs": {},
    }
    indexes = {}
    samples = {}
    for mode in ("name", "enriched"):
        start = perf_counter_ns()
        index = KeywordIndex(folder, fields=mode)
        build_ms = (perf_counter_ns() - start) / 1e6
        if mode == "name":
            report.update(catalog_id=index.catalog_id, documents=len(index),
                          documents_sha256=index.document_hash)
        elif index.document_hash != report["documents_sha256"]:
            raise ValueError("Corpus changed during the comparison")
        results = {}
        for row in rows:
            hits = index.search(row["catalog_id"], row["query"], 10)
            results[row["query_id"]] = {
                "query": row["query"], "hits": [asdict(hit) for hit in hits],
            }
        report["runs"][mode] = {"load_build_ms": round(build_ms, 3), "results": results}
        indexes[mode] = index
        samples[mode] = []

    rng = random.Random(41)
    for _ in range(passes):
        tasks = [(mode, row) for mode in indexes for row in rows]
        rng.shuffle(tasks)
        for mode, row in tasks:
            start = perf_counter_ns()
            hits = indexes[mode].search(row["catalog_id"], row["query"], 10)
            samples[mode].append((perf_counter_ns() - start) / 1e6)
            previous = report["runs"][mode]["results"][row["query_id"]]["hits"]
            if [h.product_id for h in hits] != [h["product_id"] for h in previous]:
                raise ValueError("Inconsistent ranking across repeats")

    for mode, values in samples.items():
        report["runs"][mode].update(
            samples=len(values), p50_ms=round(median(values), 3),
            p95_ms=round(sorted(values)[math.ceil(.95 * len(values)) - 1], 3),
            timings_ms=[round(value, 5) for value in values],
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("queries", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = compare(args.folder, args.queries)
        with args.out.open("x", encoding="utf-8") as out:
            json.dump(report, out, indent=2)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        parser.exit(1, f"Cannot run comparison: {exc}\n")
    for name, result in report["runs"].items():
        print(name, "P50 (ms)", result["p50_ms"], "P95 (ms)", result["p95_ms"])


if __name__ == "__main__":
    main()
