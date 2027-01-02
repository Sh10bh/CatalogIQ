"""Day 11 development-only comparison of one query transformation."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from .compare_encoders import dev_rows
from .retrieval.bm25 import KeywordIndex
from .retrieval.corpus import read_corpus
from .retrieval.hybrid import HybridIndex, compact_request
from .retrieval.semantic import MiniLM, MODELS

_CODE = re.compile("[a-z]{2,6}[0-9]{3,8}")
LIMIT = 10


def code_probes(docs):
    """Unique leading name tokens are input sanity checks, not verified SKUs."""
    counts = Counter(token for doc in docs for token in set(doc.name_tokens))
    for doc in docs:
        code = doc.name_tokens[0]
        if _CODE.fullmatch(code) and counts[code] == 1:
            yield code.upper(), doc.product_id


def ranks(index, text):
    return [hit.product_id for hit in index.search(index.catalog_id, text, LIMIT)]


def first(ids, suggested):
    return next((i for i, pid in enumerate(ids, 1) if pid in suggested), None)


def decision(queries, probes):
    """Adopt only with a gain, no suggested-rank losses and unchanged control lists."""
    if not queries or not probes:
        raise ValueError("Missing development queries or code probes")
    support = [q for q in queries if q["candidate_ids"]]
    changes = [(q["old_rank"] or LIMIT + 1) - (q["new_rank"] or LIMIT + 1) for q in support]
    wins = sum(d > 0 for d in changes)
    losses = sum(d < 0 for d in changes)
    controls = sum(q["category"] != "hinglish" and q["old_ids"] != q["new_ids"] for q in queries)
    changed_codes = sum(p["old_ids"] != p["new_ids"] for p in probes)
    use_candidate = bool(wins and not (losses or controls or changed_codes))
    return {"compact_hinglish": use_candidate, "suggested_wins": wins, "suggested_losses": losses,
            "suggested_ties": len(changes) - wins, "non_hinglish_changes": controls,
            "code_probes": len(probes), "changed_code_rankings": changed_codes,
            "baseline_code_first": sum(p["old_ids"][:1] == [p["expected"]] for p in probes),
            "candidate_code_first": sum(p["new_ids"][:1] == [p["expected"]] for p in probes)}


def investigate(directory, folder, queries, encoder):
    from .retrieval.persisted import FaissIndex
    if encoder.spec != MODELS["english"]:
        raise ValueError("This comparison requires the pinned English encoder")
    query_hash = hashlib.sha256(queries.read_bytes()).hexdigest()
    manifest, rows = dev_rows(directory, queries)
    _, docs = read_corpus(directory)
    keyword = KeywordIndex(directory)
    dense = FaissIndex(directory, encoder, folder)
    baseline = HybridIndex(keyword, dense, compact_hinglish=False)
    candidate = HybridIndex(keyword, dense, compact_hinglish=True)
    if (manifest.documents_sha256 != baseline.document_hash
            or query_hash != hashlib.sha256(queries.read_bytes()).hexdigest()):
        raise ValueError("Inputs changed during loading")
    details = []
    for row in rows:
        text = row["query"]
        suggested = row.get("candidate_ids", [])
        before = ranks(baseline, text)
        after = ranks(candidate, text)
        details.append({**row, "candidate_ids": suggested, "candidate_query": compact_request(text),
                        "old_ids": before, "new_ids": after, "old_rank": first(before, suggested),
                        "new_rank": first(after, suggested)})
    probes = [{"code": code, "expected": expected, "old_ids": ranks(baseline, code),
               "new_ids": ranks(candidate, code)} for code, expected in code_probes(docs)]
    return {"catalog_id": manifest.catalog_id, "documents_sha256": manifest.documents_sha256,
            "queries_sha256": query_hash, "summary": decision(details, probes), "queries": details,
            "probes": probes, "note": "Suggested ranks are ungraded. Missing means outside top ten."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("--index", "--faiss", "--queries", "--out"):
        parser.add_argument(flag, required=True, type=Path)
    parser.add_argument("--models", type=Path, default=Path("models"))
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Choose a new report path")
    try:
        result = investigate(args.index, args.faiss, args.queries, MiniLM(args.models, "english"))
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as f:
            json.dump(result, f, indent=2)
        print(json.dumps(result["summary"], indent=2))
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"Development comparison failed: {exc}\n")


if __name__ == "__main__":
    main()
