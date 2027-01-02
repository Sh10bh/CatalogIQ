"""Verify the local evaluation lock without opening any evaluation queries."""
import argparse
from dataclasses import asdict
from hashlib import sha256
from importlib.metadata import version, PackageNotFoundError
import json
from pathlib import Path

from .retrieval import hybrid
from .retrieval.semantic import MODELS, model_files

SOURCES = ("text.py", "product.py", "engine.py", "filters.py", "retrieval/corpus.py",
           "retrieval/bm25.py", "retrieval/semantic.py", "retrieval/persisted.py",
           "retrieval/hybrid.py")
INPUTS = ("index/documents.jsonl", "index/manifest.json", "faiss/vectors.faiss",
          "faiss/manifest.json", "faiss/rows.jsonl")
PACKAGES = ("numpy", "pydantic", "rank-bm25", "faiss-cpu", "onnxruntime", "tokenizers")


def fingerprint(path):
    return sha256(path.read_bytes()).hexdigest()


def settings():
    # Hash LF-normalized source so Windows checkouts match the tested release.
    sources = {name: sha256((Path(__file__).parent / name).read_text(
        encoding="utf-8").encode()).hexdigest() for name in SOURCES}
    return {
        "version": 1, "evaluation": "offline raw query retrieval", "top_k": 10,
        "methods": ["bm25", "faiss", "hybrid"], "bm25_fields": "name",
        "encoder": asdict(MODELS["english"]), "distance": "unit vectors, inner product",
        "hybrid": {"rrf_k": hybrid.RRF_K, "source_depth": hybrid.DEPTH,
                   "min_cosine": hybrid.MIN_COSINE, "compact_hinglish": hybrid.COMPACT_HINGLISH},
        "source_sha256": sources,
    }


def dependencies():
    return {package: version(package) for package in PACKAGES}


def private_inputs(folder):
    return {name: fingerprint(folder / name) for name in INPUTS}


def verify(lock_path, folder=None, models=Path("models")):
    lock = json.loads(lock_path.read_bytes())
    if lock.get("settings") != settings():
        raise ValueError("Ranking settings or implementation differ from the evaluation lock")
    if folder is not None:
        if dependencies() != lock.get("packages"):
            raise ValueError("Package versions differ from the evaluation lock")
        receipt = json.loads((folder / "inputs.lock").read_bytes())
        if receipt.get("settings") != lock or receipt.get("input_sha256") != private_inputs(folder):
            raise ValueError("Evaluation inputs or lock differ from the saved study")
        model_files(models, MODELS["english"])
    return lock


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--lock", type=Path, default=Path("evaluation.lock"))
    cli.add_argument("--private", type=Path, help="Verify the saved study and installed dependencies")
    cli.add_argument("--models", type=Path, default=Path("models"))
    args = cli.parse_args()
    try:
        verify(args.lock, args.private, args.models)
    except (OSError, ValueError, PackageNotFoundError) as exc:
        cli.exit(1, f"Evaluation check failed: {exc}\n")
    print("Verified ranking configuration and source files.")
    if args.private:
        print("Verified package versions, model files, prepared corpus and FAISS artifacts.")


if __name__ == "__main__":
    main()
