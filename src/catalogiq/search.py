"""Search a prepared catalogue with filters, or try the offline demo."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import tempfile

from pydantic import ValidationError

from .engine import SearchEngine
from .filters import Filters, FilterError
from .ingest import ingest
from .prepare import prepare
from .retrieval.bm25 import KeywordIndex


def run_query(index, query, limit):
    """Compatibility for callers with just a Day 4 keyword index."""
    return SearchEngine(index).search(index.catalog_id, query, limit).results


def demo_engine(fields="name", store="electronics"):
    filename = {"electronics":"storefront.json", "stationery":"stationery.json"}[store]
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        ingest(Path("examples") / filename, base / "input", "demo_" + store, "storefront")
        prepare(base / "input", base / "search")
        return SearchEngine(KeywordIndex(base / "search", fields=fields), base / "input")


def interactive(engine, limit, filters):
    print(f"CatalogIQ | {engine.catalog_id} | {len(engine.index)} products")
    print("Offline search. Press Enter on an empty line to exit.")
    while True:
        try:
            query = input("\nSearch > ").strip()
            if not query:
                break
            reply = engine.search(engine.catalog_id, query, limit, filters)
        except (EOFError, KeyboardInterrupt):
            break
        except ValueError as exc:
            print(exc)
            continue
        if reply.filters:
            print("Filters:", json.dumps(reply.filters, default=str))
        if not reply.results:
            print("No matching terms." if not reply.filters else "No matching products.")
        for hit in reply.results:
            detail = [f"ID {hit.product_id}"]
            if hit.price is not None:
                detail.append(f"{hit.currency} {hit.price}")
            if hit.availability is not None:
                detail.append("in stock" if hit.availability else "out of stock")
            if hit.score is not None:
                detail.append(f"score {hit.score:.3f}")
            print(f"{hit.rank}. {hit.name}  [{', '.join(detail)}]")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--index", type=Path, help="Prepared folder containing manifest.json")
    group.add_argument("--demo", action="store_true", help="Synthetic electronics")
    group.add_argument("--stationery", action="store_true", help="Synthetic stationery")
    parser.add_argument("--snapshot", type=Path, help="Matching import folder for metadata")
    parser.add_argument("--filters", help="JSON object with typed constraints")
    parser.add_argument("--fields", choices=("name", "enriched"), default="name")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--query", help="Omit for interactive search")
    args = parser.parse_args()
    if args.top_k < 1:
        parser.error("top-k must be positive")
    if args.snapshot and not args.index:
        parser.error("Use --snapshot with --index")
    try:
        filters = Filters.model_validate_json(args.filters) if args.filters is not None else None
        if args.index:
            engine = SearchEngine(KeywordIndex(args.index, fields=args.fields), args.snapshot)
        else:
            engine = demo_engine(args.fields, "stationery" if args.stationery else "electronics")
        if args.query is None:
            interactive(engine, args.top_k, filters)
        else:
            response = engine.search(engine.catalog_id, args.query, args.top_k, filters)
            print(json.dumps(asdict(response), indent=2, default=str))
    except FilterError as exc:
        parser.exit(1, f"{exc.code}: {exc}\n")
    except ValidationError as exc:
        parser.exit(1, f"Invalid filters or catalogue: {exc.errors(include_input=False, include_url=False)}\n")
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Search failed: {exc}\n")


if __name__ == "__main__":
    main()
