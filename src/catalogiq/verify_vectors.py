"""Audit a trusted saved index against a fresh reference and development queries."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from .compare_encoders import dev_rows
from .retrieval.semantic import MiniLM, SemanticIndex


def verify(directory, folder, encoder, queries):
    from .retrieval.persisted import FaissIndex
    manifest, rows = dev_rows(directory, queries)
    start = perf_counter()
    loaded = FaissIndex(directory, encoder, folder)
    reloaded = perf_counter()
    reference = SemanticIndex(directory, encoder)
    rebuilt = perf_counter()
    if not (loaded.document_hash == reference.document_hash == manifest.documents_sha256):
        raise ValueError("Catalogue changed during verification")
    # The input texts are encoded again only during this explicit audit.
    vectors = loaded._flat.reconstruct_n(0, len(loaded))
    if not np.allclose(reference.vectors, vectors, rtol=1e-5, atol=1e-6):
        raise ValueError("Saved embeddings differ from fresh embeddings")
    results = {}
    checked = 0
    max_error = 0.0
    for row in rows:
        expected = reference.search(row["catalog_id"], row["query"], 10)
        hits = loaded.search(row["catalog_id"], row["query"], 10)
        for a, b in zip(hits, expected, strict=True):
            if (a.catalog_id, a.product_id, a.name, a.rank) != (b.catalog_id, b.product_id, b.name, b.rank):
                raise ValueError(f"Rank or product mismatch for {row['query_id']}")
            max_error = max(max_error, abs(a.score - b.score))
            checked += 1
        results[row["query_id"]] = [h.product_id for h in hits]
    if max_error > 1e-5:
        raise ValueError("Score drift exceeded tolerance")
    return {"catalog_id": loaded.catalog_id, "documents_sha256": loaded.document_hash,
            "dimensions": loaded.dimensions, "rows_verified": len(loaded),
            "identical_vector_bytes": vectors.tobytes() == reference.vectors.tobytes(),
            "queries_verified": len(rows), "hits_verified": checked,
            "max_score_error": max_error, "reload_seconds": round(reloaded - start, 4),
            "reference_build_seconds": round(rebuilt - reloaded, 4),
            "timing_note": "Single local run. Both timings exclude encoder initialization.",
            "top_ids": results}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for flag in ("--index", "--faiss", "--queries", "--out"):
        cli.add_argument(flag, required=True, type=Path)
    cli.add_argument("--models", type=Path, default=Path("models"))
    args = cli.parse_args()
    if args.out.exists():
        cli.error("Choose a new report path")
    try:
        from .retrieval.persisted import saved_encoder
        model = MiniLM(args.models, saved_encoder(args.faiss))
        report = verify(args.index, args.faiss, model, args.queries)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
        print(f"Verified {report['rows_verified']} vectors and {report['hits_verified']} ranked hits")
    except (ImportError, ValueError, RuntimeError, OSError) as exc:
        cli.exit(1, f"Verification failed: {exc}\n")


if __name__ == "__main__":
    main()
