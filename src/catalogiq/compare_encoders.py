"""Compare a BM25 baseline with two optional CPU sentence encoders, offline."""
import argparse
from dataclasses import asdict
import hashlib
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import platform
import random
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter

from .retrieval.bm25 import KeywordIndex
from .retrieval.corpus import read_corpus
from .retrieval.semantic import MiniLM, MODELS, SemanticIndex, WEIGHTS, model_files


def dev_rows(directory, queries):
    manifest, docs = read_corpus(directory)
    ids = {d.product_id for d in docs}
    rows = [json.loads(line) for line in queries.read_text(encoding="utf-8").splitlines()]
    if not rows or any(not isinstance(row, dict) or row.get("split") != "dev" for row in rows):
        raise ValueError("Only development queries are accepted")
    seen = set()
    for row in rows:
        if row.get("catalog_id") != manifest.catalog_id:
            raise ValueError("Wrong catalogue")
        if not all(isinstance(row.get(k), str) and row[k].strip()
                   for k in ("query_id", "query", "category")) or row["query_id"] in seen:
            raise ValueError("Invalid or duplicate development query")
        seen.add(row["query_id"])
        candidates = row.get("candidate_ids", [])
        if not isinstance(candidates, list) or any(
                not isinstance(pid, str) or pid not in ids for pid in candidates):
            raise ValueError("Unknown suggested product")
    return manifest, rows


def memory():
    import psutil
    return round(psutil.Process().memory_info().rss / 2**20, 2)


def measure(directory, queries, models, method, repeats):
    manifest, rows = dev_rows(directory, queries)
    before = memory()
    start = perf_counter()
    details = {}
    if method == "bm25":
        index = KeywordIndex(directory, fields="name")
    else:
        encoder = MiniLM(models, method)
        loaded = perf_counter()
        index = SemanticIndex(directory, encoder)
        folder = models / encoder.spec.name
        details = dict(model=asdict(encoder.spec), dimensions=index.vectors.shape[1],
                       vector_bytes=index.vectors.nbytes, batch_size=32,
                       files_bytes=sum((folder / f).stat().st_size for f in (WEIGHTS, "tokenizer.json")),
                       model_load_seconds=round(loaded - start, 3))
    built = perf_counter()
    if index.document_hash != manifest.documents_sha256:
        raise ValueError("Corpus changed during the comparison")
    after = memory()
    results = {}
    for row in rows:
        hits = index.search(row["catalog_id"], row["query"], 10)
        suggested = row.get("candidate_ids", [])
        results[row["query_id"]] = {
            **row, "hits": [asdict(h) for h in hits],
            "first_suggested_rank": next((h.rank for h in hits if h.product_id in suggested), None),
        }
    rng = random.Random(41)
    timings = []
    for _ in range(repeats):
        rng.shuffle(rows)
        for row in rows:
            start_query = perf_counter()
            hits = index.search(row["catalog_id"], row["query"], 10)
            elapsed = 1000 * (perf_counter() - start_query)
            if [h.product_id for h in hits] != [h["product_id"] for h in results[row["query_id"]]["hits"]]:
                raise ValueError("Inconsistent search order")
            timings.append(round(elapsed, 5))
    suggested_rows = [x for x in results.values() if x.get("candidate_ids")]
    covered = {str(k): sum((r["first_suggested_rank"] or 11) <= k for r in suggested_rows)
               for k in (1, 5, 10)}
    return dict(catalog_id=manifest.catalog_id, documents=len(index),
                documents_sha256=index.document_hash, init_seconds=round(built - start, 3),
                before_mib=before, loaded_mib=after, warm_mib=memory(),
                p50_ms=round(median(timings), 3),
                p95_ms=round(sorted(timings)[math.ceil(.95 * len(timings)) - 1], 3),
                timings_ms=timings, queries_with_suggestions=len(suggested_rows),
                suggested_match_at=covered, results=results, **details)


