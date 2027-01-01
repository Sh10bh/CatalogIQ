"""Shared text rules for catalogue documents and future queries."""
from html.parser import HTMLParser
import re
import unicodedata

from .product import Product


def clean_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


class _VisibleText(HTMLParser):
    """Extract plain text from descriptions, keeping inline words together."""
    blocks = {"p", "div", "br", "li", "tr", "td", "h1", "h2", "h3", "hr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"style", "script"}:
            self.hidden += 1
        elif tag in self.blocks:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"style", "script"}:
            self.hidden = max(0, self.hidden - 1)
        elif tag in self.blocks:
            self.parts.append(" ")

    def handle_data(self, text):
        if not self.hidden:
            self.parts.append(text)


def description_text(text: str) -> str:
    parser = _VisibleText()
    parser.feed(text)
    parser.close()
    return clean_text("".join(parser.parts))


# Keep compact measurements together without splitting arbitrary model identifiers.
_UNIT = re.compile(r"(?<![\w./-])(\d+(?:\.\d+)?)\s+(mm|cm|gsm|ml|kg|gm|gb|tb|inch|pcs?|pg)\b")


_INCH = re.compile(r"""(?<![\w./-])(\d+(?:\.\d+)?)\s*(?:"|''|′′)(?!\w)""")


def tokenize(text: str) -> list[str]:
    """Keep internal model punctuation, decimal points and Unicode combining marks."""
    value = _INCH.sub(r"\1inch", clean_text(text).casefold())
    value = _UNIT.sub(r"\1\2", value)
    tokens = []
    word = []
    for i, char in enumerate(value):
        next_char = value[i + 1:i + 2]
        if char.isalnum() or (word and unicodedata.category(char).startswith("M")):
            word.append(char)
        elif word and char in "./-*_'’" and next_char.isalnum():
            word.append(char)
        elif word and char == "+":
            word.append(char)
        elif word:
            tokens.append("".join(word))
            word = []
    if word:
        tokens.append("".join(word))
    return tokens


def build_document(product: Product, *, omit_category: bool = False) -> dict:
    """One document per product. Structured filters stay in the original snapshot."""
    fields = [("Product", product.name), ("Brand", product.brand)]
    if not omit_category:
        fields.extend([("Type", product.subcategory), ("Category", product.category)])
    fields.append(("Unit", product.unit))
    fields.extend(sorted(product.attributes.items()))
    fields.extend(("Tag", tag) for tag in product.tags)
    if product.description:
        fields.append(("Description", description_text(product.description)))

    name_tokens = tokenize(product.name)
    if not name_tokens:
        raise ValueError(f"Unsearchable product name for key {product.key}")
    parts, tokens, seen = [], [], set()
    for label, raw in fields:
        if not raw:
            continue
        value = clean_text(raw)
        terms = tokenize(value)
        if not terms or tuple(terms) in seen:
            continue
        seen.add(tuple(terms))
        tokens.extend(terms)
        parts.append(f"{clean_text(label)}: {value}")
    return {
        "catalog_id": product.catalog_id, "product_id": product.product_id,
        "display_name": product.name, "name_tokens": name_tokens,
        "keyword_tokens": tokens, "semantic_text": "\n".join(parts),
        "category_under_review": omit_category,
    }
