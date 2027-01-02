"""Read-only HTTP interface to the standalone CatalogIQ demonstration."""
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from decimal import Decimal
from importlib.metadata import version
from importlib.resources import files
import logging
import os
import re
from pathlib import Path
from time import perf_counter
from typing import Annotated, Literal

from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, HTMLResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException as StarletteHTTPException

from .engine import Result, SearchEngine
from .demo_assets import load
from .retrieval.semantic import MiniLM
from .filters import FilterError, Filters
from .search import demo_engine

logger = logging.getLogger("uvicorn.error.catalogiq")
MAX_BYTES = 16 * 1024
CatalogID = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]


Mode = Literal["bm25", "semantic", "hybrid"]


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    catalog_id: CatalogID
    query: str = Field(max_length=256, description="Use an empty string for structured filters alone.")
    filters: Filters | None = None
    top_k: int = Field(default=10, strict=True, ge=1, le=50)
    search_mode: Mode = "bm25"


@dataclass(frozen=True)
class Hit(Result):
    retrieval_sources: list[Literal["bm25", "semantic"]]
    product_url: str | None
    bm25_rank: int | None = None
    semantic_rank: int | None = None


class SearchResponse(BaseModel):
    catalog_id: CatalogID
    query: str
    mode: Literal["bm25", "semantic", "hybrid", "browse"]
    fields: str
    keywords: str
    filters: dict[str, bool | str | Decimal]
    results: list[Hit]


class Status(BaseModel):
    catalog_id: CatalogID
    indexed_products: int
    currencies: list[str]
    has_stock_data: bool
    search_modes: list[Mode]


class ErrorDetail(BaseModel):
    code: str
    message: str


class Error(BaseModel):
    detail: ErrorDetail


def error(status, code, message):
    return JSONResponse(status_code=status, content={"detail": {"code": code, "message": message}})


