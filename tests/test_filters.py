from decimal import Decimal
from pathlib import Path
import json
import subprocess
import sys

import pytest

from catalogiq.engine import SearchEngine
from catalogiq.filters import Filters, FilterError, parse_constraints
from catalogiq.ingest import ingest
from catalogiq.prepare import prepare
from catalogiq.retrieval.bm25 import KeywordIndex
from catalogiq.search import demo_engine

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def lamps():
    return demo_engine()


@pytest.fixture(scope="module")
def paper():
    return demo_engine(store="stationery")


def ids(engine, query, filters=None, limit=10):
    return [r.product_id for r in engine.search(engine.catalog_id, query, limit, filters).results]


@pytest.mark.parametrize("query", [
    "show me products under ₹500", "provide products under 500 rupees", "below 500",
    "500 ke andar", "₹500 se kam", "under rs.500", "under INR 500", "under INR500",
    "less than 500.00", "<500", "under 500 rupaye", "at most 499.99",
])
def test_strict_cap(lamps, query):
    assert ids(lamps, query) == ["001"]


@pytest.mark.parametrize("query", ["up to ₹500", "at most 500", "≤500", "<=500",
                                     "500 tak", "no more than Rs 500"])
def test_inclusive_cap(lamps, query):
    assert ids(lamps, query) == ["001", "002"]


@pytest.mark.parametrize("query,expected", [
    ("above 500",["003"]), ("at least 500",["002","003"]),
    ("500 se zyada",["003"]), ("above 499.99 and below 501",["002"]),
    ("between 500 and 500",["002"]), ("out of stock",["003"]),
    ("not in stock",["003"]), ("available",["001","002"]),
    ("in-stock lamps",["001","002"]), ("electronics below ₹1,000",["001","002","003"]),
    ("in stock lamp under 500",["001"]), ("unavailable below 500",[]),
    ("below 0",[]), ("white lamp",["001"]), ("clip light under 9999",[]),
])
def test_filters_and_missing_values(lamps, query, expected):
    assert ids(lamps,query) == expected


@pytest.mark.parametrize("query", [
    "notebooks between ₹100 and ₹300", "notebooks from 100 to 300",
    "100 se 300 tak notebooks", "₹100 se ₹300 tak notebooks",
])
def test_both_range_edges(paper, query):
    reply = paper.search(paper.catalog_id,query)
    assert [r.price for r in reply.results] == [Decimal("100"),Decimal("225"),Decimal("300")]
    assert reply.mode == "browse"
    assert all(r.score is None and r.subcategory == "Notebooks" for r in reply.results)


def test_filtering_before_cutoff(paper):
    assert ids(paper,"drawing kit",limit=1) == ["006"]
    assert ids(paper,"drawing kit under 500",limit=1) == ["005"]
    assert ids(paper,"drawing under 500",limit=2) == ["005","004"]


def test_compound_and_explicit_fields(paper):
    assert ids(paper,"Paperpine blue notebooks in stock") == ["001"]
    assert ids(paper,"colour:red notebooks") == ["002","003"]
    assert ids(paper,"colour:green notebooks") == []
    assert ids(paper,"notebooks size:A4") == ["001","004"]
    assert ids(paper,"brand Paperpine in stock") == ["001","006","008"]
    assert ids(paper,"",Filters(brand="LEAFLOOM",category="stationery",attributes={"COLOUR":"BLUE"})) == ["004"]
    assert ids(paper,"notebooks",Filters(availability=False)) == ["002"]
    assert ids(paper,"available notebooks",Filters(price_min=150, price_max=275)) == ["004"]


def test_intersection(lamps):
    assert ids(lamps,"under 500",Filters(price_max=500)) == ["001"]
    assert ids(lamps,"up to 501",Filters(price_max=500,max_inclusive=False)) == ["001"]
    assert ids(lamps,"above 499",Filters(price_min=500)) == ["002","003"]
    assert ids(lamps,"in stock",Filters(price_max=500)) == ["001","002"]


@pytest.mark.parametrize("query", [
    "below 500 and above 500", "above 600 below 500", "under -5", "under 10k",
    "lamp under 500 grams", "lamp below 2 kg", "under 4,00", "under 500.123",
    "under $500", "between 10 and", "in stock and out of stock", "not under 100",
    "over 500 or below 300", "under 400-500", "under five hundred", "under 30cm",
    "budget lamp", "notebooks under 1.5 inch", "lamp < 5 USD",
])
def test_bad_or_unsupported_constraints(lamps, query):
    with pytest.raises(ValueError):
        ids(lamps,query)


