"""Prepare keyword and semantic inputs from an offline catalogue snapshot."""
import argparse
import csv
import json
from pathlib import Path
import tempfile

from pydantic import ValidationError

from .adapters import csv_rows
from .ingest import digest
from .product import Product, check_unique_keys
from .text import build_document


def load_products(snapshot: Path) -> list[Product]:
    info = json.loads((snapshot / "summary.json").read_text(encoding="utf-8"))
    if not isinstance(info, dict) or info.get("scope") != "offline":
        raise ValueError("Expected a CatalogIQ offline snapshot")

    def read(filename):
        with (snapshot / filename).open(encoding="utf-8") as file:
            return [Product.model_validate_json(line) for line in file]

    products, held = read("products.jsonl"), read("held.jsonl")
    all_rows = products + held
    if (not products or info.get("candidates") != len(products)
            or info.get("on_hold") != len(held) or info.get("total") != len(all_rows)):
        raise ValueError("Empty candidates or inconsistent record counts")
    if any(p.catalog_id != info.get("catalog_id") for p in all_rows):
        raise ValueError("Catalogue mismatch")
    check_unique_keys(all_rows)

    # Equal totals alone would miss a swap between candidate and held files.
    expected = {p.key: False for p in products} | {p.key: True for p in held}
    with (snapshot / "audit.jsonl").open(encoding="utf-8") as file:
        for line in file:
            row = json.loads(line)
            key, flags = row["key"], row["flags"]
            if not isinstance(key, list) or not isinstance(flags, list):
                raise ValueError("Invalid import audit")
            if expected.pop(tuple(key), None) != ("pending_review" in flags):
                raise ValueError("Product key or review status differs from import audit")
    if expected:
        raise ValueError("Incomplete import audit")
    return products


def prepare(snapshot: Path, output: Path, review: Path | None = None) -> dict:
    if output.exists():
        raise ValueError("Choose a new output folder")
    sources = [snapshot / name for name in
               ("summary.json", "products.jsonl", "held.jsonl", "audit.jsonl")]
    if review:
        sources.append(review)
    hashes = [digest(path) for path in sources]
    products = load_products(snapshot)
    flagged = set()
    if review:
        for row in csv_rows(review, {"catalog_id", "product_id"}):
            key = row["catalog_id"], row["product_id"]
            if key in flagged:
                raise ValueError("Duplicate category review entry")
            flagged.add(key)
        if flagged - {p.key for p in products}:
            raise ValueError("Category review references an unknown candidate")

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "prepared"
        stage.mkdir()
        path = stage / "documents.jsonl"
        with path.open("w", encoding="utf-8", newline="\n") as file:
            for p in products:
                document = build_document(p, omit_category=p.key in flagged)
                file.write(json.dumps(document, ensure_ascii=False) + "\n")
        if hashes != [digest(path) for path in sources]:
            raise ValueError("Snapshot changed while preparing documents")
        summary = {
            "format_version": 1, "catalog_id": products[0].catalog_id,
            "scope": "offline", "documents": len(products),
            "no_category": sum(not (p.category or p.subcategory) for p in products),
            "category_review": len(flagged), "products_sha256": hashes[1],
            "review_sha256": hashes[-1] if review else None,
            "documents_sha256": digest(path),
        }
        (stage / "manifest.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8", newline="\n"
        )
        stage.rename(output)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--category-review", type=Path)
    args = parser.parse_args()
    try:
        result = prepare(args.snapshot, args.out, args.category_review)
    except ValidationError as exc:
        parser.exit(1, f"Invalid snapshot record ({exc.error_count()} errors)\n")
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as exc:
        parser.exit(1, f"Preparation failed: {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
