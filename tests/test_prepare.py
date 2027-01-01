import json
from pathlib import Path
import subprocess
import sys

import pytest

from catalogiq.ingest import ingest
from catalogiq.prepare import prepare
from catalogiq.product import Product
from catalogiq.text import build_document, tokenize

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "storefront.json"


@pytest.fixture
def snapshot(tmp_path):
    path = tmp_path / "snapshot"
    ingest(SAMPLE, path, "electronics", "storefront")
    return path


@pytest.mark.parametrize("first,second", [
    ("180 GSM", "180gsm"), ("32GB", "32 gb"), ('1.5"', "1.5 INCH"),
    ("1.5''", "1.5inch"), ("1.5″", "1.5 inch"), ('1.5 "', '1.5"'),
    ("Ａ４   PEN", "A4 pen"), ("कागज़\t  A4", "कागज़ a4")
])
def test_equivalent_forms(first, second):
    assert tokenize(first) == tokenize(second)


def test_distinguish_variants_and_preserve_identifiers():
    assert tokenize("XZ123 1.5 inch") == ["xz123", "1.5inch"]
    assert len({tuple(tokenize(f"XZ123 {x} inch")) for x in ("1", "1.5", "2")}) == 3
    assert tokenize("045 W3-077 10*12 1/2 3.0 A4 C++") == [
        "045", "w3-077", "10*12", "1/2", "3.0", "a4", "c++"]
    assert tokenize("स्कूल के लिए") == ["स्कूल", "के", "लिए"]


def test_text_views_and_original():
    item = Product(catalog_id="a", product_id="007", name="  WHITE\tLamp ",
                   source_name="  WHITE\tLamp ", slug="never-index",
                   brand="Example", category="Lighting", tags=["WHITE lamp", "Reading"],
                   description="<p>Light &amp; bright</p><p>Portable</p><script>skip()</script>",
                   price="49.00", currency="INR", attributes={"Colour": "Ivory"})
    doc = build_document(item)
    assert doc["display_name"] == item.name
    assert doc["name_tokens"] == ["white", "lamp"]
    assert doc["keyword_tokens"] == ["white","lamp","example","lighting","ivory",
                                     "reading","light","bright","portable"]
    assert "Colour: Ivory" in doc["semantic_text"]
    assert "Light & bright Portable" in doc["semantic_text"]
    assert "skip" not in doc["semantic_text"] and "49" not in doc["semantic_text"]


def test_reproducible_and_read_only(snapshot, tmp_path):
    original = {p.name: p.read_bytes() for p in snapshot.iterdir()}
    a, b = tmp_path / "first", tmp_path / "repeat"
    assert prepare(snapshot, a) == prepare(snapshot, b)
    assert all(p.read_bytes() == (b / p.name).read_bytes() for p in a.iterdir())
    assert original == {p.name: p.read_bytes() for p in snapshot.iterdir()}
    with pytest.raises(ValueError, match="new output"):
        prepare(snapshot, a)


def test_hold_and_category_review_are_independent(snapshot, tmp_path):
    source = snapshot / "products.jsonl"
    rows = source.read_text().splitlines()
    (snapshot / "held.jsonl").write_text(rows.pop() + "\n")
    source.write_text("\n".join(rows) + "\n")
    meta = snapshot / "summary.json"
    meta.write_text(json.dumps(json.loads(meta.read_text()) | {"candidates": 3, "on_hold": 1}))
    with pytest.raises(ValueError, match="audit"):
        prepare(snapshot, tmp_path / "out")
    audit = snapshot / "audit.jsonl"
    lines = audit.read_text().splitlines()
    lines[-1] = json.dumps(json.loads(lines[-1]) | {"flags": ["pending_review"]})
    audit.write_text("\n".join(lines) + "\n")
    review = tmp_path / "review.csv"
    review.write_text("catalog_id,product_id\nelectronics,001\n")
    result = prepare(snapshot, tmp_path / "out", review)
    assert result["documents"] == 3 and result["category_review"] == 1
    docs = [json.loads(s) for s in (tmp_path / "out/documents.jsonl").read_text().splitlines()]
    assert {d["product_id"] for d in docs} == {"001","002","003"}
    assert "electronics" not in docs[0]["keyword_tokens"]
    assert "Category:" not in docs[0]["semantic_text"]
    assert "electronics" in docs[1]["keyword_tokens"]


@pytest.mark.parametrize("row",["other,001","electronics,999","electronics,001\nelectronics,001"])
def test_wrong_review_list(snapshot, tmp_path, row):
    review = tmp_path / "review.csv"
    review.write_text(f"catalog_id,product_id\n{row}\n")
    with pytest.raises(ValueError):
        prepare(snapshot, tmp_path / "out", review)
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("issue",["count","catalog","duplicate","punctuation","audit"])
def test_fail_cleanly(snapshot, tmp_path, issue):
    source = snapshot / "products.jsonl"
    rows = [json.loads(s) for s in source.read_text().splitlines()]
    if issue == "count":
        rows.pop()
    elif issue == "catalog":
        rows[0]["catalog_id"] = "different"
    elif issue == "duplicate":
        rows[0]["product_id"] = rows[1]["product_id"]
    elif issue == "punctuation":
        rows[1]["name"] = "----"
    else:
        (snapshot / "audit.jsonl").write_text("")
    source.write_text("".join(json.dumps(row)+"\n" for row in rows))
    with pytest.raises(ValueError):
        prepare(snapshot, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_cli(snapshot, tmp_path):
    result = subprocess.run([sys.executable, "-m", "catalogiq.prepare", str(snapshot),
                             "--out", str(tmp_path / "out")], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["documents"] == 4