def test_structured_errors(paper):
    with pytest.raises(ValueError):
        Filters(price_min=Decimal("NaN"))
    with pytest.raises(ValueError):
        Filters(availability="false")
    with pytest.raises(ValueError):
        Filters(attributes={"Colour":"blue","colour":"red"})
    with pytest.raises(ValueError):
        Filters(price_min=501,price_max=500)
    with pytest.raises(FilterError):
        ids(paper,"notebooks red", Filters(attributes={"colour":"blue"}))
    with pytest.raises(FilterError):
        ids(paper,"in stock",Filters(availability=False))
    with pytest.raises(FilterError):
        ids(paper,"under ₹500",Filters(price_max=400,currency="USD"))
    with pytest.raises(FilterError):
        ids(paper,"under ₹500",Filters(attributes={"unknown":"blue"}))


def test_partial_coverage_and_currency(tmp_path):
    rows = [{"sku":str(i),"title":"Test","offer":{"amount":p,"currency":c}}
            for i,(p,c) in enumerate([("0","INR"),("1","USD"),("500","INR")])]
    rows.append({"sku":"3","title":"Test"})
    e = make_engine(tmp_path,rows)
    assert ids(e,"at most 0") == ["0"]
    assert ids(e,"under 500") == ["0"]
    assert ids(e,"",Filters(price_max=400,currency="USD")) == ["1"]
    assert ids(e,"test",Filters(price_min=0,price_max=500)) == ["0","2"]


def make_engine(folder, rows, review=None):
    raw = folder / "catalogue.json"
    raw.write_text(json.dumps(rows),encoding="utf-8")
    ingest(raw,folder/"snapshot","store","storefront")
    prepare(folder/"snapshot",folder/"prepared",review)
    return SearchEngine(KeywordIndex(folder/"prepared"),folder/"snapshot")


def test_review_labels_excluded_and_no_fake_eligibility(tmp_path):
    review = tmp_path / "review.csv"
    review.write_text("catalog_id,product_id\nstore,1\n")
    e = make_engine(tmp_path,[{"sku":"1","title":"Mouse","department":"Paper"},
                              {"sku":"2","title":"Sheet","department":"Paper"}],review)
    assert ids(e,"paper") == ["2"]
    assert ids(e,"mouse") == ["1"]
    for query, code in [("under 500","price_filter_unavailable"),("out of stock","stock_filter_unavailable"),
                        ("brand:Acme","facet_unavailable")]:
        with pytest.raises(FilterError) as exc:
            ids(e,query)
        assert exc.value.code == code


def test_no_cross_catalogue_mix(lamps,paper):
    assert lamps.products["001"].name != paper.products["001"].name
    with pytest.raises(ValueError):
        paper.search(lamps.catalog_id,"under 500")


def test_index_rejects_wrong_metadata(tmp_path):
    e = make_engine(tmp_path,[{"sku":"1","title":"Test"}])
    with (tmp_path/"snapshot/products.jsonl").open("ab") as file:
        file.write(b" ")
    with pytest.raises(ValueError,match="do not match"):
        SearchEngine(e.index,tmp_path/"snapshot")


def test_protected_terms():
    query="XZ123 1.5 inch 045 A4 180GSM"
    text, f = parse_constraints(query,Filters(),"INR")
    assert text == query.casefold() and not f.priced
    assert parse_constraints("under 1,00,000",Filters(),"INR")[1].price_max == 100000


def test_json_cli():
    cmd=[sys.executable,"-m","catalogiq.search","--stationery","--query","notebooks under 300",
         "--filters",json.dumps({"brand":"Paperpine"})]
    output=json.loads(subprocess.check_output(cmd,cwd=ROOT))
    assert output["mode"]=="browse" and output["results"][0]["price"]=="100.00"
    assert output["filters"]["max_inclusive"] is False


def test_price_stock_matrix(lamps, paper):
    """Compare each returned ID list to an independent decimal boundary check."""
    boundaries = ["0", "99.99", "100", "225", "300", "499.99", "500", "501", "520", "1000"]
    for engine in (lamps, paper):
        for amount in boundaries:
            cap = Decimal(amount)
            for phrase, inclusive in (("under", False), ("up to", True)):
                for suffix, active in (("", None), (" in stock", True), (" out of stock", False)):
                    products = [
                        p for p in engine.products.values()
                        if p.price is not None and p.currency == "INR"
                        and (p.price < cap or (inclusive and p.price == cap))
                        and (active is None or p.availability is active)
                    ]
                    expected = sorted(products, key=lambda p: (p.price, p.product_id))
                    query = f"products {phrase} ₹{amount}{suffix}"
                    assert ids(engine, query) == [p.product_id for p in expected], query
