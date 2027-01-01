# Preparing text for retrieval

The preparation command reads an offline import snapshot. It checks the counts, the catalogue, unique keys and the per-record audit before writing into a fresh folder. A held record with the same count but the wrong identity fails the check. Every eligible row produces one document. The source is left unchanged.

## Run after importing the synthetic example

```powershell
.\.venv\Scripts\python.exe -m catalogiq.prepare data/demo-v1 --out data/demo-search
```

On Linux or macOS replace the executable with `.venv/bin/python`. The CLI checks the complete snapshot including the audit and holds. It does not accept a raw CSV directly.

For a local CSV import, use your matching snapshot under the ignored data folder. Use a new output directory for each run.

```powershell
.\.venv\Scripts\python.exe -m catalogiq.prepare data/store-v1 --out data/repeat --category-review data/category_review.csv
```

The optional category review CSV contains catalog_id and product_id. These products remain in the search corpus. Their pending category labels are omitted from both text views. The original category metadata remains in the import. Do not silently use those labels as trusted filters.

## Outputs

| Field | Role |
|---|---|
| catalog_id and product_id | Identity shared with the imported record |
| display_name | Unmodified source display name |
| name_tokens | Baseline for name-only retrieval |
| keyword_tokens | Name, brand, eligible taxonomy, unit, attribute values, tags and description when present |
| semantic_text | Labelled text with visible description content and attribute names |
| category_under_review | Whether an external review entry suppressed the category |

documents.jsonl contains one object per line. manifest.json stores record counts and fingerprints for the eligible input, optional review list and output. The pipeline does not repeat source_name or slug, add descriptions, translate words, or embed price or stock fields. Price-like text already in a title remains part of the original name.

The tokenizer applies Unicode NFKC, normalises whitespace and case, keeps combining marks, and preserves common internal punctuation in identifiers, decimals and dimensions. A short explicit list of measurements joins 180 GSM and 180GSM. Common inch symbols after numbers become inch. These are testable rules, not guaranteed interpretations of every model number. Punctuation-only names stop the run instead of disappearing silently. Names and keys are never deduplicated by token similarity. The description parser extracts text for retrieval only. It is not an HTML renderer.

## Pilot evaluation protocol


Keep development and held-out queries separate. Suggestions are starting points, not a gold standard. After ranking methods are fixed, pool the top ten per method, add missing candidate IDs, remove repeats, randomise the pool and hide method information before judging. Grade 0 for irrelevant, 1 for partially helpful and 2 for directly useful. Leave unreviewed grades blank. Keep unjudged items distinct from known negatives. Record the limits of pooled recall. Price boundaries require separate synthetic cases.

## Build notes for later review

Track how an input name becomes both a display value and a list of terms. Compare a product whose category was withheld with one whose category was accepted. Inspect how two records can share all search terms without sharing an ID. These notes are for the post-build walkthrough.
