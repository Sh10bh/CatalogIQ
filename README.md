# CatalogIQ

**Product search with hard filters and explainable rankings**

[Live playground](https://catalogiq-demo.onrender.com/) · [API docs](https://catalogiq-demo.onrender.com/docs) · [30-second demo](CatalogIQ-demo.gif) · [Release v0.2.0](https://github.com/Sh10bh/CatalogIQ/releases/tag/v0.2.0)

A shopper asks for **pencils for sketching under ₹500**. The catalogue calls them *Drawing pencils*. CatalogIQ recognises the product type and budget, then uses the remaining word *sketching* to rank eligible products. The result explains which search method found it.

The public demo uses **12 synthetic products** across two independent catalogues. It can take a moment to wake up on Render’s free plan. The offline study below used a separate private catalogue.

## Try two searches

| Catalogue | Action | What to look for |
|---|---|---|
| Stationery | Select **Pencils for sketching under ₹500**. Switch from Keyword to Semantic to Hybrid. | Keyword finds no match for *sketching*. Semantic and Hybrid find Drawing pencils at ₹499.99. Hybrid shows the semantic rank. |
| Electronics | Compare **Products under ₹500** with **Products up to ₹500**. | Both include the ₹499.99 reading lamp. Only the inclusive query adds the ₹500 desk lamp. A product without a price cannot pass either budget. |

<details>
<summary>Watch the 30-second walkthrough</summary>

![Switching search methods for drawing pencils, then comparing strict and inclusive prices on lamps](CatalogIQ-demo.gif)

</details>

## How a search works

```mermaid
flowchart TD
  A["FastAPI request"] --> B["Select catalogue and parse constraints"]
  B --> C["Eligible product IDs"]
  C --> D{"Keywords left?"}
  D -->|No| E["Browse by price or ID"]
  D -->|Yes| F["BM25 on names"]
  D -->|Yes| G["MiniLM and FAISS"]
  F -->|Hybrid| H["Reciprocal rank fusion"]
  G -->|Hybrid| H
  E --> I["Results and applied filters"]
  F -->|Keyword only| I
  G -->|Semantic only| I
  H --> I
```

- **Import.** Adapters map different schemas to a validated [Product](src/catalogiq/product.py). The key is `(catalog_id, product_id)`. Two stores can both own SKU `001`.
- **Index.** The [image build](src/catalogiq/demo_assets.py) prepares a snapshot and a separate FAISS index for each catalogue. Startup checks the model, row mappings and file hashes. One CPU encoder serves both stores.
- **Filter.** The [engine](src/catalogiq/engine.py) applies price, availability, brand, category and attribute constraints before selecting the top results. The exact vector search computes all scores, so an ineligible neighbour cannot displace an eligible one.
- **Rank.** [Hybrid](src/catalogiq/retrieval/hybrid.py) considers up to 50 hits per source. Each vote adds `1 / (60 + rank)`. A semantic result needs cosine similarity of at least 0.35 to vote in Hybrid. This threshold does not apply to standalone Semantic mode.

## Offline evaluation

We froze the ranking configuration before evaluating **20 held-out queries** against **4,475 products** in one catalogue. One AI reviewer graded 391 shuffled query–product pairs with source and rank hidden. The reviewer had seen catalogue names. These are provisional results without independent human labels.

| Retrieval method | Strong match at #1 | Strong match in top 5 | MRR@10 ↑ | nDCG@10 ↑ | Local p95 ↓ |
|---|---:|---:|---:|---:|---:|
| Keyword · BM25 | 11/20 | 12/20 | 0.575 | 0.520 | **4.031 ms** |
| Semantic · MiniLM + FAISS | 11/20 | **17/20** | 0.645 | **0.642** | 11.277 ms |
| Hybrid · RRF | **12/20** | 14/20 | **0.658** | 0.619 | 15.027 ms |

**Which method would I choose?** Hybrid put a strong result first on one more query than either alternative. Semantic surfaced a strong result in the top five on three more queries than Hybrid. BM25 was fastest. The playground opens in Hybrid to show the rank contributions. The API keeps BM25 as its default for existing clients.

<details>
<summary>Scoring, latency and limitations</summary>

- The three top-ten lists contributed 314 distinct query–product pairs. Additional candidates expanded the pool to 391. Grades were strong (97), partial (74) or irrelevant (220). MRR@10 averages the reciprocal rank of the first strong match, with zero for a miss. nDCG@10 rewards relevant results near the top using gains of 0, 1 and 3 and the best known ordering in the pool.
- Local p95 covers 200 warm retrievals per method, one request at a time on Linux with an AMD EPYC 7763 CPU. It includes encoding and fusion where applicable. HTTP, parsing, rendering, network latency and host startup are excluded.
- All three methods missed a typo and a Romanised Hindi request. The English encoder and limited Hinglish rules leave language gaps. A small, single-catalogue study cannot establish performance on other stores.
- The catalogue and individual judgments are private. The [evaluation code](src/catalogiq/pilot.py) and [scorer](src/catalogiq/score_pilot.py) are public. Exact reproduction requires the private inputs. Future ranking changes need fresh held-out queries and independent reviewers.
- This is a read-only demonstration with static indexes. Adding a source requires mapping its fields and rebuilding its index. A production integration would also need access controls and a refresh policy. The exact vector scan grows linearly with catalogue size.

</details>

## Run a search

```bash
curl -X POST https://catalogiq-demo.onrender.com/api/v1/search \
  -H 'Content-Type: application/json' \
  -d '{"catalog_id":"demo_stationery","query":"Pencils for sketching under 500","search_mode":"hybrid","top_k":3}'
```

Expect one result with product ID `005`, price `"499.99"` and semantic rank 1. Inspect the same request and response in the playground. See the [API contract](docs/api.md) and [filter rules](docs/filters.md).

## Run locally

For all three methods, install Docker Compose and run `docker compose up --build`. Open [localhost:8000](http://127.0.0.1:8000). The first build downloads a pinned English MiniLM model. Stop with Ctrl+C and run `docker compose down`. For a lightweight keyword-only server use the Python setup below.

**Release checks** · [274 passing tests and Docker restart](https://github.com/Sh10bh/CatalogIQ/actions/runs/53275447848) · [Hosted API verification](https://github.com/Sh10bh/CatalogIQ/actions/runs/53345647154) · [Deployment and rollback](docs/deployment.md)

## Automatic setup

On Windows, clone the repository or extract the whole ZIP to a writable folder. With Python 3.12 installed, double-click **Start-CatalogIQ.cmd**. It runs bootstrap.py, which prepares a project-local .venv, installs the editable package and its test dependencies, checks them, validates the sample and runs Pytest. Internet access is needed to download packages. Once the checks pass, the launcher opens the folder in VS Code if its code command is available. The terminal stays open so you can read the result.

On macOS or Linux use `python3.12 bootstrap.py` from the project folder. Re-running the setup reuses the environment. Setup does not require database credentials, upload project data or publish to GitHub.

## Try the API

After setup on Windows, double-click **Start-API.cmd**. The browser opens the [search playground](http://127.0.0.1:8000/). For the [interactive API docs](http://127.0.0.1:8000/docs), expand **POST /api/v1/search**, choose **Strict budget**, then click **Try it out** and **Execute**. Expect one USB reading lamp priced at ₹499.99.

With Docker Compose, run `docker compose up --build` in this folder. Open the same playground link. See the [API guide](docs/api.md) for manual startup, request examples, limits and live client checks. The API only serves sample products.

## Try local search

After setup, open **Search-CatalogIQ.cmd**. Select a demo and type a query.

| Option | Catalogue | Try |
|---|---|---|
| 1 | Synthetic electronics | products under 500 rupees |
| 2 | Synthetic stationery | Paperpine blue notebooks in stock |
| 3 | Optional private snapshot | A product name from your catalogue |

A blank line exits. Option 3 uses your own local snapshot at data/store-v1 and its matching index at data/search-v1. Keep both outside source control.

See [filter rules and commands](docs/filters.md) for supported phrases and [the earlier keyword experiment](docs/keyword-search.md) for the BM25 baseline.

## Manual alternative

Extract the archive first. Open the CatalogIQ folder containing pyproject.toml in VS Code or a terminal. Use Python 3.12, the version tested here. The first installation needs package download access.

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m catalogiq examples/sample.json
.\.venv\Scripts\python.exe -m pytest -q
```

If the Windows py launcher is unavailable, use `python --version` to confirm Python 3.12 and run `python -m venv .venv` for the first line.

### Linux or macOS

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
.venv/bin/python -m catalogiq examples/sample.json
.venv/bin/python -m pytest -q
```

Expected validator output

```text
Validated 3 products across 2 catalogues.
With price: 2 | Unknown price: 1
```

The test suite should report 274 passing tests. If you see a validation error such as `1.name`, the JSON array uses zero-based indexing, so inspect the second record. Duplicate-key messages use one-based record numbers.

## Import an offline snapshot

The optional import command reads one catalogue at a time. Use a new output folder for every run. In Windows PowerShell, after setup, try the invented electronics example.

```powershell
.\.venv\Scripts\python.exe -m catalogiq.ingest storefront examples/storefront.json --catalog demo_electronics --out data/demo-v1
```

On macOS and Linux, use `.venv/bin/python` for the executable. The existing canonical JSON validation command still works unchanged. See [the import notes](docs/import.md) for private CSV input and output definitions.

## Prepare search documents

After importing the electronics example, run the following command to generate keyword tokens and semantic text. This step requires no new dependencies or model downloads.

```powershell
.\.venv\Scripts\python.exe -m catalogiq.prepare data/demo-v1 --out data/demo-search
```

See [preparation notes](docs/preparation.md) for the input checks, optional category review list and pilot evaluation protocol.

## Project reference

| Path | What to look for |
|---|---|
| examples/sample.json | Three invented records, two stores and one deliberately shared local ID |
| src/catalogiq/product.py | The shared Product model and batch uniqueness check |
| src/catalogiq/__main__.py | Command-line input, validation, error handling and totals |
| tests/test_product.py | Valid and invalid records, including prices and optional fields |
| tests/test_cli.py | Behaviour of the actual terminal command |
| docs/day-1.md | Walkthrough, exercise and interview checkpoint |
| docs/decisions.md | Architecture, data policy, API and milestone checklist |
| pyproject.toml | Python version, package location, direct dependencies and test settings |

Run `git log -1 --oneline` to inspect the latest local checkpoint.

## Current limits

The validator expects canonical JSON. Use the import command for website exports. The demo uses only twelve synthetic products. Any local study data and private indexes must stay separate. Validation of a record does not approve it for public search.

Use only invented data in examples. Keep private inputs outside the repository or in the ignored data directory. Review the staged file list before each commit. No credentials or .env file are necessary.
