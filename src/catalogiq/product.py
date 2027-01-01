"""Canonical records after a store adapter has mapped the external fields."""
from decimal import Decimal
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(strict=True, min_length=1, pattern=r"\S")]
Identifier = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1)]
Currency = Annotated[str, StringConstraints(strict=True, pattern=r"^[A-Z]{3}$")]


class Product(BaseModel):
    """A product in a catalogue. Omitted optional values remain unknown."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    catalog_id: Identifier
    product_id: Identifier
    name: Text
    source_name: Text | None = None
    slug: Text | None = None
    category: Text | None = None
    subcategory: Text | None = None
    brand: Text | None = None
    description: Text | None = None
    unit: Text | None = None
    price: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    currency: Currency | None = None
    availability: bool | None = Field(default=None, strict=True)
    attributes: dict[Text, Text] = Field(default_factory=dict)
    tags: tuple[Text, ...] = ()
    product_url: Text | None = None
    image_url: Text | None = None

    @model_validator(mode="after")
    def require_price_pair(self) -> Self:
        if (self.price is None) != (self.currency is None):
            raise ValueError("Provide both price and currency or omit both")
        return self

    @property
    def key(self) -> tuple[str, str]:
        return self.catalog_id, self.product_id


def check_unique_keys(products: list[Product]) -> None:
    """Find duplicate records before a dictionary or database can overwrite one."""
    first_seen = {}
    for position, product in enumerate(products, start=1):
        if product.key in first_seen:
            first = first_seen[product.key]
            raise ValueError(f"Duplicate product key at records {first} and {position}")
        first_seen[product.key] = position
