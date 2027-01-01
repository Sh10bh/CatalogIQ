# Local filters | Day 5

Start with a fresh copy and run Start-CatalogIQ.cmd. Then run Search-CatalogIQ.cmd and choose 1 for electronics or 2 for stationery. Option 3 appears if the private data folder is installed. All commercial examples below are synthetic.

## Verified examples

| Catalogue | Query | Expected result |
|---|---|---|
| Electronics | products under 500 rupees | USB reading lamp at INR 499.99 |
| Electronics | up to ₹500 | The reading lamp and the INR 500 desk lamp |
| Electronics | Electronics below ₹1,000 | Three products with known prices |
| Electronics | out of stock | Portable lamp |
| Stationery | notebooks between ₹100 and ₹300 | Three notebooks, priced at INR 100, 225 and 300 |
| Stationery | 100 se 300 tak notebooks | The same three products |
| Stationery | Paperpine blue notebooks in stock | A4 ruled notebook |
| Stationery | size:A4 notebooks | Two A4 notebooks |
| Stationery | notebooks colour:green | Empty result |

## Terminal commands

Run from the project root. On Linux or macOS use .venv/bin/python instead of the Windows executable.

```powershell
.\.venv\Scripts\python.exe -m catalogiq.search --demo --query "products under 500 rupees"
.\.venv\Scripts\python.exe -m catalogiq.search --stationery --query "100 se 300 tak notebooks"
.\.venv\Scripts\python.exe -m catalogiq.search --index data/search-v1 --snapshot data/store-v1 --query "Notebooks" --top-k 3
```

A local snapshot and prepared index can be reused. The two folders must match. When using --index alone, only keyword retrieval is available. Specify --snapshot for all metadata-based searches. The CLI accepts a --filters JSON object and supports interactive use if --query is omitted.

## Typed filter interface

```python
from catalogiq.filters import Filters
from catalogiq.search import demo_engine

engine = demo_engine(store="stationery")
response = engine.search(
    "demo_stationery",
    "notebooks under 300",
    top_k=5,
    filters=Filters(availability=True, attributes={"size": "A4"}),
)
assert [hit.product_id for hit in response.results] == ["001", "004"]
```

Use the typed fields when a filter must be unambiguous. Supported inputs are price_min, price_max, min_inclusive, max_inclusive, currency, category, subcategory, brand, availability and attributes. Price bounds are inclusive by default in typed filters. Parsed and typed bounds intersect. A currency must be paired with a price condition. Monetary comparisons use decimals. The default currency is INR for these demos. The Python engine allows a different default. No currency conversion is performed.

## Matching rules

- Under, below, less than, se kam and ke andar are strict upper bounds. Up to, at most and tak include the maximum. Above, over and se zyada exclude the lower bound. At least includes it. Between X and Y, from X to Y and X se Y tak include both endpoints.
- Exact catalogue labels, makers and attribute values can become constraints. Bare numeric or very short values remain keywords. Explicit field:value syntax supports brand, category, subcategory and attribute names. Quote multiword values, for example category:"Office Supplies". Use an explicit field if a term can mean more than one thing.
- Metadata matching ignores case and normalises whitespace. A price constraint rejects missing prices or other currencies. A stock constraint rejects unknown availability. Without a stock constraint, the offline search includes out-of-stock products. Review flags suppress doubtful category metadata without hiding names.
- Unknown values for a supported field can return an empty list. A missing capability raises a named error. Unsupported price expressions, contradictory filters and conflicting currencies are rejected for the supported grammar. Arbitrary language, complex negation, alternatives and inferred brands are outside this release. Unrecognised free text can remain a keyword. Review the returned filters and keywords.
- A filter-only request uses price ascending with product ID as a tie-breaker when a budget is present. Otherwise browse order is the product ID as a string. Browse results have no relevance score. Remaining keywords use BM25 within the eligible set before the requested result limit. BM25 accepts partial matches, so a result can meet the price condition yet match only part of the requested phrase.

## Reproduction and limitations

The full test suite includes a matrix of 120 synthetic cases across two catalogues, ten price boundaries, two comparison operators and three stock states. It checks exact ordered product IDs. Separate tests cover bounds, missing values, IDs shared across stores and invalid metadata pairings. A passing test suite does not establish real-world relevance.
