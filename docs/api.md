# CatalogIQ search API

This read-only demo loads two invented catalogues once per worker at startup. Each has its own BM25 index and metadata. The Docker server also loads one read-only FAISS index per catalogue and shares one English encoder. Use the project root as the working directory so the loader can find the two example files. Startup fails if either sample fails validation.

## Start the server

On Windows, run **Start-CatalogIQ.cmd** from the extracted folder once. Then open **Start-API.cmd**. It starts the local service and opens the search playground after the server has bound port 8000. Keep the terminal open. Ctrl+C stops the service.

After setup on Linux or macOS, run the following command.

```bash
.venv/bin/python -m uvicorn catalogiq.api:app --host 127.0.0.1 --port 8000
```

With Docker Compose, the following command builds and starts the demo without local Python setup.

```bash
docker compose up --build
```

Compose binds to localhost. The container runs as an unprivileged user with a read-only root filesystem and temporary storage for preparing the example indexes. The Dockerfile honours the PORT environment variable, which defaults to 8000. Stop with Ctrl+C and run `docker compose down` to remove the local container.

## Enable all three methods without Docker

Run the following in an activated project environment from the project root. The setup command downloads verified model files once. Choose a fresh output folder for each rebuild. Local Python without CATALOGIQ_DEMO_ROOT continues to serve BM25 only.

```sh
python -m pip install -r evaluation-requirements.txt
python -m catalogiq.demo_assets --download --out data/demo-assets
CATALOGIQ_DEMO_ROOT=data/demo-assets python -m uvicorn catalogiq.api:app
```

On Windows PowerShell set `$env:CATALOGIQ_DEMO_ROOT="data/demo-assets"` before running `python -m uvicorn catalogiq.api:app`. Only use locally built, trusted models and demo indexes.

## Try a search

Open the [search playground](http://127.0.0.1:8000/) for a working example, or open [Swagger UI](http://127.0.0.1:8000/docs). Expand **POST /api/v1/search**, choose an example, click **Try it out**, then **Execute**. The docs page loads its interface from a CDN. The [OpenAPI schema](http://127.0.0.1:8000/openapi.json) and the search endpoint work locally without it.

```json
{
  "catalog_id": "demo_electronics",
  "query": "provide products under 500 rupees"
}
```

Expect one USB reading lamp at ₹499.99. Changing “under” to “up to” includes the ₹500 desk lamp. Neither query returns the clip light with an unknown price. A pure price filter orders by price, then product ID.

```json
{
  "catalog_id": "demo_stationery",
  "query": "drawing under ₹500",
  "filters": {"availability": true},
  "top_k": 5,
  "search_mode": "bm25"
}
```

Expect Drawing pencils followed by A4 drawing notebook. The ₹500 kit and ₹520 pad exceed the strict budget. This catalogue deliberately reuses local IDs from the electronics demo. Always identify a result by both catalogue and product ID.

| Route | Behaviour |
|---|---|
| GET /health | Returns `{"status":"ok"}` after startup |
| GET /api/v1/catalogs/{catalog_id}/status | Indexed count, known currencies, presence of stock data and supported search modes |
| POST /api/v1/search | Search one catalogue with text and optional [structured filters](filters.md) |
| GET /docs, /redoc, /openapi.json | Interactive docs, reference docs and machine-readable schema |

Supply a JSON body with `Content-Type: application/json`. The limit is 16 KiB. Catalogue IDs are 1–64 letters, digits, underscores or hyphens in ASCII. The query can contain up to 256 characters. Use an empty string for filters alone. The default limit is 10 results and the allowed range is 1–50. The default is `bm25`. The full server also accepts `semantic` and `hybrid`. The status endpoint lists enabled modes. An unavailable mode returns 422.

The response contains the applied constraints and remaining keywords. A filter-only response has `mode` set to `browse`, a null score and an empty retrieval source list. Text results use the selected method’s ranking score. Hybrid results include bm25_rank and semantic_rank when that source contributed. The raw scores use different scales. Semantic mode returns nearest neighbours even for weak matches. Hybrid ignores semantic votes below a cosine similarity of 0.35. Money is returned as decimal strings. Unknown prices, availability and product links are null. An empty result list with HTTP 200 means the search was valid.

Errors use a consistent JSON envelope.

```json
{"detail":{"code":"catalog_not_found","message":"Unknown catalogue."}}
```

| HTTP status | Meaning |
|---|---|
| 404 | The requested catalogue is absent |
| 413 or 415 | Body too large or incorrect media type |
| 422 | Invalid input, unsupported condition, contradictory filters or missing catalogue capability |
| 500 | Unexpected server error with a generic client message |

## Verify a running service

From a second terminal run `python scripts/smoke_api.py`. The client uses Python's standard library and accepts an optional base URL. It verifies health, the OpenAPI contract, product counts, both sides of the ₹500 boundary, overlapping IDs, stock filtering and BM25. Repeat after restarting the service. The included GitHub Actions workflow runs unit tests and these live checks around a Docker Compose restart when triggered in a connected repository.

See [deployment](deployment.md) for the Render configuration and hosted revision check.

## Public demo scope

The HTTP API reads only the two named sample files. This applies even when a private data folder exists locally. No user-provided path selects an index. The build context excludes local data and Git history. Keep both example files synthetic.

The API has no user accounts, private catalogue authorisation or write endpoints. Use the offline import and preparation commands for development. Add store-specific authorisation, authenticated admin operations, request throttling and verified product feeds before using real store data. The store remains responsible for checkout and final price and stock checks.
