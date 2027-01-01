from decimal import Decimal

import pytest
from pydantic import ValidationError

from catalogiq.product import Product, check_unique_keys


def make_product(**changes):
    fields = {"catalog_id": "paper", "product_id": "001", "name": "A4 pad"}
    return Product.model_validate(fields | changes)


def test_minimal_product_preserves_unknowns_and_leading_zeros():
    item = make_product()
    assert item.key == ("paper", "001")
    assert item.price is None and item.currency is None
    assert item.availability is None


def test_same_id_in_different_catalogues():
    check_unique_keys([make_product(), make_product(catalog_id="lamps")])


def test_reject_duplicate_even_if_display_name_changes():
    with pytest.raises(ValueError, match="records 1 and 2"):
        check_unique_keys([make_product(), make_product(product_id=" 001 ", name="New")])


@pytest.mark.parametrize("changes", [
    {"name": "  "}, {"catalog_id": ""}, {"product_id": 1}, {"product_id": " "},
    {"price": "400"}, {"currency": "INR"}, {"currency": "inr", "price": "400"},
    {"price": "-0.01", "currency": "INR"}, {"price": "NaN", "currency": "INR"},
    {"price": "Infinity", "currency": "INR"}, {"availability": "false"},
    {"store_specific_column": "map this in the adapter"},
])
def test_reject_invalid_fields(changes):
    with pytest.raises(ValidationError):
        make_product(**changes)


def test_zero_and_false_are_explicit_values():
    item = make_product(price="0.00", currency="INR", availability=False)
    assert item.price == Decimal("0.00") and item.availability is False


def test_price_survives_round_trip():
    item = make_product(price="499.99", currency="INR")
    assert Product.model_validate_json(item.model_dump_json()).price == Decimal("499.99")
