"""CPU sentence embeddings and exact cosine ranking for offline experiments."""
from dataclasses import dataclass
import hashlib
from pathlib import Path
import shutil
import tempfile
from typing import Protocol
from urllib.request import urlopen

import numpy as np

from .bm25 import Hit
from .corpus import read_corpus


@dataclass(frozen=True)
class Model:
    name: str
    revision: str
    max_length: int
    tokenizer_hash: str
    weights_hash: str


MODELS = {
    "english": Model(
        "all-MiniLM-L6-v2", "1110a243fdf4706b3f48f1d95db1a4f5529b4d41", 256,
        "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
        "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21"),
    "multilingual": Model(
        "paraphrase-multilingual-MiniLM-L12-v2", "e8f8c211226b894fcb81acc59f3b34ba3efd5f42", 128,
        "2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8",
        "98a01d88b7de996cdea58c32ca71208c09968d143798814b2ea09d3439dc334f"),
}
WEIGHTS = "model_quint8_avx2.onnx"


def check_file(path: Path, digest: str):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
            raise ValueError(f"Checksum mismatch for {path.name}")


def model_files(root: Path, model: Model, download=False):
    folder = root / model.name
    for relative, digest in [("tokenizer.json", model.tokenizer_hash),
                             ("onnx/" + WEIGHTS, model.weights_hash)]:
        target = folder / Path(relative).name
        if not target.exists():
            if not download:
                raise FileNotFoundError(f"Missing {target}. Use --download to fetch the pinned files.")
            folder.mkdir(parents=True, exist_ok=True)
            url = f"https://huggingface.co/sentence-transformers/{model.name}/resolve/{model.revision}/{relative}"
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                partial = Path(tmp) / target.name
                with urlopen(url, timeout=120) as response, partial.open("wb") as f:
                    shutil.copyfileobj(response, f)
                check_file(partial, digest)
                partial.replace(target)
        else:
            check_file(target, digest)
    return folder


def unit_rows(matrix):
    values = np.asarray(matrix, dtype=np.float32)
    if values.ndim != 2 or not all(values.shape) or not np.isfinite(values).all():
        raise ValueError("Expected a nonempty finite embedding matrix")
    norms = np.linalg.norm(values, axis=1, keepdims=True)
    if np.any(norms == 0) or not np.isfinite(norms).all():
        raise ValueError("Invalid embedding norm")
    return np.ascontiguousarray(values / norms)


def mean_pool(hidden, mask):
    """Average real tokens, including model special tokens, and ignore padding."""
    if hidden.ndim != 3 or hidden.shape[:2] != mask.shape or not np.isin(mask, [0, 1]).all():
        raise ValueError("Invalid attention mask or token tensor")
    count = mask.sum(axis=1, keepdims=True)
    if np.any(count < 1):
        raise ValueError("Cannot pool all-padding input")
    return (hidden * mask[..., None].astype(np.float32)).sum(axis=1) / count.astype(np.float32)


class Encoder(Protocol):
    def encode(self, texts: list[str]) -> np.ndarray: ...


class MiniLM:
    """Run the published 8-bit Sentence Transformers graphs using ONNX Runtime."""

    def __init__(self, root: Path, name: str, *, threads: int = 2):
        from tokenizers import Tokenizer
        import onnxruntime as ort

        self.spec = MODELS[name]
        folder = model_files(root, self.spec)
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=self.spec.max_length)
        padding = self.tokenizer.padding
        self.tokenizer.enable_padding(pad_id=padding["pad_id"], pad_token=padding["pad_token"])
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(folder / WEIGHTS), options,
                                            providers=["CPUExecutionProvider"])

    def encode(self, texts):
        tokens = self.tokenizer.encode_batch(texts)
        feed = {"input_ids": np.array([t.ids for t in tokens], dtype=np.int64),
                "attention_mask": np.array([t.attention_mask for t in tokens], dtype=np.int64),
                "token_type_ids": np.array([t.type_ids for t in tokens], dtype=np.int64)}
        hidden, = self.session.run(["last_hidden_state"], feed)
        return mean_pool(hidden, feed["attention_mask"])


class DenseIndex:
    """Shared query checks, catalogue binding and lookup for exact cosine search."""

    mode = "semantic"

    def __init__(self, directory: Path, encoder: Encoder):
        manifest, docs = read_corpus(directory)
        self.catalog_id = manifest.catalog_id
        self.document_hash = manifest.documents_sha256
        self.products_hash = manifest.products_sha256
        self.product_ids = frozenset(d.product_id for d in docs)
        self.category_review = frozenset(d.product_id for d in docs if d.category_under_review)
        self.fields = "semantic_text"
        self._encoder = encoder
        self._docs = docs

    def scores(self, vector):
        raise NotImplementedError

    def __len__(self):
        return len(self._docs)

    def search(self, catalog_id, query, top_k=10, *, eligible=None):
        if catalog_id != self.catalog_id:
            raise ValueError("Requested catalogue differs from loaded index")
        if type(top_k) is not int or top_k < 1:
            raise ValueError("top_k must be a positive integer")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Enter a search term")
        if eligible is not None and not eligible:
            return []
        vector = unit_rows(self._encoder.encode([query]))
        if vector.shape != (1, self.dimensions):
            raise ValueError("Incompatible query embedding")
        scores = self.scores(vector)
        # The order of equal scores is independent of insertion order.
        valid = (range(len(self)) if eligible is None else
                 (i for i, d in enumerate(self._docs) if d.product_id in eligible))
        order = sorted(valid, key=lambda i: (-scores[i], self._docs[i].product_id))[:top_k]
        return [Hit(self.catalog_id, self._docs[i].product_id, self._docs[i].display_name,
                    rank, float(scores[i]), ()) for rank, i in enumerate(order, 1)]


class SemanticIndex(DenseIndex):
    """In-memory NumPy reference for encoder comparisons and index construction."""

    def __init__(self, directory: Path, encoder: Encoder, *, batch_size: int = 32):
        if type(batch_size) is not int or batch_size < 1:
            raise ValueError("Use a positive batch size")
        super().__init__(directory, encoder)
        docs = self._docs
        chunks = []
        for start in range(0, len(docs), batch_size):
            texts = [d.semantic_text for d in docs[start:start + batch_size]]
            chunk = unit_rows(encoder.encode(texts))
            if len(chunk) != len(texts):
                raise ValueError("Encoder returned an incorrect number of vectors")
            chunks.append(chunk)
        self.vectors = np.concatenate(chunks)
        self.vectors.flags.writeable = False
        self.dimensions = self.vectors.shape[1]

    def scores(self, vector):
        return self.vectors @ vector[0]
