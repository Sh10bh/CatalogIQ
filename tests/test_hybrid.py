"""Hybrid search with real BM25 and FAISS and an offline test encoder."""
import json
import numpy as np
import pytest

from catalogiq.compare_encoders import demo
from catalogiq.compare_hybrid import compare
from catalogiq.engine import SearchEngine
from catalogiq.filters import FilterError, Filters
from catalogiq.retrieval.bm25 import Hit, KeywordIndex
from catalogiq.retrieval.hybrid import DEPTH, HybridIndex, MIN_COSINE, fuse
from catalogiq.retrieval.persisted import FaissIndex, save_index
from catalogiq.retrieval.semantic import MODELS, SemanticIndex
from catalogiq import search


class Encoder:
    spec = MODELS["english"]

    def __init__(self):
        self.calls = []

    def encode(self, texts):
        self.calls.append(texts)
        vectors = np.zeros((len(texts), 384), dtype=np.float32)
        for row, text in enumerate(texts):
            t = text.lower()
            channel = 0 if "notebook" in t else 1 if "pencil" in t or "sketching" in t else 2
            if t in ("unrelated", "bicycle helmet", "qzxvplm"):
                channel = 3
            vectors[row, channel] = 1
        return vectors


def hit(pid, rank=1, score=1.0, cat="demo"):
    return Hit(cat, pid, "Item " + pid, rank, score, (pid,))


def test_fusion_uses_ranks_and_preserves_sources():
    words = [hit("a", score=999), hit("b", 2, .01)]
    vectors = [hit("b"), hit("c", 2, .7)]
    results = fuse(words, vectors, 3)
    assert [h.product_id for h in results] == ["b", "a", "c"]
    assert [h.rank for h in results] == [1, 2, 3]
    assert results[0].score == pytest.approx(1 / 62 + 1 / 61)
    assert [(h.bm25_rank, h.semantic_rank) for h in results] == [(2, 1), (1, None), (None, 2)]
    assert results[0].matched_terms == ("b",)
    assert results[2].matched_terms == ()
    assert fuse(words, vectors, 1) == results[:1]


def test_equal_vote_tie_prefers_keyword_rank():
    assert fuse([hit("z")], [hit("a")], 1)[0].product_id == "z"
    both = fuse([hit("z"), hit("a", 2)], [hit("a"), hit("z", 2)], 2)
    assert [x.product_id for x in both] == ["z", "a"]


def test_gate_keeps_lexical_evidence():
    assert fuse([], [], 10) == []
    assert fuse([], [hit("x", score=MIN_COSINE - 0.00001)], 10) == []
    assert fuse([], [hit("x", score=MIN_COSINE)], 10)[0].semantic_rank == 1
    lexical = fuse([hit("x")], [hit("x", score=-0.1)], 10)[0]
    assert lexical.semantic_rank is None and lexical.score == pytest.approx(1 / 61)


@pytest.mark.parametrize("limit", [0, -1, True, DEPTH + 1, 1.5])
def test_invalid_cutoff(limit):
    with pytest.raises(ValueError):
        fuse([], [], limit)


def test_rank_window():
    words = [hit(str(rank), rank) for rank in range(1, DEPTH + 2)]
    results = fuse(words, [hit(str(DEPTH + 1))], 2)
    assert results[1].bm25_rank is None


def test_malformed_sources():
    for words, vectors in [([hit("a")], [hit("a", cat="other")]),
                           ([hit("a"), hit("a", 2)], []), ([], [hit("b", 2)]),
                           ([], [hit("a", score=float("nan"))])]:
        with pytest.raises(ValueError):
            fuse(words, vectors, 5)


@pytest.fixture
def built(tmp_path):
    directory, queries = demo(tmp_path)
    folder = tmp_path / "vectors"
    save_index(SemanticIndex(directory, Encoder()), folder)
    dense = FaissIndex(directory, Encoder(), folder)
    hybrid = HybridIndex(KeywordIndex(directory), dense)
    return SearchEngine(hybrid, tmp_path / "input"), directory, folder, queries


def test_sources_filtered_before_fusion(built):
    engine = built[0]
    only = engine.search(engine.catalog_id, "drawing under 500", 1,
                         Filters(brand="Leafloom", availability=True))
    assert only.mode == "hybrid"
    assert only.results[0].product_id == "005"
    assert only.results[0].bm25_rank == 1
    assert all(item.price < 500 for item in only.results)
    assert engine.search(engine.catalog_id, "drawing under 0").results == []


def test_semantic_only_result_and_unrelated_search(built):
    engine = built[0]
    hit = engine.search(engine.catalog_id, "sketching under 500").results[0]
    assert hit.product_id == "005" and hit.bm25_rank is None and hit.semantic_rank == 1
    assert not engine.search(engine.catalog_id, "sketching under 100").results
    assert not engine.search(engine.catalog_id, "bicycle helmet").results
    assert not engine.search(engine.catalog_id, "qzxvplm in stock").results


def test_browse_no_model_and_price_edges(built):
    engine = built[0]
    cat = engine.catalog_id
    strict = engine.search(cat, "products under 500")
    inclusive = engine.search(cat, "products up to 500")
    assert strict.mode == inclusive.mode == "browse"
    assert {p.product_id for p in inclusive.results} - {p.product_id for p in strict.results} == {"006"}
    assert all(p.price is not None for p in inclusive.results)
    assert engine.search(cat, "drawing under 0").results == []
    assert engine.index.semantic._encoder.calls == []


def test_unknown_metadata_does_not_relax_filters(built):
    engine = SearchEngine(built[0].index)
    for query in ["notebook under 500", "drawing in stock"]:
        with pytest.raises(FilterError):
            engine.search(engine.catalog_id, query)


@pytest.mark.parametrize("field", ["catalog_id", "products_hash", "document_hash",
                                   "category_review", "product_ids"])
def test_mismatched_data(built, field):
    index = built[0].index
    setattr(index.semantic, field, "other")
    with pytest.raises(ValueError, match="mismatch"):
        HybridIndex(index.keyword, index.semantic)


def test_no_cross_catalogue_or_blank_search(built):
    engine = built[0]
    with pytest.raises(ValueError):
        engine.index.search("other", "notebook")
    with pytest.raises(ValueError):
        engine.index.search(engine.catalog_id, "  ")
    with pytest.raises(ValueError):
        engine.index.search(engine.catalog_id, "pencil", DEPTH + 1)


def test_comparison_is_dev_only(built):
    _, directory, folder, queries = built
    report = compare(directory, folder, queries, Encoder(), repeats=2)
    assert set(report["runs"]) == {"bm25", "faiss", "hybrid"}
    assert report["queries_with_suggestions"] == 5
    assert all(len(run["timings_ms"]) == 10 for run in report["runs"].values())
    queries.write_text('{"split":"test"}\n')
    with pytest.raises(ValueError, match="development"):
        compare(directory, folder, queries, Encoder())


def test_cli_hybrid(built, monkeypatch, capsys):
    monkeypatch.setattr(search, "MiniLM", lambda *_: Encoder())
    monkeypatch.setattr("sys.argv", ["search", "--stationery", "--hybrid", str(built[2]),
                                    "--query", "pencil under 500", "--top-k", "1"])
    search.main()
    reply = json.loads(capsys.readouterr().out)
    assert reply["mode"] == "hybrid"
    assert reply["results"][0]["semantic_rank"] == 1
    assert "bm25_rank" in reply["results"][0]
