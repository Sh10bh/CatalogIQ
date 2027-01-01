"""Two source formats. Both return the same validated Product type."""
import csv
import json
from decimal import Decimal
from pathlib import Path

from .product import Product


def csv_rows(path: Path, required: set[str]):
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, strict=True)
        fields = reader.fieldnames or []
        if len(set(fields)) != len(fields) or not required.issubset(fields):
            raise ValueError("Missing required columns or duplicate CSV headers")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"Invalid CSV width near line {reader.line_num}")
            yield row


def optional(value: str) -> str | None:
    return None if value.strip().casefold() in {"", "null"} else value


def review_slugs(path: Path) -> set[str]:
    slugs = set()
    for row in csv_rows(path, {"slug"}):
        slug = optional(row["slug"])
        if slug is None or slug in slugs:
            raise ValueError("Missing or duplicate review slug")
        slugs.add(slug)
    return slugs


def supabase_export(path: Path, catalog_id: str, holds: set[str]):
    """Offline text snapshot. The source has no verified commercial feed."""
    fields = {
        "source_rows", "product_id", "name", "slug", "parent_category",
        "assigned_category", "description", "price", "is_active", "stock_qty"
    }
    rows = list(csv_rows(path, fields))
    if any(row["source_rows"].strip() != str(len(rows)) for row in rows):
        raise ValueError("Incomplete export or inconsistent source_rows")
    slugs = {optional(row["slug"]) for row in rows}
    if None in slugs or len(slugs) != len(rows):
        raise ValueError("Missing or duplicate slug in the offline snapshot")
    if holds - slugs:
        raise ValueError("Review list contains slugs absent from this export")

    for position, row in enumerate(rows, 1):
        data = {key: optional(value) for key, value in row.items()}
        flags = []
        if data["slug"] in holds:
            flags.append("pending_review")
        description = data["description"]
        if description and description.strip().casefold() == "temp-test":
            description = None
            flags.append("temporary_values")
        if data["price"] is not None:
            flags.append("unverified_price")
        parent, child = data["parent_category"], data["assigned_category"]
        if (parent, child) == ("Uncategorised", "Other"):
            parent, child = None, None
            flags.append("fallback_category")
        if parent is None:
            parent, child = child, None

        # Source stock and active flags are not customer eligibility in this offline study.
        product = Product(
            catalog_id=catalog_id, product_id=data["product_id"], name=data["name"],
            slug=data["slug"], source_name=data.get("source_name"),
            category=parent, subcategory=child, description=description,
            brand=data.get("brand"), unit=data.get("unit"), image_url=data.get("first_image_url")
        )
        yield product, {"record": position, "flags": flags}


def storefront_json(path: Path, catalog_id: str):
    """A different shop uses sku, title, department and an optional offer."""
    rows = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal)
    if not isinstance(rows, list):
        raise ValueError("Expected a JSON array")
    for position, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"Expected an object at record {position}")
        offer = row.get("offer")
        if offer is not None and (
            not isinstance(offer, dict) or not {"amount", "currency"} <= offer.keys()
        ):
            raise ValueError(f"Invalid offer at record {position}")
        offer = offer or {}
        product = Product(
            catalog_id=catalog_id, product_id=row.get("sku"), name=row.get("title"),
            category=row.get("department"), subcategory=row.get("type"),
            price=offer.get("amount"), currency=offer.get("currency"),
            availability=row.get("in_stock"), attributes=row.get("specs", {}),
            description=row.get("summary"), brand=row.get("maker"),
        )
        yield product, {"record": position, "flags": []}
