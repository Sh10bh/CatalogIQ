# Day 1 | How a product gets its identity

Imagine a stationery shop selling product 001 and an electronics shop selling product 001. A lookup keyed only by 001 could overwrite a different shop’s product. CatalogIQ carries both pieces of information together.

## The first code to understand

```python
@property
def key(self) -> tuple[str, str]:
    return self.catalog_id, self.product_id
```

- `@property` lets callers read `product.key`. The value is derived from existing fields.
- `self` refers to one validated product. The return annotation describes a pair of strings.
- The comma in the return expression constructs a tuple. The sample keys include `("demo_stationery", "001")` and `("demo_electronics", "001")`. Python can use each tuple as a distinct dictionary key.

A shop's database may use an integer. A future adapter will deliberately convert it to a string. An ID already supplied as "001" should never pass through an integer conversion because that loses the leading zeros. Outer whitespace is trimmed from IDs. Text meant for display retains its original case.

## Trace a record

1. `python -m catalogiq` runs the package's __main__.py. The path argument selects the input file. No store path is hardcoded.
2. `TypeAdapter(list[Product])` tells Pydantic to read a JSON array and validate each entry. The validator loads a small batch into memory. Streaming can wait until a measured need arises.
3. The three required fields are catalog_id, product_id and name. Pydantic rejects blank fields. Unknown external field names must be handled explicitly by a store adapter.
4. A price travels with its currency. The after-validator compares the two missing-value checks. When exactly one is missing, the inequality is true and validation fails. Currency currently checks the three-letter uppercase format only. Send prices as decimal strings such as "499.99" to preserve decimal precision.
5. A missing availability value stays unknown. A JSON boolean false explicitly indicates unavailability. A CSV string "false" must be decoded deliberately in the adapter.
6. `check_unique_keys` walks the batch once and records the first position of every key. Duplicate keys in the same catalogue fail the batch. With ordinary dictionary lookups, this takes expected O(n) time and O(n) additional space.
7. The CLI prints totals only after successful validation. It never writes to the source. URL fields currently check for nonblank text only. Validate routes before rendering links in a future integration.

## Your first experiment

Copy examples/sample.json to a file named practice.json in the project root. Leave the original example untouched. In the second product, change only catalog_id to demo_stationery. Predict the result, then rerun the same validator command with practice.json in place of examples/sample.json.

Restore the second product's original catalogue. Give the third product a price of "0.00" and currency INR. Predict how the totals change and run it again. This shows why testing `price is not None` matters.

## Why these tools

- Python 3.12 matches the environment in which this milestone was tested.
- A virtual environment keeps local package versions separate. Direct invocation of its interpreter works without shell activation.
- `pip install -e ".[dev]"` installs the project in editable mode with the test extra. Changes to Python source are immediately available. Setuptools builds the package from src.
- Pydantic v2 validates external values at runtime. A type annotation alone would not check incoming JSON.
- Pytest runs the same checks after each change. No search libraries or model downloads are needed yet.

## Interview checkpoint

1. Why can two products be valid in isolation but fail when imported together?
2. What could go wrong if an importer turns every missing price into zero?
3. A shop changes a product name and slug. Which information would you need before deciding that it is still the same product?

Revision log is empty until an answer has been assessed.
