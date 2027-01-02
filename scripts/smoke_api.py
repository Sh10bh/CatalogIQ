"""Run a small store client's contract checks against a live CatalogIQ demo."""
import argparse
import json
import re
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import Request, urlopen


def check(base, revision=None, vectors=False):
    base = base.rstrip("/")
    def fetch(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = Request(base + path, data=data, headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=15) as response:
            if path == "/health":
                if response.headers.get_content_type() != "application/json":
                    raise ConnectionError("Host is still starting")
                require(response.headers.get("X-CatalogIQ-Version"), "missing release version")
                if revision:
                    require(response.headers.get("X-CatalogIQ-Revision") == revision,
                            "the running commit differs from the expected revision")
            return json.load(response)

    def require(ok, message):
        if not ok:
            raise SystemExit(f"FAILED: {message}")

    deadline = monotonic() + 120
    while True:
        try:
            health = fetch("/health")
            break
        except (URLError, TimeoutError, ConnectionError):
            if monotonic() >= deadline:
                raise SystemExit("Service did not become healthy within the startup window.")
            sleep(1)
    require(health.get("status") == "ok", "health")
    with urlopen(base + "/", timeout=15) as response:
        require(b"Search playground" in response.read(), "search page")
    require("/api/v1/search" in fetch("/openapi.json")["paths"], "OpenAPI")
    for catalog, size in [("demo_electronics", 4), ("demo_stationery", 8)]:
        status = fetch(f"/api/v1/catalogs/{catalog}/status")
        require(status["indexed_products"] == size, "catalogue size")
        if vectors:
            require(status["search_modes"] == ["bm25", "semantic", "hybrid"], "enabled search modes")

    def search(query, catalog="demo_electronics", **extra):
        reply = fetch("/api/v1/search", {"catalog_id": catalog, "query": query, **extra})
        require(reply["catalog_id"] == catalog and
                all(hit["catalog_id"] == catalog for hit in reply["results"]), "catalogue isolation")
        return reply["results"]

    strict = search("products under 500 rupees")
    require([(h["product_id"], h["price"]) for h in strict] == [("001", "499.99")], "strict budget")
    inclusive = search("products up to ₹500")
    require([h["price"] for h in inclusive] == ["499.99", "500.00"], "inclusive budget")
    blue = search("Paperpine blue notebooks", "demo_stationery", filters={"availability": True})
    require([(h["product_id"], h["name"]) for h in blue] == [("001", "A4 ruled notebook")], "facets")
    ranked = search("drawing under ₹500", "demo_stationery", top_k=1)
    require(len(ranked) == 1 and ranked[0]["retrieval_sources"] == ["bm25"]
            and ranked[0]["product_id"] == "005", "ranking")
    if vectors:
        for method in ("semantic", "hybrid"):
            hit = search("pencils for sketching under 500", "demo_stationery", top_k=1,
                         search_mode=method)[0]
            require(hit["product_id"] == "005" and hit["price"] == "499.99"
                    and hit["retrieval_sources"] == ["semantic"], "semantic retrieval")
            require(search("USB reading lamp", top_k=1, search_mode=method)[0]["product_id"] == "001",
                    "electronics retrieval")
        fused = search("drawing under 500", "demo_stationery", top_k=1, search_mode="hybrid")[0]
        require(fused["bm25_rank"] and fused["semantic_rank"], "rank provenance")
        require(not search("bicycle helmet", search_mode="hybrid"), "hybrid no match")
        require(not search("clip light under 9999", search_mode="hybrid"), "missing price")
        print("Passed semantic and hybrid checks on both catalogues.")
    print("Passed live checks for health, schema, both catalogues, budgets, facets and BM25.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", default="http://127.0.0.1:8000")
    parser.add_argument("--revision", help="Require the deployed Render commit SHA")
    parser.add_argument("--render-service", help="Render subdomain only, without .onrender.com")
    parser.add_argument("--vectors", action="store_true")
    args = parser.parse_args()
    if args.render_service is not None:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", args.render_service):
            parser.error("Provide the Render service subdomain only")
        args.base = f"https://{args.render_service}.onrender.com"
    if args.revision is not None and not re.fullmatch(r"[a-f0-9]{40}", args.revision):
        parser.error("Use the full 40-character commit SHA")
    check(args.base, args.revision, args.vectors)
