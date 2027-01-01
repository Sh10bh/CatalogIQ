import csv
import json
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from catalogiq.ingest import ingest
from catalogiq.product import Product

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "storefront.json"
ROW = dict(source_rows="2", product_id="001", name="Clip, 1.5 inch", slug="clip",
           parent_category="Uncategorised", assigned_category="Other", brand="null",
           description="TEMP-TEST", price="100.00", is_active="true", stock_qty="5")
OTHER = dict(ROW, product_id="2", name="Pouch", slug="pouch", parent_category="Accessories",
             assigned_category="Cases", description="Cotton", price="null", is_active="false")


def export(tmp_path, *rows):
    path = tmp_path / "source.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, ROW.keys())
        writer.writeheader()
        writer.writerows(rows)
    return path


def read_objects(path):
    return [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()]


def test_offline_snapshot(tmp_path):
    path = export(tmp_path, ROW, OTHER)
    original = path.read_bytes()
    review = tmp_path / "review.csv"
    review.write_text("slug\npouch\n")
    out = tmp_path / "out"
    result = ingest(path, out, "shop", "supabase", review)
    assert result["total"] == 2 and result["candidates"] == result["on_hold"] == 1
    assert result["priced"] == 0
    row, = read_objects(out / "products.jsonl")
    item = Product.model_validate(row)
    assert item.key == ("shop", "001") and item.name == "Clip, 1.5 inch"
    assert item.price is item.availability is item.description is item.category is item.brand is None
    held, = read_objects(out / "held.jsonl")
    assert held["category"] == "Accessories" and held["subcategory"] == "Cases"
    assert held["description"] == "Cotton"
    assert len(read_objects(out / "audit.jsonl")) == 2
    assert path.read_bytes() == original


@pytest.mark.parametrize("bad", [
    [], [ROW], [ROW, dict(OTHER, source_rows="3")], [ROW, dict(OTHER, product_id="001")],
    [ROW, dict(OTHER, slug="clip")], [ROW, dict(OTHER, name="null")],
    [ROW, dict(OTHER, product_id="")],
])
def test_reject_broken_batches_before_writing(tmp_path, bad):
    out = tmp_path / "out"
    with pytest.raises(ValueError):
        ingest(export(tmp_path, *bad), out, "shop", "supabase")
    assert not out.exists()


def test_review_must_be_from_this_catalogue(tmp_path):
    review = tmp_path / "holds.csv"
    review.write_text("slug\nmissing\n")
    with pytest.raises(ValueError, match="absent"):
        ingest(export(tmp_path, ROW, OTHER), tmp_path / "out", "shop", "supabase", review)


def test_parent_only_and_normal_text(tmp_path):
    path = export(tmp_path, dict(OTHER, source_rows="1", parent_category="null"))
    out = tmp_path / "out"
    ingest(path, out, "test", "supabase")
    item, = read_objects(out / "products.jsonl")
    assert item["category"] == "Cases" and "subcategory" not in item


def test_independent_json_format(tmp_path):
    summary = ingest(SAMPLE, tmp_path / "store", "electronics", "storefront")
    assert summary["priced"] == 3
    products = [Product.model_validate(p) for p in read_objects(tmp_path / "store/products.jsonl")]
    assert [p.price for p in products] == [Decimal("499.99"), Decimal(500), Decimal(501), None]
    assert products[0].key == ("electronics", "001")
    assert products[0].attributes["colour"] == "white"
    assert products[2].availability is False and products[3].availability is None


def test_no_overwrite_and_repeatable_output(tmp_path):
    one, two = tmp_path / "a", tmp_path / "b"
    for out in (one, two):
        ingest(SAMPLE, out, "test", "storefront")
    with pytest.raises(ValueError, match="exists"):
        ingest(SAMPLE, one, "another", "storefront")
    for file in one.iterdir():
        assert file.read_bytes() == (two / file.name).read_bytes()


def test_strict_json_boolean(tmp_path):
    path = tmp_path / "shop.json"
    path.write_text('[{"sku":"001","title":"Pad","in_stock":"false"}]')
    with pytest.raises(ValidationError):
        ingest(path, tmp_path / "out", "test", "storefront")
