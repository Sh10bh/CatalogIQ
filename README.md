# CatalogIQ

**Product search API and interactive demo** · v0.2.0

[Try the live demo](https://catalogiq-demo.onrender.com/) · [Interactive API docs](https://catalogiq-demo.onrender.com/docs) · [Automated checks](https://github.com/Sh10bh/CatalogIQ/actions)

The demo runs on a free Render service. The first search can take longer after the service has been idle.

CatalogIQ combines keyword search (BM25) and semantic search (English MiniLM + FAISS) with reciprocal rank fusion. Price, stock, brand, category and attribute filters apply before ranking. The demo lets you switch between two independent catalogues, inspect the applied filters and see the exact API request and response.

![A search for drawing products under ₹500 in the stationery demo](docs/search-demo.png)

Try **products under ₹500** in Electronics, then **products up to ₹500**. The second search includes a desk lamp priced at exactly ₹500. The example catalogues are synthetic. The API requires no store account.

[API contract](docs/api.md) · [Filter rules](docs/filters.md) · [Deployment checklist](docs/deployment.md)

## Compare ranking methods

The Docker playground opens in Hybrid mode. Choose **Pencils for sketching under ₹500** in Stationery and switch between Keyword, Semantic and Hybrid to see how the results change. Hybrid rows show the contributing ranks. A filter-only search uses browse mode. The API keeps BM25 as the default when search_mode is omitted.

For the full playground run `docker compose up --build` and open [localhost](http://127.0.0.1:8000). The build downloads a pinned English model and creates two synthetic indexes. The lightweight local Python server runs keyword search by default. See [API setup](docs/api.md) to enable all three methods without Docker.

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

The test suite should report 184 passing tests. If you see a validation error such as `1.name`, the JSON array uses zero-based indexing, so inspect the second record. Duplicate-key messages use one-based record numbers.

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
