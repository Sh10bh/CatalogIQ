"""An in-memory keyword baseline over one validated prepared catalogue."""
from dataclasses import dataclass
import hashlib
import heapq
import json
import math
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from rank_bm25 import BM25Okapi

from ..product import Identifier, Text
from ..text import tokenize


class _PositiveBM25(BM25Okapi):
    # Plain Okapi IDF is zero for words occurring in exactly half the catalogue.
    # Use the same positive variant on tiny demos and on larger snapshots.
    def _calc_idf(self, nd):
        for term, frequency in nd.items():
            self.idf[term] = math.log1p(
                (self.corpus_size - frequency + 0.5) / (frequency + 0.5)
            )


class _Manifest(BaseModel):
    format_version: Literal[1]
    scope: Literal["offline"]
    catalog_id: Identifier
    documents: int = Field(strict=True, gt=0)
    documents_sha256: str
    products_sha256: str


class _Document(BaseModel):
    model_config = ConfigDict(frozen=True)
    catalog_id: Identifier
    product_id: Identifier
    display_name: Text
    category_under_review: bool
    name_tokens: list[Text] = Field(min_length=1)
    keyword_tokens: list[Text] = Field(min_length=1)


@dataclass(frozen=True)
class Hit:
    catalog_id: str
    product_id: str
    name: str
    rank: int
    score: float
    matched_terms: tuple[str, ...]


class KeywordIndex:
    """Load once per catalogue and reuse for all its searches."""

    def __init__(self, directory: Path, *, fields: str = "name"):
        if fields not in {"name", "enriched"}:
            raise ValueError("Choose either name or enriched fields")
        manifest = _Manifest.model_validate_json((directory / "manifest.json").read_bytes())
        raw = (directory / "documents.jsonl").read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest.documents_sha256:
            raise ValueError("Document checksum differs from manifest")
        docs = [_Document.model_validate_json(line) for line in raw.splitlines()]
        if len(docs) != manifest.documents:
            raise ValueError("Document count differs from manifest")
        if any(d.catalog_id != manifest.catalog_id for d in docs):
            raise ValueError("Mixed catalogues in prepared corpus")
        if len({d.product_id for d in docs}) != len(docs):
            raise ValueError("Duplicate product ID in prepared corpus")
        corpus = [d.name_tokens if fields == "name" else d.keyword_tokens for d in docs]
        self.catalog_id = manifest.catalog_id
        self.document_hash = manifest.documents_sha256
        self.products_hash = manifest.products_sha256
        self.product_ids = frozenset(d.product_id for d in docs)
        self.category_review = frozenset(d.product_id for d in docs if d.category_under_review)
        self.fields = fields
        self._docs = docs
        self._model = _PositiveBM25(corpus, k1=1.5, b=0.75)

    def __len__(self):
        return len(self._docs)

    def search(self, catalog_id: str, query: str, top_k: int = 10, *,
               eligible: set[str] | None = None) -> list[Hit]:
        if catalog_id != self.catalog_id:
            raise ValueError("Requested catalogue differs from loaded index")
        if type(top_k) is not int or top_k < 1:
            raise ValueError("top_k must be a positive integer")
        if not isinstance(query, str) or not (tokens := tokenize(query)):
            raise ValueError("Enter a search term")
        terms = [t for t in dict.fromkeys(tokens) if t in self._model.idf]
        if not terms:
            return []
        scores = self._model.get_scores(terms)
        # Discard zero matches. Use the exact ID string to break score ties.
        positions = heapq.nsmallest(
            top_k, (i for i, score in enumerate(scores) if score > 0
                    and (eligible is None or self._docs[i].product_id in eligible)),
            key=lambda i: (-scores[i], self._docs[i].product_id),
        )
        results = []
        for rank, position in enumerate(positions, 1):
            doc = self._docs[position]
            matched = tuple(t for t in terms if t in self._model.doc_freqs[position])
            results.append(Hit(doc.catalog_id, doc.product_id, doc.display_name, rank,
                               float(scores[position]), matched))
        return results