class LimitSearchBody:
    """Count actual bytes, including requests without a Content-Length header."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != "/api/v1/search":
            return await self.app(scope, receive, send)
        media_type = Headers(scope=scope).get("content-type", "").split(";")[0].strip().lower()
        if media_type != "application/json":
            return await error(415, "invalid_media_type", "Use application/json.")(scope, receive, send)
        size = 0

        async def limited_receive():
            nonlocal size
            event = await receive()
            size += len(event.get("body", b""))
            if size > MAX_BYTES:
                raise HTTPException(413, {"code": "body_too_large", "message": "Limit requests to 16 KiB."})
            return event

        await self.app(scope, limited_receive, send)


@asynccontextmanager
async def lifespan(app: FastAPI):
    start_time = perf_counter()
    root = os.getenv("CATALOGIQ_DEMO_ROOT")
    if root:
        model = MiniLM(Path(os.getenv("CATALOGIQ_MODEL_ROOT", "models")), "english")
        methods = load(Path(root), model)
    else:
        engines = [demo_engine(store=store) for store in ("electronics", "stationery")]
        methods = {engine.catalog_id: {"bm25": engine} for engine in engines}
    app.state.methods = methods
    app.state.catalogs = {catalog: entries["bm25"] for catalog, entries in methods.items()}
    logger.info("Demo ready catalogs=%d vectors=%s load_ms=%.1f", len(methods), bool(root),
                1000 * (perf_counter() - start_time))
    try:
        yield
    finally:
        app.state.catalogs.clear()
        app.state.methods.clear()


app = FastAPI(
    title="CatalogIQ",
    version=version("catalogiq"),
    description="Search invented products in demo_electronics or demo_stationery. "
                "Choose an example under POST /api/v1/search and click Try it out.",
    lifespan=lifespan,
)
app.add_middleware(LimitSearchBody)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    issue = exc.errors()[0]
    # Avoid echoing request bodies, free-form input or internal validation context.
    field = next((item for item in issue["loc"] if item in SearchRequest.model_fields), None)
    message = f"Check the {field} field." if field else "Check the request against the API schema."
    return error(422, "validation_error", message)


@app.exception_handler(StarletteHTTPException)
async def http_error(request, exc):
    if isinstance(exc.detail, dict):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    response = error(exc.status_code, "http_error", str(exc.detail))
    response.headers.update(exc.headers or {})
    return response


@app.exception_handler(Exception)
async def internal_error(request, exc):
    logger.error("Request failed (%s)", type(exc).__name__)
    return error(500, "internal_error", "The service could not complete the request.")


def resolve(request: Request, catalog_id: str) -> SearchEngine:
    engine = request.app.state.catalogs.get(catalog_id)
    if engine is None:
        raise HTTPException(404, {"code": "catalog_not_found", "message": "Unknown catalogue."})
    return engine


@app.get("/", include_in_schema=False)
def start(request: Request):
    page = files("catalogiq").joinpath("demo.html").read_text(encoding="utf-8")
    enabled = all("hybrid" in modes for modes in request.app.state.methods.values())
    return HTMLResponse(page.replace("__VECTORS__", "true" if enabled else "false"),
                        headers={"Cache-Control": "no-store"})


@app.get("/health")
def health(response: Response) -> dict[str, Literal["ok"]]:
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-CatalogIQ-Version"] = app.version
    revision = os.getenv("RENDER_GIT_COMMIT", "")
    if re.fullmatch(r"[0-9a-f]{40}", revision):
        response.headers["X-CatalogIQ-Revision"] = revision
    return {"status": "ok"}


@app.get("/api/v1/catalogs/{catalog_id}/status", responses={404: {"model": Error}, 422: {"model": Error}})
def catalog_status(request: Request, catalog_id: CatalogID) -> Status:
    engine = resolve(request, catalog_id)
    return Status(catalog_id=catalog_id, indexed_products=len(engine.index),
                  currencies=sorted(engine.currencies), has_stock_data=engine.has_stock,
                  search_modes=list(request.app.state.methods[catalog_id]))


EXAMPLES = {
    "budget": {"summary": "Strict budget", "value": {
        "catalog_id": "demo_electronics", "query": "products under ₹500"}},
    "ranked": {"summary": "Rank eligible products", "value": {
        "catalog_id": "demo_stationery", "query": "drawing under ₹500", "top_k": 5}},
    "facets": {"summary": "Combine text and stock", "value": {
        "catalog_id": "demo_stationery", "query": "blue notebooks", "filters": {"availability": True}}},
}


@app.post("/api/v1/search", responses={code: {"model": Error} for code in (404, 413, 415, 422, 500)})
def search(request: Request, body: Annotated[SearchRequest, Body(openapi_examples=EXAMPLES)]) -> SearchResponse:
    """Apply constraints before ranking. Filter-only queries use browse mode."""
    resolve(request, body.catalog_id)
    engine = request.app.state.methods[body.catalog_id].get(body.search_mode)
    if engine is None:
        raise HTTPException(422, {"code": "mode_unavailable",
                                  "message": "Check the catalogue status for supported search modes."})
    start_time = perf_counter()
    try:
        result = engine.search(body.catalog_id, body.query, body.top_k, body.filters)
    except FilterError as exc:
        raise HTTPException(422, {"code": exc.code, "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(422, {"code": "invalid_query",
                                  "message": "Provide keywords or compatible filters."}) from exc
    def sources(hit):
        if result.mode == "browse":
            return []
        if result.mode != "hybrid":
            return [result.mode]
        return [name for name, rank in (("bm25", hit.bm25_rank), ("semantic", hit.semantic_rank))
                if rank is not None]

    hits = [
        Hit(**asdict(hit), retrieval_sources=sources(hit),
            product_url=engine.products[hit.product_id].product_url)
        for hit in result.results
    ]
    logger.info("catalog=%s mode=%s hits=%d elapsed_ms=%.2f", result.catalog_id,
                result.mode, len(hits), (perf_counter() - start_time) * 1000)
    return SearchResponse(catalog_id=result.catalog_id, query=body.query, mode=result.mode,
                          fields=result.fields, keywords=result.keywords,
                          filters=result.filters, results=hits)
