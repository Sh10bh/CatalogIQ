"""Check persisted demo routing with real FAISS and deterministic offline vectors."""
import numpy as np
import pytest
from fastapi.testclient import TestClient

from catalogiq import api, demo_assets
from catalogiq.retrieval.semantic import MODELS


class Encoder:
    spec = MODELS["english"]

    def encode(self, texts):
        results = np.zeros((len(texts), 384), np.float32)
        for i, text in enumerate(texts):
            text = text.lower()
            results[i, 0 if "reading" in text else 1 if "pencil" in text or text == "drawing" else 2] = 1
        return results


def test_default_server_does_not_load_models(monkeypatch):
    monkeypatch.delenv("CATALOGIQ_DEMO_ROOT", raising=False)
    with TestClient(api.app) as client:
        r = client.post("/api/v1/search", json=dict(catalog_id="demo_stationery",
                        query="drawing", search_mode="hybrid"))
        assert r.status_code == 422 and r.json()["detail"]["code"] == "mode_unavailable"


def test_vector_routing_survives_restart(tmp_path, monkeypatch):
    root = tmp_path / "catalogs"
    demo_assets.build(root, Encoder())
    monkeypatch.setenv("CATALOGIQ_DEMO_ROOT", str(root))
    monkeypatch.setattr(api, "MiniLM", lambda *_: Encoder())
    files = list(root.rglob("*.faiss"))
    timestamps = [f.stat().st_mtime_ns for f in files]
    for _ in range(2):
        with TestClient(api.app) as client:
            assert "const vectors=true" in client.get("/").text
            for store, query, expected in (("electronics", "reading", "001"),
                                           ("stationery", "drawing pencils under 500", "005")):
                catalog = "demo_" + store
                modes = client.get(f"/api/v1/catalogs/{catalog}/status").json()["search_modes"]
                assert modes == ["bm25", "semantic", "hybrid"]
                for mode in modes:
                    body = dict(catalog_id=catalog, query=query, search_mode=mode, top_k=1)
                    reply = client.post("/api/v1/search", json=body).json()
                    hit, = reply["results"]
                    assert reply["mode"] == mode
                    assert hit["catalog_id"] == catalog and hit["product_id"] == expected
                    if mode == "hybrid":
                        assert hit["retrieval_sources"] == ["bm25", "semantic"]
                        assert hit["bm25_rank"] == hit["semantic_rank"] == 1
            r = client.post("/api/v1/search", json=dict(catalog_id="demo_electronics",
                            query="under 500", search_mode="hybrid")).json()
            assert r["mode"] == "browse" and len(r["results"]) == 1
            assert r["results"][0]["retrieval_sources"] == []
    assert len(files) == 2 and timestamps == [f.stat().st_mtime_ns for f in files]


def test_corrupt_bundle_stops_readiness(tmp_path):
    root = tmp_path / "catalogs"
    demo_assets.build(root, Encoder())
    next(root.rglob("rows.jsonl")).write_bytes(b"")
    with pytest.raises(ValueError, match="manifest"):
        demo_assets.load(root, Encoder())
