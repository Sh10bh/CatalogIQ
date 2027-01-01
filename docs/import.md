# Offline import | Build notes

Status is local and tested. The source store remains unchanged. No records were indexed or published.

## Inputs

The command accepts a catalogue ID from the caller. The storefront adapter maps a JSON array with sku and title. The sample also exercises optional department, type, maker, summary, specs, in_stock and offer fields. A missing price remains unknown.

The Supabase adapter expects a specific offline export layout. The filename alone is insufficient. Required fields are source_rows, product_id, name, slug, parent_category, assigned_category, description, price, is_active and stock_qty. Keep IDs as strings. The adapter treats empty fields and the literal null as missing. Store raw input separately for traceability.

For a local import, place the complete export at data/raw/catalogue.csv and a pending review list at data/raw/holds.csv. The latter needs a unique slug column. The example assumes Windows PowerShell.

```powershell
.\.venv\Scripts\python.exe -m catalogiq.ingest supabase data/raw/catalogue.csv --catalog example_store --review data/raw/holds.csv --out data/store-v1
```

The review list is an explicit set of pending holds. Without --review there are no holds. An edited decisions column by itself does not change this set. The input and review digests identify the exact versions used. An unknown review slug, a conflicting product key, an unexpected row count or an invalid record stops the entire import before publishing a new folder.

## Output files

| File | Purpose |
|---|---|
| products.jsonl | Canonical offline candidates, one JSON object per line |
| held.jsonl | Pending records retained separately in the same format |
| audit.jsonl | Original record position (one-based after the header), composite key and flags |
| summary.json | Counts, adapter type, catalogue ID and file fingerprints |

The input CSV adapter ignores all commercial values in unverified exports, including test stock. The adapter omits TEMP-TEST placeholder descriptions. The fallback pair Uncategorised / Other becomes unknown. No claim is made about current stock or sale eligibility. A later feed with real prices needs a verified currency and availability policy before those fields can be imported.

The installer uses synthetic examples. The project archive excludes store exports, private outputs, and local virtual environments. Keep any private results outside the repository or in the ignored data directory. Reuse the snapshots offline only.

## Later review

Trace one record through adapters.py, product.py and ingest.py. Compare the meaning of a zero price with a missing one, then inspect how the incomplete-export test works. No teaching checkpoint is required during the build.
