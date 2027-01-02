from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from catalogiq.api import MAX_BYTES, app

SEARCH = "/api/v1/search"
LAMPS = "demo_electronics"
PAPER = "demo_stationery"


@pytest.fixture(scope="module")
def client():
    with TestClient(app, raise_server_exceptions=False) as session:
        yield session


def post(client, query, catalog_id=LAMPS, **extra):
    return client.post(SEARCH, json={"catalog_id": catalog_id, "query": query, **extra})


def test_health_and_docs(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert "SwaggerUIBundle" in client.get("/docs").text
    assert client.get("/redoc").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    assert set(paths) == {"/health", SEARCH, "/api/v1/catalogs/{catalog_id}/status"}
    examples = paths[SEARCH]["post"]["requestBody"]["content"]["application/json"]["examples"]
    assert len(examples) >= 3
    for case in examples.values():
        assert client.post(SEARCH, json=case["value"]).json()["results"]


@pytest.mark.parametrize("catalog,count", [(LAMPS, 4), (PAPER, 8)])
def test_status(client, catalog, count):
    response = client.get(f"/api/v1/catalogs/{catalog}/status")
    assert response.json() == {"catalog_id": catalog, "indexed_products": count, "currencies": ["INR"],
                               "has_stock_data": True, "search_modes": ["bm25"]}


def test_exact_prices_and_boundary(client):
    budget = post(client, "provide products under 500 rupees").json()
    assert budget["mode"] == "browse"
    assert budget["filters"] == {"price_max": "500", "currency": "INR", "max_inclusive": False}
    hit, = budget["results"]
    assert (hit["price"], hit["product_id"]) == ("499.99", "001")
    assert hit["score"] is None and hit["retrieval_sources"] == []
    inclusive = post(client, "products up to ₹500").json()["results"]
    assert [h["price"] for h in inclusive] == ["499.99", "500.00"]


def test_ranked_response(client):
    result = post(client, "drawing under ₹500", PAPER, top_k=1, search_mode="bm25").json()
    assert result["mode"] == "bm25" and result["keywords"] == "drawing"
    hit, = result["results"]
    assert hit["rank"] == 1 and hit["name"] == "Drawing pencils"
    assert hit["retrieval_sources"] == ["bm25"] and hit["matched_terms"] == ["drawing"]
    assert hit["score"] > 0 and hit["product_url"] is None


def test_structured_only_and_intersection(client):
    filters = {"availability": True, "attributes": {"colour": "blue"}, "price_max": "225.00"}
    result = post(client, "", PAPER, filters=filters).json()
    assert [h["product_id"] for h in result["results"]] == ["001", "004"]
    result = post(client, "notebooks under ₹225", PAPER, filters=filters).json()
    assert [h["product_id"] for h in result["results"]] == ["001"]


def test_same_local_id_concurrent_catalogs(client):
    def run(catalog):
        hits = post(client, "under ₹500", catalog).json()["results"]
        assert {h["catalog_id"] for h in hits} == {catalog}
        return next(h["name"] for h in hits if h["product_id"] == "001")

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(run, [PAPER, LAMPS] * 6)) == ["A4 ruled notebook", "USB reading lamp"] * 6


def test_empty_result_is_success(client):
    response = post(client, "lamp", PAPER)
    assert response.status_code == 200 and response.json()["results"] == []


def test_private_catalog_is_unregistered(client):
    for response in (post(client, "test", "private_catalog"),
                     client.get("/api/v1/catalogs/private_catalog/status")):
        assert response.status_code == 404 and response.json()["detail"]["code"] == "catalog_not_found"


@pytest.mark.parametrize("change", [
    {"query": None}, {"query": "x" * 257}, {"query": 1}, {"catalog_id": "../data"},
    {"search_mode": "unknown"}, {"top_k": True}, {"top_k": 0}, {"top_k": "5"}, {"top_k": 51},
    {"filters": {"availability": 1}}, {"filters": {"price_max": -2}},
    {"filters": {"price_max": 100, "price_min": 200}}, {"filters": {"invalid": 1}},
    {"unknown": "do-not-echo"},
])
def test_bad_request(client, change):
    response = client.post(SEARCH, json={"catalog_id": LAMPS, "query": "lamp", **change})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "validation_error"
    assert "do-not-echo" not in response.text


@pytest.mark.parametrize("query,filters,code", [
    ("   ", {}, "invalid_query"), ("under 50", {"price_min": 100}, "invalid_query"),
    ("under 500k", {}, "unsupported_price"), ("under 500 kg", {}, "unsupported_unit"), ("lamp", {"price_max": 10, "currency": "USD"},
                                              "price_filter_unavailable"),
    ("lamp in stock", {"availability": False}, "stock_conflict"),
    ("lamp", {"brand": "unknown"}, "facet_unavailable"),
])
def test_domain_errors(client, query, filters, code):
    response = post(client, query, filters=filters)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == code


def test_media_and_size_limits(client):
    assert client.post(SEARCH, content="{}").status_code == 415
    headers = {"Content-Type": "application/json"}
    assert client.post(SEARCH, headers=headers, content=b"{").status_code == 422
    for data in (b" " * (MAX_BYTES + 1), iter([b" " * MAX_BYTES, b" "])):
        response = client.post(SEARCH, headers=headers, content=data)
        assert response.status_code == 413 and response.json()["detail"]["code"] == "body_too_large"


def test_internal_error_is_sanitised(client, monkeypatch):
    def broken(*args):
        raise RuntimeError("private internals")

    monkeypatch.setattr(app.state.catalogs[LAMPS], "search", broken)
    response = post(client, "lamp")
    assert response.status_code == 500 and "private internals" not in response.text
    assert response.json()["detail"]["code"] == "internal_error"


def test_browser_page_uses_same_origin_and_samples(client):
    page = client.get("/")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert "Search playground" in page.text and "fetch('/api/v1/search'" in page.text
    assert 'href="/docs"' in page.text and "<script src=" not in page.text
    assert all(catalog in page.text for catalog in [PAPER, LAMPS])


@pytest.mark.parametrize("revision", ["a4" * 20, "invalid", "", "X" * 40])
def test_health_revision_header(client, monkeypatch, revision):
    monkeypatch.setenv("RENDER_GIT_COMMIT", revision)
    headers = client.get("/health").headers
    assert headers["x-catalogiq-version"] == app.version
    assert headers["cache-control"] == "no-store"
    assert headers.get("x-catalogiq-revision") == (revision if revision == "a4" * 20 else None)
