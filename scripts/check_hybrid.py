"""Run optional integration checks with the cached English encoder on both demos."""
from decimal import Decimal
from pathlib import Path
import tempfile

from catalogiq.retrieval.persisted import save_index
from catalogiq.retrieval.semantic import MiniLM
from catalogiq.search import demo_engine


def check(store, encoder, folder):
    saved = folder / store
    save_index(demo_engine(store=store, encoder=encoder).index, saved)
    engine = demo_engine(store=store, encoder=encoder, saved=saved, hybrid=True)

    def request(query):
        return engine.search(engine.catalog_id, query, 10)

    count = 0
    term = "lamp" if store == "electronics" else "drawing"
    for amount in ("0", "99.99", "100", "225", "300", "499.99", "500", "501", "520", "1000"):
        for phrase, inclusive in [("under", False), ("up to", True)]:
            for suffix, stock in [("", None), (" in stock", True), (" out of stock", False)]:
                query = f"{term} {phrase} ₹{amount}{suffix}"
                response = request(query)
                cap = Decimal(amount)
                allowed = {p.product_id for p in engine.products.values()
                           if p.price is not None and p.currency == "INR"
                           and (p.price < cap or (inclusive and p.price == cap))
                           and (stock is None or p.availability is stock)}
                ids = [p.product_id for p in response.results]
                required = {p.product_id for p in engine.products.values()
                            if p.product_id in allowed and term in p.name.lower().split()}
                if (response.mode != "hybrid" or len(set(ids)) != len(ids)
                        or not required <= set(ids) <= allowed):
                    raise ValueError(f"Invalid ranked products for {query}")
                count += 1
    for q in ("bicycle helmet", "qzxvplm", "bicycle helmet under 500"):
        if request(q).results:
            raise ValueError(f"Unexpected results for {q}")
    if store == "stationery":
        result = request("pencils for sketching under 500").results
        if len(result) != 1 or result[0].product_id != "005" or result[0].semantic_rank != 1:
            raise ValueError("Semantic-only product missing")
    else:
        if request("clip light under 9999").results:
            raise ValueError("Unknown price or weak alternative returned")
    for phrase, inclusive in (("ke andar", False), ("tak", True)):
        r = request(f"mujhe {term} 500 {phrase} dikhao")
        expected = {p.product_id for p in engine.products.values()
                    if p.price is not None and (p.price < 500 or (inclusive and p.price == 500))
                    and term in p.name.lower().split()}
        if not expected <= {p.product_id for p in r.results} or any(
                p.price is None or p.price > 500 or (not inclusive and p.price == 500)
                for p in r.results):
            raise ValueError(f"Incorrect mixed-language price limit for {phrase}")
    print(f"{store} passed 2 Hinglish price checks")
    print(f"{store} passed {count} price and stock checks, 3 no-match probes and 1 catalogue example")


if __name__ == "__main__":
    encoder = MiniLM(Path("models"), "english")
    with tempfile.TemporaryDirectory() as temp:
        for store in ("electronics", "stationery"):
            check(store, encoder, Path(temp))
