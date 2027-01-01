"""Validate a JSON array already in the canonical format."""
import argparse
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from .product import Product, check_unique_keys


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="Path to a canonical JSON array")
    args = parser.parse_args()
    try:
        products = TypeAdapter(list[Product]).validate_json(args.file.read_bytes())
        if not products:
            raise ValueError("Supply at least one product")
        check_unique_keys(products)
    except ValidationError as exc:
        for issue in exc.errors(include_input=False, include_url=False)[:5]:
            location = ".".join(map(str, issue["loc"])) or "file"
            print(f'{location}: {issue["msg"]}')
        parser.exit(1, f"{exc.error_count()} validation error(s). No data written.\n")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")

    catalogs = {p.catalog_id for p in products}
    priced = sum(p.price is not None for p in products)
    print(f"Validated {len(products)} products across {len(catalogs)} catalogues.")
    print(f"With price: {priced} | Unknown price: {len(products) - priced}")


if __name__ == "__main__":
    main()
