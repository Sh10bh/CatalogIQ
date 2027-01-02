"""Exercise real CPU FAISS with deterministic vectors and no network access."""
import json

import faiss
import numpy as np
import pytest

from catalogiq.compare_encoders import demo
from catalogiq.engine import SearchEngine
from catalogiq.retrieval.persisted import (
    FaissIndex, canonical, digest, save_index, saved_encoder,
)
from catalogiq.retrieval.semantic import MODELS, SemanticIndex
from catalogiq.search import demo_engine
from catalogiq.verify_vectors import verify


class TinyEncoder:
    spec = MODELS["english"]

    def __init__(self):
        self.calls = []

    def encode(self, texts):
        self.calls.append(texts)
        out = np.zeros((len(texts), 384), np.float32)
        for i, text in enumerate(texts):
            out[i, int("pencil" in text.lower())] = 1
        return out


@pytest.fixture
def saved(tmp_path):
    directory, _ = demo(tmp_path)
    reference = SemanticIndex(directory, TinyEncoder())
    folder = tmp_path / "saved"
    save_index(reference, folder)
    return directory, folder, reference


def test_reload_without_reencoding_documents(saved):
    directory, folder, reference = saved
    model = TinyEncoder()
    loaded = FaissIndex(directory, model, folder)
    assert saved_encoder(folder) == "english"
    assert model.calls == []
    assert np.array_equal(loaded._flat.reconstruct_n(0, 8), reference.vectors)
    assert loaded.search(loaded.catalog_id, "pencil") == reference.search(loaded.catalog_id, "pencil")
    assert model.calls == [["pencil"]]
    assert loaded.search(loaded.catalog_id, "pencil", 1, eligible={"008"})[0].product_id == "008"
    assert loaded.search(loaded.catalog_id, "pencil", eligible=set()) == []
    assert len(model.calls) == 2


def test_saved_filter_and_tie_break(saved, tmp_path):
    directory, folder, _ = saved
    engine = SearchEngine(FaissIndex(directory, TinyEncoder(), folder), tmp_path / "input")
    reply = engine.search(engine.catalog_id, "pencil under 250", 2)
    assert [item.product_id for item in reply.results] == ["001", "003"]
    assert reply.mode == "semantic"
    assert engine.search(engine.catalog_id, "under 100").mode == "browse"
    with pytest.raises(ValueError, match="catalogue"):
        engine.search("other", "pencil")


def test_verification(saved, tmp_path):
    directory, folder, _ = saved
    result = verify(directory, folder, TinyEncoder(), tmp_path / "demo.jsonl")
    assert result["identical_vector_bytes"]
    assert (result["rows_verified"], result["hits_verified"]) == (8, 40)


def test_existing_directory_unchanged(saved):
    directory, folder, reference = saved
    with pytest.raises(ValueError, match="new output"):
        save_index(reference, folder)
    assert len(FaissIndex(directory, TinyEncoder(), folder)) == 8


@pytest.mark.parametrize("filename", ["rows.jsonl", "vectors.faiss", "manifest.json"])
def test_corruption_before_deserializing(saved, filename, monkeypatch):
    directory, folder, _ = saved
    path = folder / filename
    path.write_bytes(path.read_bytes()[:-1])
    monkeypatch.setattr(faiss, "deserialize_index", lambda _: pytest.fail("damaged data reached FAISS"))
    with pytest.raises(ValueError, match="manifest"):
        FaissIndex(directory, TinyEncoder(), folder)


def test_reordered_rows_fail_even_with_updated_digest(saved):
    directory, folder, _ = saved
    file = folder / "rows.jsonl"
    rows = file.read_bytes().splitlines(keepends=True)
    rows[1], rows[2] = rows[2], rows[1]
    file.write_bytes(b"".join(rows))
    manifest = folder / "manifest.json"
    meta = json.loads(manifest.read_bytes())
    meta["mapping_sha256"] = digest(file.read_bytes())
    manifest.write_bytes(canonical(meta))
    with pytest.raises(ValueError, match="mapping"):
        FaissIndex(directory, TinyEncoder(), folder)


def test_swapped_vectors_detected(saved):
    directory, folder, ref = saved
    other = faiss.IndexFlatIP(384)
    swapped = ref.vectors.copy()
    swapped[[0, 4]] = swapped[[4, 0]]
    other.add(swapped)
    raw = faiss.serialize_index(other).tobytes()
    (folder / "vectors.faiss").write_bytes(raw)
    manifest = folder / "manifest.json"
    meta = json.loads(manifest.read_bytes())
    meta["index_sha256"] = digest(raw)
    manifest.write_bytes(canonical(meta))
    with pytest.raises(ValueError, match="mapping"):
        FaissIndex(directory, TinyEncoder(), folder)


@pytest.mark.parametrize("field", ["products_sha256", "documents_sha256", "catalog_id"])
def test_stale_corpus_or_other_store(saved, field):
    directory, folder, _ = saved
    path = directory / "manifest.json"
    data = json.loads(path.read_bytes())
    data[field] = "unrelated"
    path.write_bytes(canonical(data))
    with pytest.raises(ValueError):
        FaissIndex(directory, TinyEncoder(), folder)


def test_other_encoder_or_store(saved):
    directory, folder, _ = saved
    other = TinyEncoder()
    other.spec = MODELS["multilingual"]
    with pytest.raises(ValueError, match="manifest"):
        FaissIndex(directory, other, folder)
    with pytest.raises(ValueError, match="manifest"):
        demo_engine(store="electronics", encoder=TinyEncoder(), saved=folder)


def test_independent_catalogues(tmp_path):
    for store, count in [("electronics", 4), ("stationery", 8)]:
        index = demo_engine(store=store, encoder=TinyEncoder()).index
        save_index(index, tmp_path / store)
        engine = demo_engine(store=store, encoder=TinyEncoder(), saved=tmp_path / store)
        result = engine.search(engine.catalog_id, "writing")
        assert len(result.results) == count
        assert all(h.catalog_id == "demo_" + store for h in result.results)


def test_cli_build_search_and_refuse_overwrite(tmp_path, monkeypatch, capsys):
    from catalogiq import build_vectors, search
    folder = tmp_path / "stationery test"
    for module in (build_vectors, search):
        monkeypatch.setattr(module, "MiniLM", lambda *_: TinyEncoder())
    monkeypatch.setattr("sys.argv", ["build", "--stationery", "--out", str(folder)])
    build_vectors.main()
    with pytest.raises(SystemExit) as exc:
        build_vectors.main()
    assert exc.value.code == 2
    capsys.readouterr()
    monkeypatch.setattr("sys.argv", ["search", "--stationery", "--faiss", str(folder),
                                    "--top-k", "1", "--query", "pencil under 500"])
    search.main()
    assert json.loads(capsys.readouterr().out)["results"][0]["product_id"] == "005"


def test_cannot_use_a_held_out_split(saved, tmp_path):
    path = tmp_path / "invalid.jsonl"
    path.write_text('{"split":"test"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="development"):
        verify(saved[0], saved[1], TinyEncoder(), path)