def compare(directory, queries, models, *, download=False, repeats=10):
    if repeats < 1:
        raise ValueError("Choose at least one repeat")
    manifest, rows = dev_rows(directory, queries)
    q_hash = hashlib.sha256(queries.read_bytes()).hexdigest()
    for model in MODELS.values():
        model_files(models, model, download)
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1",
               MKL_NUM_THREADS="1", TOKENIZERS_PARALLELISM="false", PYTHONUTF8="1")
    report = {"platform": platform.system() + " " + platform.machine(),
              "python": platform.python_version(), "queries_sha256": q_hash, "queries": len(rows),
              "packages": {n: version(n) for n in ("onnxruntime", "tokenizers", "rank-bm25", "numpy", "psutil")},
              "repeats": repeats, "top_k": 10, "threads_onnx": 2,
              "warning": "Candidate matches are diagnostic only. No relevance grades.",
              "runs": {}}
    for method in ("bm25", *MODELS):
        print("Measuring", method, flush=True)
        cmd = [sys.executable, "-m", "catalogiq.compare_encoders", "--worker", method,
               "--index", str(directory), "--queries", str(queries), "--models", str(models),
               "--repeats", str(repeats)]
        proc = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, check=True)
        run = json.loads(proc.stdout)
        if (manifest.documents_sha256 != run["documents_sha256"] or
                hashlib.sha256(queries.read_bytes()).hexdigest() != q_hash):
            raise ValueError("Inputs changed across workers")
        report["runs"][method] = run
        print("P50 / P95 (ms)", run["p50_ms"], run["p95_ms"], "Warm RSS (MiB)", run["warm_mib"],
              "Suggested matches", run["suggested_match_at"], flush=True)
    return report


def demo(root):
    from .ingest import ingest
    from .prepare import prepare
    ingest(Path("examples/stationery.json"), root / "input", "demo_stationery", "storefront")
    prepare(root / "input", root / "index")
    queries = root / "demo.jsonl"
    with queries.open("w", encoding="utf-8") as out:
        for i, (category, text, ids) in enumerate([
            ("exact", "spiral notebook", ["002"]),
            ("paraphrase", "pencils for sketching", ["005"]),
            ("hinglish", "drawing ke liye pencil chahiye", ["005"]),
            ("attribute", "blue A4 notebook", ["001", "004"]),
            ("typo", "pockt notebok", ["003"]),
        ]):
            print(json.dumps(dict(split="dev", catalog_id="demo_stationery", query_id=str(i),
                                  category=category, query=text, candidate_ids=ids)), file=out)
    return root / "index", queries


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--demo", action="store_true")
    cli.add_argument("--index", type=Path)
    cli.add_argument("--queries", type=Path)
    cli.add_argument("--out", type=Path)
    cli.add_argument("--download", action="store_true")
    cli.add_argument("--models", type=Path, default=Path("models"))
    cli.add_argument("--repeats", type=int, default=10)
    cli.add_argument("--worker", choices=("bm25", *MODELS), help=argparse.SUPPRESS)
    args = cli.parse_args()
    if args.repeats < 1:
        cli.error("Choose at least one repeat")
    if args.demo and (args.index or args.queries):
        cli.error("Choose the demo or a prepared index and queries")
    if not args.demo and not (args.index and args.queries):
        cli.error("Use --demo or supply both --index and --queries")
    if not args.worker and (not args.out or args.out.exists()):
        cli.error("Provide a new output path with --out")
    try:
        with tempfile.TemporaryDirectory() as temp:
            if args.demo:
                args.index, args.queries = demo(Path(temp))
            if args.worker:
                print(json.dumps(measure(args.index, args.queries, args.models, args.worker, args.repeats)))
                return
            report = compare(args.index, args.queries, args.models,
                             download=args.download, repeats=args.repeats)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8") as out:
                json.dump(report, out, indent=2)
            print("Saved comparison to", args.out)
            print(report["warning"])
    except (ValueError, OSError, KeyError, ImportError, subprocess.CalledProcessError) as exc:
        cli.exit(1, f"Encoder comparison failed: {exc}\n")


if __name__ == "__main__":
    main()
