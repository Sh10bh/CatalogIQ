"""Catalogue-scoped reciprocal rank fusion for local experiments."""
from dataclasses import dataclass
import math
import re

from .bm25 import Hit, KeywordIndex
from .semantic import DenseIndex

RRF_K = 60
DEPTH = 50
MIN_COSINE = 0.35
COMPACT_HINGLISH = True

# Match standalone request phrases only. Never split a hyphenated or dotted code.
_CUE = re.compile(r"(?<!\S)(?:ke\s+liye|chahiye|dikhao|mujhe)(?=\s|$)", re.I)
_PARTICLE = re.compile(r"(?<!\S)(?:ka|ki|ke|mein)(?=\s|$)", re.I)


def compact_request(query: str) -> str:
    """Keep content words and original measurements for the English encoder."""
    if not _CUE.search(query):
        return query
    reduced = " ".join(_PARTICLE.sub(" ", _CUE.sub(" ", query)).split())
    return reduced if any(c.isalnum() for c in reduced) else query


@dataclass(frozen=True)
class HybridHit(Hit):
    bm25_rank: int | None
    semantic_rank: int | None


def fuse(keyword: list[Hit], semantic: list[Hit], top_k: int) -> list[HybridHit]:
    """Add reciprocal votes for distinct products. Only the source ranks are added."""
    if type(top_k) is not int or not 1 <= top_k <= DEPTH:
        raise ValueError(f"Hybrid top_k must be an integer from 1 to {DEPTH}")
    catalogues = {h.catalog_id for hits in (keyword, semantic) for h in hits}
    if len(catalogues) > 1:
        raise ValueError("Cannot fuse different catalogues")
    groups = []
    for hits in (keyword, semantic):
        by_id = {}
        for rank, hit in enumerate(hits[:DEPTH], 1):
            if hit.rank != rank or hit.product_id in by_id or not math.isfinite(hit.score):
                raise ValueError("Invalid source ranking")
            by_id[hit.product_id] = hit
        groups.append(by_id)
    words, vectors = groups
    # A nearest neighbour always exists in a nonempty index. Suppress weak votes.
    vectors = {pid: h for pid, h in vectors.items() if h.score >= MIN_COSINE}
    combined = []
    for pid in words.keys() | vectors.keys():
        a, b = words.get(pid), vectors.get(pid)
        if a and b and a.name != b.name:
            raise ValueError("Product names differ between sources")
        score = sum(1.0 / (RRF_K + h.rank) for h in (a, b) if h is not None)
        combined.append((score, pid, a, b))
    combined.sort(key=lambda row: (-row[0], row[2].rank if row[2] else DEPTH + 1, row[1]))
    return [HybridHit((a or b).catalog_id, pid, (a or b).name, rank, score,
                      a.matched_terms if a else (), a.rank if a else None, b.rank if b else None)
            for rank, (score, pid, a, b) in enumerate(combined[:top_k], 1)]


class HybridIndex:
    """Both sources must describe the same ordered catalogue and metadata snapshot."""

    mode = "hybrid"
    fields = "name+semantic_text"

    def __init__(self, keyword: KeywordIndex, semantic: DenseIndex, *,
                 compact_hinglish: bool = COMPACT_HINGLISH):
        if keyword.fields != "name":
            raise ValueError("Use the name-only BM25 baseline for hybrid search")
        for key in ("catalog_id", "document_hash", "products_hash", "product_ids", "category_review"):
            if getattr(keyword, key) != getattr(semantic, key):
                raise ValueError(f"Hybrid catalogue mismatch for {key}")
        self.catalog_id = keyword.catalog_id
        self.document_hash = keyword.document_hash
        self.products_hash = keyword.products_hash
        self.product_ids = keyword.product_ids
        self.category_review = keyword.category_review
        self.keyword = keyword
        self.semantic = semantic
        self.compact_hinglish = compact_hinglish

    def __len__(self):
        return len(self.keyword)

    def search(self, catalog_id, query, top_k=10, *, eligible=None):
        if catalog_id != self.catalog_id:
            raise ValueError("Requested catalogue differs from loaded index")
        if type(top_k) is not int or not 1 <= top_k <= DEPTH:
            raise ValueError(f"Hybrid top_k must be an integer from 1 to {DEPTH}")
        keyword = self.keyword.search(catalog_id, query, DEPTH, eligible=eligible)
        embedding_query = compact_request(query) if self.compact_hinglish else query
        semantic = self.semantic.search(catalog_id, embedding_query, DEPTH, eligible=eligible)
        return fuse(keyword, semantic, top_k)
