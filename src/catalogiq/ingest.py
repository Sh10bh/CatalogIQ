"""Create a new, read-only-input catalogue snapshot for offline experiments."""
import argparse
import csv
import hashlib
import json
import tempfile
from collections import Counter
from pathlib import Path

from pydantic import ValidationError

from .adapters import review_slugs, storefront_json, supabase_export
from .product import check_unique_keys


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ingest(source: Path, output: Path, catalog: str, kind: str, review: Path | None = None):
    if output.exists():
        raise ValueError("Output already exists. Choose a new folder.")
    source_hash = digest(source)
    review_hash = digest(review) if review is not None else None
    if kind == "supabase":
        holds = review_slugs(review) if review is not None else set()
        records = list(supabase_export(source, catalog, holds))
    elif kind == "storefront" and review is None:
        records = list(storefront_json(source, catalog))
    else:
        raise ValueError("Use supabase or storefront. Only supabase supports a review list.")
    if not records:
        raise ValueError("Empty catalogue")
    products = [product for product, audit in records]
    check_unique_keys(products)
    flags = Counter(flag for _, audit in records for flag in audit["flags"])
    summary = {
        "catalog_id": products[0].catalog_id,
        "adapter": kind, "scope": "offline",
        "source_sha256": source_hash, "review_sha256": review_hash,
        "total": len(records), "on_hold": flags["pending_review"],
        "candidates": len(records) - flags["pending_review"],
        "priced": sum(p.price is not None for p in products),
        "flags": dict(flags),
    }
    if source_hash != digest(source) or (review is not None and digest(review) != review_hash):
        raise ValueError("Input changed during validation. Retry with a stable file.")

    # Publish only after validation. Existing snapshots are never modified.
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "snapshot"
        stage.mkdir()
        for filename, held in [("products.jsonl", False), ("held.jsonl", True)]:
            with (stage / filename).open("w", encoding="utf-8", newline="\n") as file:
                for product, audit in records:
                    if ("pending_review" in audit["flags"]) == held:
                        file.write(product.model_dump_json(exclude_none=True) + "\n")
        with (stage / "audit.jsonl").open("w", encoding="utf-8", newline="\n") as file:
            for product, audit in records:
                file.write(json.dumps({"key": product.key, **audit}) + "\n")
        (stage / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        stage.rename(output)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=["supabase", "storefront"])
    parser.add_argument("source", type=Path)
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--review", type=Path, help="CSV of pending slugs for this snapshot")
    args = parser.parse_args()
    try:
        result = ingest(args.source, args.out, args.catalog, args.kind, args.review)
    except ValidationError as exc:
        parser.exit(1, f"Invalid product fields: {exc.errors(include_input=False, include_url=False)}\n")
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(1, f"Import failed: {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
