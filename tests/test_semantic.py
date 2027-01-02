"""Local tests require neither downloads nor the optional model packages."""
import json
import numpy as np
import pytest

from catalogiq.compare_encoders import demo, dev_rows
from catalogiq.engine import SearchEngine
from catalogiq.retrieval.semantic import (
    MODELS, SemanticIndex, mean_pool, model_files, unit_rows,
)


class Fake:
    def encode(self, texts):
        return np.array([[1, 0] if "pencil" in text.lower() else [0, 2] for text in texts])


@pytest.fixture
def sample(tmp_path):
    return demo(tmp_path)


def test_padding_and_cosine():
    tokens = np.array([[[6, 0], [0, 8], [500, -500]]])
    pooled = mean_pool(tokens, np.array([[1, 1, 0]]))
    np.testing.assert_allclose(pooled, [[3, 4]])
    vec = unit_rows(pooled)
    np.testing.assert_allclose(vec, [[.6, .8]])
    assert vec.dtype == np.float32 and vec.flags.c_contiguous


@pytest.mark.parametrize("matrix", [[], [[]], [1, 2], [[0, 0]], [[np.nan]], [[np.inf]]])
def test_bad_embeddings(matrix):
    with pytest.raises(ValueError):
        unit_rows(matrix)


@pytest.mark.parametrize("mask", [[[0, 0]], [[1, -1]], [[1]]])
def test_bad_masks(mask):
    with pytest.raises(ValueError):
        mean_pool(np.ones((1, 2, 3)), np.array(mask))


def test_stable_order_and_filter_before_limit(sample):
    index = SemanticIndex(sample[0], Fake(), batch_size=3)
    cat = index.catalog_id
    assert len(index) == 8 and not index.vectors.flags.writeable
    hits = index.search(cat, "pencil", 3)
    assert [h.product_id for h in hits] == ["005", "001", "002"]
    assert hits[0].rank == 1 and hits[0].score == 1
    assert index.search(cat, "pencil", 1, eligible={"008"})[0].product_id == "008"
    assert index.search(cat, "pencil", eligible=set()) == []
    assert index.search(cat, "pencil", eligible={"no-such-id"}) == []


def test_search_with_snapshot(sample, tmp_path):
    engine = SearchEngine(SemanticIndex(sample[0], Fake()), tmp_path / "input")
    cat = engine.catalog_id
    resp = engine.search(cat, "pencil under 500", 1)
    assert resp.mode == "semantic" and resp.fields == "semantic_text"
    assert resp.results[0].product_id == "005"
    assert engine.search(cat, "products under 500").mode == "browse"
    assert all(item.price < 100 for item in engine.search(cat, "pencil under 100").results)


def test_limits_and_isolation(sample):
    index = SemanticIndex(sample[0], Fake())
    for params in [("other", "pencil", 1), (index.catalog_id, " ", 1),
                   (index.catalog_id, "pencil", True), (index.catalog_id, "pencil", 0)]:
        with pytest.raises(ValueError):
            index.search(*params)


def test_encoder_contract(sample):
    fake = Fake()
    with pytest.raises(ValueError, match="batch size"):
        SemanticIndex(sample[0], fake, batch_size=0)
    index = SemanticIndex(sample[0], fake)
    fake.encode = lambda texts: np.ones((1, 3))
    with pytest.raises(ValueError, match="Incompatible"):
        index.search(index.catalog_id, "pencil")
    with pytest.raises(ValueError, match="number"):
        SemanticIndex(sample[0], fake)


def test_development_split(sample):
    path, query_file = sample
    _, rows = dev_rows(path, query_file)
    assert len(rows) == 5
    for changes in [dict(split="test"), dict(catalog_id="unrelated"),
                    dict(query_id=rows[1]["query_id"]), dict(query=""),
                    dict(candidate_ids=["unknown"]), dict(candidate_ids=[[]])]:
        changed = [dict(rows[0], **changes), *rows[1:]]
        query_file.write_text("".join(json.dumps(row) + "\n" for row in changed))
        with pytest.raises(ValueError):
            dev_rows(path, query_file)


def test_local_file_verification(tmp_path):
    model = MODELS["english"]
    with pytest.raises(FileNotFoundError):
        model_files(tmp_path, model)
    folder = tmp_path / model.name
    folder.mkdir()
    (folder / "tokenizer.json").write_bytes(b"wrong file")
    with pytest.raises(ValueError, match="Checksum"):
        model_files(tmp_path, model, download=True)
