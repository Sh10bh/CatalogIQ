"""Render a self-contained offline review page from the blind pool alone."""
import argparse
import json
from pathlib import Path

from catalogiq.frozen import fingerprint


def render(pool_path, out):
    pool = json.loads(pool_path.read_bytes())
    keys = ("query_id", "product_id", "query", "name")
    public = [{k: r[k] for k in keys} for r in pool]
    template = Path(__file__).with_name("review-template.html").read_text(encoding="utf-8")
    payload = json.dumps({"key": fingerprint(pool_path), "items": public}).replace("<", "\\u003c")
    with out.open("x", encoding="utf-8") as f:
        f.write(template.replace("__REVIEW_DATA__", payload))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pool", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    render(args.pool, args.out)
