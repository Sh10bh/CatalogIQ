"""Compare three local retrieval methods on development queries only."""
import argparse
from dataclasses import asdict
from hashlib import sha256
import json
import math
from pathlib import Path
import random
from statistics import median
from time import perf_counter

from .compare_encoders import dev_rows
from .retrieval.bm25 import KeywordIndex
from .retrieval.hybrid import DEPTH, MIN_COSINE, RRF_K, HybridIndex
from .retrieval.semantic import MiniLM

TOP_K = 10


def compare(directory, folder, queries, encoder, repeats=10):
    from .retrieval.persisted import FaissIndex
    if type(repeats) is not int or repeats < 1:
        raise ValueError("Use a positive repeat count")
    query_hash = sha256(queries.read_bytes()).hexdigest()
    manifest, rows = dev_rows(directory, queries)
    keyword = KeywordIndex(directory)
    dense = FaissIndex(directory, encoder, folder)
    hybrid = HybridIndex(keyword, dense)
    if (manifest.documents_sha256 != hybrid.document_hash
            or query_hash != sha256(queries.read_bytes()).hexdigest()):
        raise ValueError("Inputs changed during loading")
    methods = {"bm25": keyword, "faiss": dense, "hybrid": hybrid}
    runs = {key: {"results": {}, "timings_ms": []} for key in methods}
    # Warm each method and record IDs before rotating the order of timed searches.
    for row in rows:
        for key, method in methods.items():
            hits = method.search(row["catalog_id"], row["query"], TOP_K)
            suggested = row.get("candidate_ids", [])
            runs[key]["results"][row["query_id"]] = {
                "first_suggested_rank": next((h.rank for h in hits if h.product_id in suggested), None),
                "hits": [asdict(h) for h in hits],
            }
    order = [(key, row) for key in methods for row in rows]
    rng = random.Random(41)
    for _ in range(repeats):
        rng.shuffle(order)
        for key, row in order:
            start = perf_counter()
            hits = methods[key].search(row["catalog_id"], row["query"], TOP_K)
            elapsed = 1000 * (perf_counter() - start)
            result = runs[key]["results"][row["query_id"]]
            if [h.product_id for h in hits] != [h["product_id"] for h in result["hits"]]:
                raise ValueError("Inconsistent search order")
            runs[key]["timings_ms"].append(round(elapsed, 5))
    labelled = [r["query_id"] for r in rows if r.get("candidate_ids")]
    for run in runs.values():
        times = run["timings_ms"]
        run["p50_ms"] = round(median(times), 3)
        run["p95_ms"] = round(sorted(times)[math.ceil(len(times) * .95) - 1], 3)
        ranks = [run["results"][qid]["first_suggested_rank"] for qid in labelled]
        run["suggested_match_at"] = {str(k): sum(r is not None and r <= k for r in ranks)
                                     for k in (1, 5, TOP_K)}
    return {"catalog_id": hybrid.catalog_id, "documents": len(hybrid),
            "documents_sha256": hybrid.document_hash, "queries_sha256": query_hash,
            "queries": rows, "queries_with_suggestions": len(labelled), "top_k": TOP_K,
            "settings": {"rrf_k": RRF_K, "source_depth": DEPTH, "min_cosine": MIN_COSINE,
                         "compact_hinglish": hybrid.compact_hinglish,
                         "model": asdict(encoder.spec), "repeats": repeats, "shuffle_seed": 41},
            "warning": "Suggested IDs are ungraded. Timings cover warm local retrieval only.",
            "runs": runs}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for flag in ("--index", "--faiss", "--queries", "--out"):
        cli.add_argument(flag, type=Path, required=True)
    cli.add_argument("--models", type=Path, default=Path("models"))
    cli.add_argument("--repeats", type=int, default=10)
    args = cli.parse_args()
    if args.out.exists():
        cli.error("Choose a new report path")
    try:
        from .retrieval.persisted import saved_encoder
        model = MiniLM(args.models, saved_encoder(args.faiss))
        report = compare(args.index, args.faiss, args.queries, model, args.repeats)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as out:
            json.dump(report, out, indent=2)
        print(report["warning"])
        print("Queries with suggested IDs", report["queries_with_suggestions"])
        for key, run in report["runs"].items():
            print(key, run["suggested_match_at"], "p50 / p95 ms", run["p50_ms"], run["p95_ms"])
    except (ImportError, ValueError, OSError, RuntimeError) as exc:
        cli.exit(1, f"Hybrid comparison failed: {exc}\n")


if __name__ == "__main__":
    main()
