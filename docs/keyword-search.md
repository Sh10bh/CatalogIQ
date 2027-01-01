# BM25 keyword search | Day 4 baseline

These are historical notes. See [Day 5](filters.md) for the current launcher, input formats and filters.

## Run locally

Extract the project into a fresh folder. Run Start-CatalogIQ.cmd first to install rank-bm25 and the other dependencies. After setup succeeds, open Search-CatalogIQ.cmd. Choose one of the two demo catalogues or a prepared offline catalogue. Enter a query, then press Enter at the empty prompt to quit. The offline index is built in memory from the prepared documents on each launch. It stays loaded between queries.


Single-query examples on Windows

```powershell
.\.venv\Scripts\python.exe -m catalogiq.search --demo --query "desk lamp" --top-k 3
.\.venv\Scripts\python.exe -m catalogiq.search --index data/search-v1 --query "drawing pencil"
.\.venv\Scripts\python.exe -m catalogiq.search --index data/search-v1 --fields enriched --query "blue notebook"
```

On Linux or macOS substitute .venv/bin/python for the executable. A single-query run prints JSON with product keys, ranks, raw BM25 scores and matched terms. A score is not a probability.

## Method and constraints

- Validate the manifest, checksum, row count, catalogue identity and unique product IDs before loading.
- Reuse the text preparation tokenizer. Count each distinct known query term once. Require at least one matching term, remove zero-score documents and break ties by product ID as text.
- The default mode uses product names. Enriched mode uses the extra search fields prepared in the previous step. The choice is provisional.
- Use rank-bm25 0.2.2 with k1 = 1.5 and b = 0.75. Override the IDF calculation with log(1 + (N − df + 0.5) / (df + 0.5)). This keeps terms with exactly half-corpus coverage useful and allows a one-product demo to return a hit. A numerical regression test checks the formula. Retest the override before changing the package version.
- Each process loads one catalogue. This local check prevents accidental mixing and does not provide authentication. Scoring scans the documents for each known term. Measure again on any larger dataset or new host.
- The current CLI also accepts budget, stock and category filters. No fuzzy spelling, translation, embeddings or automatic synonym expansion is enabled.

## Development experiment

Run from the project root with your own development queries. Select a fresh output filename.

```powershell
.\.venv\Scripts\python.exe -m catalogiq.benchmark data/search-v1 data/pilot-v1/dev.jsonl --out data/repeat.json
```

For each mode the benchmark records top-ten results, then repeats each query ten times, interleaving the two modes in a seeded shuffled order. Repeated rankings must match. The reported median and nearest-rank P95 include tokenization, scoring and result construction in a single local process. They exclude index construction, CLI startup, HTTP, network and concurrency. Build time is listed separately in the JSON. Only development rows are accepted.


## Notes for the final walkthrough

Trace how a weak partial match gets a high score when another term is misspelled. Inspect matched_terms for a query with mixed English and Hindi. Explain why hitting a capacity token alone does not demonstrate language understanding. Check how the same scores behave if the corpus changes.
