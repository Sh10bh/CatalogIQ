"""Offline checks for the query experiment and evaluation freeze."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from catalogiq import frozen
from catalogiq.ablation import code_probes, decision, first
from catalogiq.retrieval.hybrid import HybridIndex, compact_request
from catalogiq.search import demo_engine

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("query,expected", [
    ("exam mein likhne ke liye pad", "exam likhne pad"),
    ("16 gb ki pendrive chahiye", "16 gb pendrive"),
    ("MUJHE A4 180 gsm paper DIKHAO", "A4 180 gsm paper"),
    ("mujhe ZX-001.2/XL ke liye case", "ZX-001.2/XL case"),
    ("ke liye chahiye", "ke liye chahiye"),
    ("mujhe !!!", "mujhe !!!"),
    ("KI-005 ke liye cover", "KI-005 cover"),
    ("Dikhao-X.2 KI", "Dikhao-X.2 KI"),
    ("chahiye-002", "chahiye-002"),
    ("  table  ki item  ", "  table  ki item  "),
    ("cooking 101", "cooking 101"),
    ("ordinary diary", "ordinary diary"),
])
def test_compact(query, expected):
    assert compact_request(query) == expected


def test_only_dense_input_changes_and_eligibility_survives():
    class Stub:
        fields = "name"
        catalog_id = "demo"
        document_hash = products_hash = "same"
        product_ids = frozenset({"1"})
        category_review = frozenset()

        def search(self, cat, query, top_k, *, eligible):
            self.last = (query, eligible)
            return []

    kw, vec = Stub(), Stub()
    query = "mujhe 32GB ki drive chahiye"
    HybridIndex(kw, vec).search("demo", query, eligible={"1"})
    assert kw.last == (query, {"1"})
    assert vec.last == ("32GB drive", {"1"})
    HybridIndex(kw, vec, compact_hinglish=False).search("demo", query, eligible={"1"})
    assert vec.last == kw.last


def test_mixed_language_filter_boundaries():
    engine = demo_engine()
    assert engine.search(engine.catalog_id, "lamp 500 ke andar").results[0].product_id == "001"
    assert len(engine.search(engine.catalog_id, "lamp 500 tak").results) == 2


def test_unique_code_probe_selection():
    docs = [SimpleNamespace(product_id=str(i), name_tokens=t.split())
            for i, t in enumerate(["xy001 ruler", "abc111 pencil", "another abc111",
                                    "a4 book", "123 item", "bk283 bk283"])]
    assert list(code_probes(docs)) == [("XY001", "0"), ("BK283", "5")]
    assert first(["001", "x"], ["x"]) == 2
    assert first(["001"], ["1"]) is None


def test_adoption_requires_improvement_without_regressions():
    example = dict(old_rank=None, new_rank=8, old_ids=["a"], new_ids=["b"],
                   category="hinglish", candidate_ids=["b"])
    code = dict(old_ids=["c"], new_ids=["c"], expected="c")
    assert decision([example], [code])["compact_hinglish"]
    for change in (dict(new_rank=None), dict(category="typo"), dict(candidate_ids=[])):
        assert not decision([{**example, **change}], [code])["compact_hinglish"]
    assert not decision([example], [{**code, "new_ids": ["d"]}])["compact_hinglish"]
    assert not decision([example, {**example, "old_rank": 3}], [code])["compact_hinglish"]
    with pytest.raises(ValueError):
        decision([example], [])


def test_locked_settings(monkeypatch):
    lock = ROOT / "evaluation.lock"
    frozen.verify(lock)
    monkeypatch.setattr(frozen.hybrid, "RRF_K", 99)
    with pytest.raises(ValueError, match="settings"):
        frozen.verify(lock)


def test_private_file_and_version_mismatch(tmp_path, monkeypatch):
    lock = ROOT / "evaluation.lock"
    meta = json.loads(lock.read_bytes())
    for item in frozen.INPUTS:
        f = tmp_path / item
        f.parent.mkdir(exist_ok=True)
        f.write_bytes(b"fixture")
    receipt = {"settings": meta, "input_sha256": frozen.private_inputs(tmp_path)}
    (tmp_path / "inputs.lock").write_text(json.dumps(receipt))
    monkeypatch.setattr(frozen, "model_files", lambda *args: None)
    monkeypatch.setattr(frozen, "dependencies", lambda: meta["packages"])
    frozen.verify(lock, tmp_path)
    (tmp_path / frozen.INPUTS[0]).write_bytes(b"changed")
    with pytest.raises(ValueError, match="inputs"):
        frozen.verify(lock, tmp_path)
    monkeypatch.setattr(frozen, "dependencies", lambda: {})
    with pytest.raises(ValueError, match="versions"):
        frozen.verify(lock, tmp_path)
