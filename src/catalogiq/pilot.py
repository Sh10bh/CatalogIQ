"""Reproduce the locked, offline pilot and generate a blinded review pool."""
import argparse
from collections import Counter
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

from .frozen import fingerprint, verify

METHODS = ("bm25", "faiss", "hybrid")
REPEATS = 10


def validate_queries(rows, manifest, names):
    seen = set()
    groups = ("exact", "typo", "attribute", "paraphrase", "hinglish")
    if Counter(r["category"] for r in rows) != Counter({k: 4 for k in groups}):
        raise ValueError("Expected four held-out queries per group")
    for row in rows:
        if (row["split"] != "heldout" or row["catalog_id"] != manifest.catalog_id
                or not row["query"].strip() or not row["query_id"] or row["query_id"] in seen):
            raise ValueError("Invalid held-out split, ID or catalogue")
        seen.add(row["query_id"])
        for key in ("candidate_ids", "additional_ids"):
            if not isinstance(row[key], list) or not set(row[key]) <= names.keys():
                raise ValueError("Invalid review candidates")


def build(method, root, models):
    from .retrieval.bm25 import KeywordIndex
    if method == "bm25":
        return KeywordIndex(root / "index")
    from .retrieval.persisted import FaissIndex
    from .retrieval.semantic import MiniLM
    dense = FaissIndex(root / "index", MiniLM(models, "english"), root / "faiss")
    if method == "faiss":
        return dense
    from .retrieval.hybrid import HybridIndex
    return HybridIndex(KeywordIndex(root / "index"), dense)


def worker(method, root, models):
    import psutil
    rows = [json.loads(r) for r in (root / "test.jsonl").read_bytes().splitlines()]
    start = perf_counter()
    engine = build(method, root, models)
    init = perf_counter() - start
    output = {}
    timings = []

    def run(row):
        hits = engine.search(row["catalog_id"], row["query"], 10)
        return [h.product_id for h in hits]

    for row in rows:
        ids = run(row)
        if len(set(ids)) != len(ids) or len(ids) > 10 or not set(ids) <= engine.product_ids:
            raise ValueError("Invalid method output")
        output[row["query_id"]] = ids
    rng = random.Random(41)
    for _ in range(REPEATS):
        rng.shuffle(rows)
        for row in rows:
            start = perf_counter()
            ids = run(row)
            timings.append((perf_counter() - start) * 1000)
            if ids != output[row["query_id"]]:
                raise ValueError("Nondeterministic ranking")
    return {"ids": output, "timings_ms": timings, "init_s": round(init, 4),
            "warm_rss_mib": round(psutil.Process().memory_info().rss / 2**20, 2),
            "p50_ms": round(median(timings), 3),
            "p95_ms": round(sorted(timings)[math.ceil(.95 * len(timings)) - 1], 3)}


def make_pool(rows, runs, names):
    # Seeded shuffle on sorted IDs removes method insertion order.
    rng = random.Random(12017)
    pool = []
    for row in rows:
        qid = row["query_id"]
        ids = set(row["candidate_ids"]) | set(row["additional_ids"])
        for method in METHODS:
            ids.update(runs[method]["ids"][qid])
        choices = sorted(ids)
        rng.shuffle(choices)
        for pid in choices:
            pool.append({"query_id": qid, "query": row["query"], "product_id": pid,
                         "name": names[pid], "grade": "", "reason": ""})
    return pool


def run_study(root, models, out, lock):
    import psutil
    from .retrieval.corpus import read_corpus
    if out.exists():
        raise ValueError("Choose a new output folder")
    verify(lock, root, models)
    manifest, docs = read_corpus(root / "index")
    names = {d.product_id: d.display_name for d in docs}
    source = root / "test.jsonl"
    q_hash = fingerprint(source)
    rows = [json.loads(r) for r in source.read_bytes().splitlines()]
    validate_queries(rows, manifest, names)
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", OMP_NUM_THREADS="1",
               TOKENIZERS_PARALLELISM="false", PYTHONUTF8="1")
    runs = {}
    for method in METHODS:
        cmd = [sys.executable, "-m", "catalogiq.pilot", "--private", str(root),
               "--models", str(models), "--lock", str(lock), "--worker", method]
        proc = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, check=True)
        runs[method] = json.loads(proc.stdout)
        if fingerprint(source) != q_hash:
            raise ValueError("Queries changed during the run")
    verify(lock, root, models)
    pool = make_pool(rows, runs, names)
    cpu = platform.processor() or platform.machine()
    if Path("/proc/cpuinfo").is_file():
        cpu = next((s.split(":", 1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                    if s.startswith("model name")), cpu)
    report = {"runs": runs, "queries_sha256": q_hash, "documents": len(docs),
              "documents_sha256": manifest.documents_sha256, "lock_sha256": fingerprint(lock),
              "index_bytes": (root / "faiss/vectors.faiss").stat().st_size,
              "cpu": cpu, "logical_cpus": os.cpu_count(), "memory_bytes": psutil.virtual_memory().total,
              "platform": platform.platform(), "python": platform.python_version(), "concurrency": 1,
              "warm_repeats": REPEATS, "seed": 41, "queries": len(rows)}
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "study"
        stage.mkdir()
        (stage / "blind.json").write_text(json.dumps(pool, indent=2), encoding="utf-8")
        report["pool_sha256"] = fingerprint(stage / "blind.json")
        (stage / "run.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        stage.rename(out)
    print(f"Created {len(pool)} blind review pairs covering {len(rows)} queries")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--private", type=Path, required=True)
    cli.add_argument("--out", type=Path)
    cli.add_argument("--models", type=Path, default=Path("models"))
    cli.add_argument("--lock", type=Path, default=Path("evaluation.lock"))
    cli.add_argument("--worker", choices=METHODS, help=argparse.SUPPRESS)
    args = cli.parse_args()
    if not args.worker and not args.out:
        cli.error("Choose a new --out folder")
    try:
        if args.worker:
            verify(args.lock, args.private, args.models)
            print(json.dumps(worker(args.worker, args.private, args.models)))
        else:
            run_study(args.private, args.models, args.out, args.lock)
    except (ValueError, KeyError, OSError, ImportError, RuntimeError, subprocess.CalledProcessError) as exc:
        cli.exit(1, f"Study failed: {exc}\n")


if __name__ == "__main__":
    main()
