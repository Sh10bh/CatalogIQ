"""Common validation for the prepared corpus used by all retrieval modes."""
import hashlib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..product import Identifier, Text


class Manifest(BaseModel):
    format_version: Literal[1]
    scope: Literal["offline"]
    catalog_id: Identifier
    documents: int = Field(strict=True, gt=0)
    documents_sha256: str
    products_sha256: str


class Document(BaseModel):
    model_config = ConfigDict(frozen=True)
    catalog_id: Identifier
    product_id: Identifier
    display_name: Text
    semantic_text: Text
    category_under_review: bool
    name_tokens: list[Text] = Field(min_length=1)
    keyword_tokens: list[Text] = Field(min_length=1)


def read_corpus(directory: Path) -> tuple[Manifest, list[Document]]:
    manifest = Manifest.model_validate_json((directory / "manifest.json").read_bytes())
    raw = (directory / "documents.jsonl").read_bytes()
    if hashlib.sha256(raw).hexdigest() != manifest.documents_sha256:
        raise ValueError("Document checksum differs from manifest")
    docs = [Document.model_validate_json(line) for line in raw.splitlines()]
    if len(docs) != manifest.documents:
        raise ValueError("Document count differs from manifest")
    if any(d.catalog_id != manifest.catalog_id for d in docs):
        raise ValueError("Mixed catalogues in prepared corpus")
    if len({d.product_id for d in docs}) != len(docs):
        raise ValueError("Duplicate product ID in prepared corpus")
    return manifest, docs
