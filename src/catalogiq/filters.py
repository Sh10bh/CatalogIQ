"""Deterministic budget and stock phrases, plus catalogue-specific facets."""
import re
from decimal import Decimal
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .product import Currency, Product, Text
from .text import clean_text

Money = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]


class FilterError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    price_min: Money | None = None
    price_max: Money | None = None
    min_inclusive: bool = Field(default=True, strict=True)
    max_inclusive: bool = Field(default=True, strict=True)
    currency: Currency | None = None
    availability: bool | None = Field(default=None, strict=True)
    category: Text | None = None
    subcategory: Text | None = None
    brand: Text | None = None
    attributes: dict[Text, Text] = Field(default_factory=dict)

    @property
    def priced(self):
        return self.price_min is not None or self.price_max is not None

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        lo, hi = self.price_min, self.price_max
        if lo is not None and hi is not None:
            if lo > hi or (lo == hi and not (self.min_inclusive and self.max_inclusive)):
                raise ValueError("Empty or reversed price range")
        if (lo is None and not self.min_inclusive) or (hi is None and not self.max_inclusive):
            raise ValueError("Exclusive bounds need a price")
        if self.currency and not self.priced:
            raise ValueError("Specify currency with a price bound")
        if len({norm(k) for k in self.attributes}) != len(self.attributes):
            raise ValueError("Duplicate attribute keys after normalisation")
        return self


def norm(value: str) -> str:
    return clean_text(value).casefold()


# Comma grouping supports both 1,234,567 and 12,34,567.
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3}|\d+)(?:\.\d{1,2})?"
_AMOUNT = (r"(?:₹|\b(?:inr|rs)\b\.?)?\s*(" + _NUMBER +
           r")(?![\w,]|\.\d)(?:\s*(?:rupees?|inr|rs\.?|rupaye|rupay)\b)?")
_RANGE = re.compile(r"\b(?:between|from)\s*" + _AMOUNT + r"\s*(?:and|to|-)\s*" + _AMOUNT)
_HINDI_RANGE = re.compile(r"(?<![\w.,-])" + _AMOUNT + r"\s+se\s+" + _AMOUNT + r"\s+tak\b")
_BOUND = re.compile(
    r"(\b(?:under|below|less than|at most|up to|upto|over|above|more than|at least|"
    r"no more than|no less than)\b|<=|>=|<|>)\s*" + _AMOUNT
)
_SUFFIX = re.compile(r"(?<![\w.,-])" + _AMOUNT + r"\s+(ke andar|se kam|se zyada|tak)\b")
_UNPARSED = re.compile(
    r"[₹$€£<>≤≥]|\b(?:inr|rupees?|rupaye|rupay|usd|eur|gbp|under|below|between|above|"
    r"upto|up to|at least|at most|less than|more than|ke andar|se kam|se zyada|"
    r"budget|cheaper than|priced at)\b|\brs\.?\s*\d|\bover\s*[-+]?\d|\bfrom\s*\d+\s*to\b"
)
_STOCK = re.compile(r"\b(out[ -]of[ -]stock|in[ -]stock|available|unavailable)\b")
_UNITS = re.compile(r"\s*(?:mm|cm|kg|g|gm|grams?|kilograms?|meters?|metres?|litres?|liters?|gsm|gb|tb|mb|ml|inch|inches|pcs|pages?|pieces?|k|lakh|thousand)\b")


