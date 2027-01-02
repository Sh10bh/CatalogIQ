"""Persist exact, catalogue-scoped FAISS indexes. Only load trusted local builds."""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import tempfile

import faiss
import numpy as np

from .semantic import DenseIndex, MODELS, SemanticIndex


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(data):
    return (json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def encoder_name(spec):
    for name, pinned in MODELS.items():
        if pinned == spec:
            return name
    raise ValueError("Use a pinned encoder to create or read the index")


def saved_encoder(folder):
    meta = json.loads((folder / "manifest.json").read_bytes())
    if isinstance(meta, dict) and isinstance(meta.get("encoder"), str) and meta["encoder"] in MODELS:
        return meta["encoder"]
    raise ValueError("Unrecognised FAISS encoder")


def metadata(index, raw, mapping):
    spec = index._encoder.spec
    return {
        "format": "catalogiq-flat-ip-v1", "scope": "offline",
        "catalog_id": index.catalog_id, "count": len(index), "dimensions": 384,
        "documents_sha256": index.document_hash, "products_sha256": index.products_hash,
        "encoder": encoder_name(spec), "model": asdict(spec),
        "pooling": "masked-mean-l2", "fields": index.fields,
        "faiss_version": faiss.__version__, "index_sha256": digest(raw),
        "mapping_sha256": digest(mapping),
    }


def mapping_bytes(docs, vectors):
    return b"".join(canonical({"row": i, "catalog_id": doc.catalog_id,
                               "product_id": doc.product_id, "vector_sha256": digest(vec.tobytes())})
                    for i, (doc, vec) in enumerate(zip(docs, vectors, strict=True)))


def validate_vectors(vectors, count):
    if (vectors.shape != (count, 384) or vectors.dtype != np.float32
            or not np.isfinite(vectors).all()
            or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-5)):
        raise ValueError("Expected 384-dimensional normalized product embeddings")


def save_index(reference: SemanticIndex, folder: Path):
    """Publish the index and its row bindings together, without overwriting a build."""
    if folder.exists():
        raise ValueError("Choose a new output folder")
    validate_vectors(reference.vectors, len(reference))
    flat = faiss.IndexFlatIP(reference.dimensions)
    flat.add(reference.vectors)
    raw = faiss.serialize_index(flat).tobytes()
    mapping = mapping_bytes(reference._docs, reference.vectors)
    meta = metadata(reference, raw, mapping)
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        stage = Path(tmp) / "build"
        stage.mkdir()
        (stage / "vectors.faiss").write_bytes(raw)
        (stage / "rows.jsonl").write_bytes(mapping)
        (stage / "manifest.json").write_bytes(canonical(meta))
        stage.rename(folder)
    return meta


class FaissIndex(DenseIndex):
    """Open a saved FlatIP index without calling the document encoder."""

    def __init__(self, directory, encoder, folder):
        super().__init__(directory, encoder)
        raw = (folder / "vectors.faiss").read_bytes()
        mapping = (folder / "rows.jsonl").read_bytes()
        expected = metadata(self, raw, mapping)
        if (folder / "manifest.json").read_bytes() != canonical(expected):
            raise ValueError("FAISS manifest mismatch. Check catalogue, model, version and file hashes")
        self.dimensions = expected["dimensions"]
        header_size = faiss.serialize_index(faiss.IndexFlatIP(self.dimensions)).size
        if len(raw) != header_size + len(self) * self.dimensions * 4:
            raise ValueError("Unexpected FAISS index length")
        index = faiss.deserialize_index(np.frombuffer(raw, dtype=np.uint8))
        if (not isinstance(index, faiss.IndexFlatIP) or index.metric_type != faiss.METRIC_INNER_PRODUCT
                or index.d != self.dimensions or index.ntotal != len(self) or not index.is_trained):
            raise ValueError("Invalid FAISS index configuration")
        vectors = index.reconstruct_n(0, len(self))
        validate_vectors(vectors, len(self))
        if mapping != mapping_bytes(self._docs, vectors):
            raise ValueError("FAISS row mapping differs from catalogue IDs or vector fingerprints")
        self._flat = index

    def scores(self, vector):
        # Request every score so strict filters and product-ID ties apply before truncation.
        values, positions = self._flat.search(vector, len(self))
        scores = np.empty(len(self), dtype=np.float32)
        scores[positions[0]] = values[0]
        return scores
