import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

import pytest

from catalogiq.benchmark import compare
from catalogiq.ingest import ingest
from catalogiq.prepare import prepare
from catalogiq.retrieval.bm25 import KeywordIndex
from catalogiq.search import run_query

ROOT = Path(__file__).resolve().parents[1]


def build(tmp, names, catalog="store"):
    source = tmp / "input.json"
    rows = [{"sku": key, "title": value, "department": "Office supplies"}
            for key, value in names]
    source.write_text(json.dumps(rows), encoding="utf-8")
    ingest(source, tmp / "in", catalog, "storefront")
    prepare(tmp / "in", tmp / "out")
    return tmp / "out"


@pytest.fixture
def folder(tmp_path):
    return build(tmp_path, [("b", "Clip 1 inch"), ("a", "Clip 1.5 inch"),
                            ("c", "Clip 2 inch"), ("d", "Pencil box")])


def test_exact_measurement_and_partial_matches(folder):
    index = KeywordIndex(folder)
    hits = index.search("store", 'cLiP 1.5"')
    assert [hit.product_id for hit in hits] == ["a", "b", "c"]
    assert [hit.rank for hit in hits] == [1, 2, 3]
    assert hits[0].matched_terms == ("clip", "1.5inch")
    assert hits[0].score > hits[1].score == hits[2].score > 0
    assert hits == index.search("store", "clip clip 1.5inch")
    assert index.search("store", "clip", 1)[0].product_id == "a"


def test_empty_result_and_no_zero_score_padding(folder):
    index = KeywordIndex(folder)
    assert index.search("store", "nonesuch") == []
    assert len(index.search("store", "pencil")) == 1


def test_catalogue_gate(folder):
    with pytest.raises(ValueError, match="catalogue"):
        KeywordIndex(folder).search("other", "clip")


@pytest.mark.parametrize("bad", ["", "  ", "???", None])
def test_invalid_terms(folder, bad):
    with pytest.raises(ValueError, match="search term"):
        KeywordIndex(folder).search("store", bad)


@pytest.mark.parametrize("limit", [0, -1, 1.5, True])
def test_invalid_limits(folder, limit):
    with pytest.raises(ValueError, match="top_k"):
        KeywordIndex(folder).search("store", "clip", limit)


def test_name_and_enriched_fields(folder):
    assert not KeywordIndex(folder).search("store", "office")
    assert len(KeywordIndex(folder, fields="enriched").search("store", "office")) == 4


def test_two_equal_size_titles_have_positive_idf_even_for_half_the_corpus(tmp_path):
    folder = build(tmp_path, [("001","Red mug"), ("002","Blue mug")])
    index = KeywordIndex(folder)
    assert index.search("store","red")[0].score == pytest.approx(math.log(2))
    assert index.search("store","mug")[0].score == pytest.approx(math.log(1.2))


def test_single_record_and_independent_stores(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    one = KeywordIndex(build(a,[("001","किताब")],"first"))
    two = KeywordIndex(build(b,[("001","Notebook")],"second"))
    assert one.search("first","किताब")[0].score > 0
    assert two.search("second","notebook")[0].product_id == "001"
    assert two.search("second","किताब") == []


def test_order_does_not_break_ties(tmp_path):
    index = KeywordIndex(build(tmp_path,[("z","lamp"),("a","lamp")]))
    assert [x.product_id for x in index.search("store","lamp")] == ["a","z"]


@pytest.mark.parametrize("issue", ["count","checksum","duplicate","catalog"])
def test_invalid_input_rejected(folder, issue):
    path = folder / "documents.jsonl"
    manifest = folder / "manifest.json"
    info = json.loads(manifest.read_bytes())
    rows = [json.loads(s) for s in path.read_bytes().splitlines()]
    if issue == "duplicate":
        rows[1]["product_id"] = rows[0]["product_id"]
    if issue == "catalog":
        rows[0]["catalog_id"] = "other"
    if issue == "count":
        info["documents"] += 1
    path.write_bytes(b"\n".join(json.dumps(d, sort_keys=True).encode() for d in rows))
    if issue != "checksum":
        info["documents_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(info))
    with pytest.raises(ValueError):
        KeywordIndex(folder)


@pytest.mark.parametrize("query", ["lamp under 500","below ₹500","500 ke andar", "lamps <= 500"])
def test_budget_is_not_a_keyword_filter(folder, query):
    with pytest.raises(ValueError, match="Price"):
        run_query(KeywordIndex(folder), query, 5)


def test_cli_json_and_interactive():
    command = [sys.executable,"-m","catalogiq.search","--demo","--top-k","1"]
    run = subprocess.run(command + ["--query","desk lamp"], cwd=ROOT, check=True,
                         capture_output=True, text=True)
    hit, = json.loads(run.stdout)["results"]
    assert hit["name"] == "Folding desk lamp" and hit["product_id"] == "002"
    prompt = subprocess.run(command, cwd=ROOT, input="desk lamp\nxyzzy\n\n",
                            check=True, capture_output=True, text=True)
    assert "Folding desk lamp" in prompt.stdout and "No matching terms" in prompt.stdout


def test_dev_comparison_and_rejection_of_other_splits(tmp_path,folder):
    queries = tmp_path / "q.jsonl"
    row = {"query_id":"q","query":"clip","catalog_id":"store","split":"dev"}
    queries.write_text(json.dumps(row))
    report = compare(folder, queries, passes=2)
    assert report["runs"]["name"]["samples"] == 2
    assert len(report["runs"]["enriched"]["results"]["q"]["hits"]) == 3
    queries.write_text(json.dumps(row | {"split":"heldout"}))
    with pytest.raises(ValueError, match="development"):
        compare(folder, queries)