def parse_constraints(text: str, base: Filters, default_currency: str):
    """Intersect typed and textual constraints. Never silently loosen a bound."""
    values = base.model_dump()
    text = norm(text).replace("≤", "<=").replace("≥", ">=")
    text = re.sub(r"\b(?:rs\.?|inr)\s*(?=\d)", "₹", text)
    text = re.sub(r"\b(?:not available|not in stock)\b", "out of stock", text)
    if re.search(r"\b(?:not|except|excluding)\s+(?:under|over|above|below|out of stock)\b", text):
        raise FilterError("ambiguous_filter", "Use an explicit price or stock condition")

    if re.search(r"\bor\b", text) and (_UNPARSED.search(text) or _STOCK.search(text)):
        raise FilterError("ambiguous_filter", "Use a single range and stock condition")
    if re.search(r"\b(?:under|below|above|over)\s*(?:₹\s*)?\d[\d,.]*\s*[-–]\s*\d",text):
        raise FilterError("ambiguous_filter", "Use between X and Y for ranges")

    def add_bound(side, amount, inclusive, currency):
        if values["currency"] not in (None, currency):
            raise FilterError("currency_conflict", "Use one currency per search")
        values["currency"] = currency
        key = "price_" + side
        old, new = values[key], Decimal(amount.replace(",", ""))
        if old is None or (new > old if side == "min" else new < old):
            values[key] = new
            values[side + "_inclusive"] = inclusive
        elif old == new:
            values[side + "_inclusive"] &= inclusive

    def budget(m):
        if _UNITS.match(m.string[m.end():]):
            raise FilterError("unsupported_unit", "Use a price amount without a measurement or multiplier")
        currency = "INR" if re.search(r"₹|\binr\b|rupee|rupay|ke andar|se kam|se zyada|tak\b",m[0]) else default_currency
        if m.re in (_RANGE, _HINDI_RANGE):
            add_bound("min", m[1], True, currency)
            add_bound("max", m[2], True, currency)
        else:
            op, number = (m[2], m[1]) if m.re is _SUFFIX else (m[1], m[2])
            lower = op in {"above","over","more than","at least","no less than",">",">=","se zyada"}
            inclusive = op in {"at most","up to","upto","at least","no more than","no less than","<=",">=","tak"}
            add_bound("min" if lower else "max", number, inclusive, currency)
        return " "

    def stock(m):
        enabled = m[0] in {"in stock", "in-stock", "available"}
        if values["availability"] not in (None, enabled):
            raise FilterError("stock_conflict", "Conflicting stock conditions")
        values["availability"] = enabled
        return " "

    for pattern in (_RANGE, _HINDI_RANGE, _BOUND, _SUFFIX):
        text = pattern.sub(budget, text)
    if _UNPARSED.search(text):
        raise FilterError("unsupported_price", "Use a supported price comparison or range")
    text = _STOCK.sub(stock, text)
    if base.priced and not values["currency"]:
        values["currency"] = default_currency
    return clean_text(text), Filters.model_validate(values)


def product_facets(product: Product, reviewed: bool):
    facts = {}
    if not reviewed:
        if product.category:
            facts["category"] = norm(product.category)
        if product.subcategory:
            facts["subcategory"] = norm(product.subcategory)
    if product.brand:
        facts["brand"] = norm(product.brand)
    for key, value in product.attributes.items():
        facts["attributes." + norm(key)] = norm(value)
    return facts


def required_facets(filters):
    result = {"attributes." + norm(k): norm(v) for k, v in filters.attributes.items()}
    for key in ("category", "subcategory", "brand"):
        if value := getattr(filters, key):
            result[key] = norm(value)
    return result


class Facets:
    """Learn exact values from one catalogue. Leave ambiguous bare terms as keywords."""

    def __init__(self, products, reviewed):
        self.by_id = {p.product_id: product_facets(p, p.product_id in reviewed) for p in products}
        self.fields = set()
        self.vocab = {}
        for facts in self.by_id.values():
            for field, value in facts.items():
                self.fields.add(field)
                # Preserve numeric codes and short size tokens as ordinary keywords.
                if len(value) >= 3 and not any(c.isdigit() for c in value):
                    self.vocab.setdefault(value, set()).add(field)
        self.phrases = sorted((v for v, keys in self.vocab.items() if len(keys) == 1),
                              key=lambda v: (-len(v), v))

    def extract(self, text, base):
        facts = required_facets(base)
        def add(field, value):
            if field in facts and facts[field] != value:
                raise FilterError("facet_conflict", f"Choose a single {field}")
            facts[field] = value

        def explicit(match):
            field = match[1]
            if field not in {"category", "subcategory", "brand"}:
                field = "attributes." + field
            add(field, match[2] or match[3])
            return " "

        text = re.sub(r'(?<!\w)([\w-]+):\s*(?:"([^"]+)"|([^\s"]+))', explicit, text)
        if ":" in text:
            raise FilterError("ambiguous_filter", "Use field:value or quote multiword values")
        for phrase in self.phrases:
            if phrase not in text:
                continue
            pattern = r"(?<![\w-])" + re.escape(phrase) + r"(?![\w-])"
            if not re.search(pattern, text):
                continue
            field = next(iter(self.vocab[phrase]))
            add(field, phrase)
            prefix = re.escape(field.removeprefix("attributes."))
            text = re.sub(r"(?:(?<!\w)" + prefix + r"\s+)?" + pattern, " ", text)
        for field in facts:
            if field not in self.fields:
                raise FilterError("facet_unavailable", f"No verified values for {field}")
        return clean_text(text), facts


def price_matches(product: Product, filters: Filters) -> bool:
    if not filters.priced:
        return True
    price = product.price
    if price is None or product.currency != filters.currency:
        return False
    lo, hi = filters.price_min, filters.price_max
    if lo is not None and (price < lo or (price == lo and not filters.min_inclusive)):
        return False
    if hi is not None and (price > hi or (price == hi and not filters.max_inclusive)):
        return False
    return True
