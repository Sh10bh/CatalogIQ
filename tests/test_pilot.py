"""Metric, blinding and review integrity tests with synthetic records only."""
import json
import math
from types import SimpleNamespace

import pytest

from catalogiq.frozen import fingerprint
from catalogiq.pilot import METHODS, make_pool, validate_queries
from catalogiq.score_pilot import dcg, measures, summarize, score, validate


def test_graded_relevance_and_cutoffs():
    labels = dict(a=1, b=2, c=2, d=0, e=0, f=0, g=2)
    r = measures(["a", "b", "d", "e", "f", "c"], labels)
    expected = (1 + 3 / math.log2(3) + 3 / math.log2(7)) / dcg([2, 2, 2, 1])
    assert r["ndcg10"] == pytest.approx(expected)
    assert r["recall5"] == pytest.approx(1/3)
    assert r["recall10"] == pytest.approx(2/3)
    assert r["mrr10"] == .5 and not r["strong_first"] and r["strong_top5"]


def test_zero_relevant_and_empty_results():
    empty = measures([], {"x": 2})
    partial = measures(["x"], {"x": 1})
    negative = measures(["x"], {"x": 0})
    assert empty["no_useful"] and empty["empty"] and empty["recall10"] == 0
    assert not partial["no_useful"] and partial["mrr10"] == 0 and partial["ndcg10"] == 1
    assert negative["ndcg10"] is None and negative["no_useful"] and not negative["empty"]
    table = summarize([empty, partial, negative])
    assert table["recall5_n"] == 1 and table["ndcg10_n"] == 2 and table["ndcg10"] == .5


@pytest.mark.parametrize("ids", [["a", "a"], ["unknown"], [str(i) for i in range(11)]])
def test_invalid_ranking(ids):
    with pytest.raises(ValueError):
        measures(ids, {"a": 1, **{str(i): 0 for i in range(11)}})


def example():
    row = dict(query_id="q", query="paper", candidate_ids=["4"], additional_ids=["5", "1"])
    runs = {method: {"ids": {"q": ids}} for method, ids in
            zip(METHODS, [["2","1"], ["1","2"], ["3","1"]])}
    pool = make_pool([row], runs, {str(i): "Item " + str(i) for i in range(1, 6)})
    return pool, runs


def test_blind_pool():
    pool, runs = example()
    assert len(pool) == 5 and pool == example()[0]
    assert all(set(row) == {"query_id", "query", "product_id", "name", "grade", "reason"}
               and row["grade"] == "" and row["reason"] == "" for row in pool)


def test_no_missing_or_duplicate_grades():
    pool, _ = example()
    rows = [{**r, "grade": 1, "reason": "Partial match"} for r in pool]
    for invalid in (rows[:-1], rows + [rows[0]], pool, [{**rows[0],"name":"changed"}] + rows[1:]):
        with pytest.raises(ValueError):
            validate(pool, invalid)


@pytest.mark.parametrize("invalid", [True, 1.1, 3, -1, None, "0"])
def test_grade_types(invalid):
    pool, _ = example()
    with pytest.raises(ValueError):
        validate(pool, [dict(r, grade=invalid, reason="x") for r in pool])


def test_complete_review_and_pool_checksum(tmp_path):
    pool, runs = example()
    path = tmp_path / "blind.json"
    path.write_text(json.dumps(pool))
    key = fingerprint(path)
    run = dict(runs=runs, queries=1, pool_sha256=key)
    (tmp_path / "run.json").write_text(json.dumps(run))
    grades = tmp_path / "sample.json"
    ratings = [dict(r, grade=2 if r["product_id"] == "1" else 0, reason="test") for r in pool]
    grades.write_text(json.dumps(dict(pool_sha256=key, reviewer="human", ratings=ratings)))
    result = score(tmp_path, grades)
    assert result["hybrid_vs_ndcg10"]["bm25"]["ties"] == 1
    assert result["hybrid_vs_ndcg10"]["faiss"]["losses"] == 1
    assert result["summary"]["hybrid"]["mrr10"] == .5
    path.write_text("[]")
    with pytest.raises(ValueError, match="Wrong pool"):
        score(tmp_path, grades)


def test_split_checks():
    manifest = SimpleNamespace(catalog_id="s")
    rows = [dict(category=cat, split="heldout", catalog_id="s", query_id=cat+str(i),
                 query="book", candidate_ids=["1"], additional_ids=[])
            for cat in ["exact", "typo", "attribute", "paraphrase", "hinglish"] for i in range(4)]
    validate_queries(rows, manifest, {"1": "Title"})
    for delta in ({"split":"dev"}, {"catalog_id":"other"}, {"query_id":rows[-1]["query_id"]},
                  {"candidate_ids":["unknown"]}):
        with pytest.raises(ValueError):
            validate_queries([{**rows[0], **delta}] + rows[1:], manifest, {"1": "Title"})
