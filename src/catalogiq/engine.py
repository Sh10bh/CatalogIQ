"""Single-catalogue search with typed filters and deterministic natural-language rules."""
from dataclasses import dataclass
from decimal import Decimal
import hashlib
from pathlib import Path
import re

from .filters import Facets, FilterError, Filters, parse_constraints, price_matches
from .product import Product
from .retrieval.bm25 import KeywordIndex
from .retrieval.semantic import DenseIndex
from .retrieval.hybrid import HybridHit, HybridIndex
from .text import clean_text

_GENERIC = re.compile(
    r"\b(?:please|show|provide|find|me|all|any|products?|items?|priced|only|in|"
    r"with|from|by|and|the|for|of|chahiye|dikhao)\b"
)


@dataclass(frozen=True)
class Result:
    catalog_id: str
    product_id: str
    name: str
    rank: int
    price: Decimal | None
    currency: str | None
    availability: bool | None
    category: str | None
    subcategory: str | None
    brand: str | None
    attributes: dict[str, str]
    score: float | None
    matched_terms: tuple[str, ...]


@dataclass(frozen=True)
class HybridResult(Result):
    bm25_rank: int | None
    semantic_rank: int | None


@dataclass(frozen=True)
class Response:
    catalog_id: str
    mode: str
    fields: str
    keywords: str
    filters: dict
    results: list[Result]


class SearchEngine:
    def __init__(self, index: KeywordIndex | DenseIndex | HybridIndex, snapshot: Path | None = None, *, currency="INR"):
        self.index = index
        self.catalog_id = index.catalog_id
        self.currency = currency
        self.products = {}
        if snapshot is not None:
            data = (snapshot / "products.jsonl").read_bytes()
            if hashlib.sha256(data).hexdigest() != index.products_hash:
                raise ValueError("Snapshot and prepared index do not match")
            for line in data.splitlines():
                p = Product.model_validate_json(line)
                if p.catalog_id != self.catalog_id or p.product_id in self.products:
                    raise ValueError("Invalid or duplicate catalogue key")
                self.products[p.product_id] = p
            if self.products.keys() != index.product_ids:
                raise ValueError("Product IDs differ from the prepared index")
        self.facets = Facets(self.products.values(), index.category_review)
        self.currencies = {p.currency for p in self.products.values() if p.price is not None}
        self.has_stock = any(p.availability is not None for p in self.products.values())

    def search(self, catalog_id: str, query: str, top_k=10, filters: Filters | None = None):
        if catalog_id != self.catalog_id:
            raise ValueError("Requested catalogue differs from loaded index")
        if type(top_k) is not int or top_k < 1:
            raise ValueError("top_k must be a positive integer")
        if not isinstance(query, str):
            raise ValueError("Expected a text query")
        text, f = parse_constraints(query, filters or Filters(), self.currency)
        if f.priced and f.currency not in self.currencies:
            raise FilterError("price_filter_unavailable", f"Price data unavailable for {f.currency}")
        if f.availability is not None and not self.has_stock:
            raise FilterError("stock_filter_unavailable", "Stock data unavailable")
        text, facts = self.facets.extract(text, f)
        applied = f.model_dump(exclude_none=True, exclude={"attributes","category","subcategory","brand"})
        if f.price_min is None:
            applied.pop("min_inclusive")
        if f.price_max is None:
            applied.pop("max_inclusive")
        applied.update(facts)
        if applied:
            text = clean_text(_GENERIC.sub(" ", text)).strip(" ,.;!?")
        if not applied and not text:
            raise ValueError("Enter keywords or a filter")

        eligible = None
        if applied:
            eligible = {
                pid for pid, p in self.products.items()
                if price_matches(p, f)
                and (f.availability is None or f.availability is p.availability)
                and all(self.facets.by_id[pid].get(k) == v for k, v in facts.items())
            }

        def result(pid, name, rank, hit=None):
            item = self.products.get(pid)
            trusted = item is not None and pid not in self.index.category_review
            values = (catalog_id, pid, name, rank, item.price if item else None,
                          item.currency if item else None, item.availability if item else None,
                          item.category if trusted else None, item.subcategory if trusted else None,
                          item.brand if item else None, item.attributes if item else {},
                          hit.score if hit else None, hit.matched_terms if hit else ())
            if isinstance(hit, HybridHit):
                return HybridResult(*values, hit.bm25_rank, hit.semantic_rank)
            return Result(*values)

        if text:
            hits = self.index.search(catalog_id, text, top_k, eligible=eligible)
            results = [result(h.product_id, h.name, h.rank, h) for h in hits]
            mode = self.index.mode
        else:
            candidates = [self.products[pid] for pid in eligible]
            if f.priced:
                candidates.sort(key=lambda p: (p.price, p.product_id))
            else:
                candidates.sort(key=lambda p: p.product_id)
            results = [result(p.product_id, p.name, rank)
                       for rank, p in enumerate(candidates[:top_k], 1)]
            mode = "browse"
        return Response(catalog_id, mode, self.index.fields, text, applied, results)
