"""Score complete blind reviews without treating omitted judgments as negatives."""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
from statistics import mean

from .frozen import fingerprint
from .pilot import METHODS


def dcg(labels):
    return sum((2**grade - 1) / math.log2(rank + 1) for rank, grade in enumerate(labels[:10], 1))


def measures(ids, grades):
    if len(ids) > 10 or len(set(ids)) != len(ids) or not set(ids) <= grades.keys():
        raise ValueError("Duplicate, out-of-pool or excessive hits")
    actual = [grades[pid] for pid in ids]
    strong = sum(g == 2 for g in grades.values())
    ideal = dcg(sorted(grades.values(), reverse=True))
    first = next((i for i, g in enumerate(actual, 1) if g == 2), None)
    return {"mrr10": 1 / first if first else 0.0,
            "ndcg10": dcg(actual) / ideal if ideal else None,
            "recall5": actual[:5].count(2) / strong if strong else None,
            "recall10": actual.count(2) / strong if strong else None,
            "strong_first": first == 1, "strong_top5": 2 in actual[:5], "strong_top10": 2 in actual,
            "no_useful": not any(actual), "empty": not ids, "labels": actual}


def summarize(rows):
    output = {"queries": len(rows)}
    for metric in ("mrr10", "ndcg10", "recall5", "recall10"):
        values = [r[metric] for r in rows if r[metric] is not None]
        output[metric] = mean(values) if values else None
        output[metric + "_n"] = len(values)
    for metric in ("strong_first", "strong_top5", "strong_top10", "no_useful", "empty"):
        output[metric] = sum(r[metric] for r in rows)
    return output


def validate(pool, reviews):
    expected = {(r["query_id"], r["product_id"]): (r["query"], r["name"]) for r in pool}
    if not expected or len(expected) != len(pool):
        raise ValueError("Invalid blind pool")
    scores = defaultdict(dict)
    for row in reviews:
        q, pid = row["query_id"], row["product_id"]
        if (q, pid) not in expected or expected.pop((q, pid)) != (row["query"], row["name"]):
            raise ValueError("Unknown, modified or duplicate review pair")
        grade = row["grade"]
        if type(grade) is not int or grade not in (0, 1, 2) or not str(row.get("reason") or "").strip():
            raise ValueError("Each pair needs a grade of 0, 1 or 2 and a reason")
        scores[q][pid] = grade
    if expected:
        raise ValueError(f"Incomplete review, {len(expected)} pairs ungraded")
    return scores


def score(folder, review):
    pool_path = folder / "blind.json"
    run = json.loads((folder / "run.json").read_bytes())
    grades = json.loads(review.read_bytes())
    if (fingerprint(pool_path) != run["pool_sha256"] or grades["pool_sha256"] != run["pool_sha256"]
            or grades["reviewer"] not in ("AI", "human")):
        raise ValueError("Wrong pool or reviewer")
    pool = json.loads(pool_path.read_bytes())
    scores = validate(pool, grades["ratings"])
    if run["queries"] != len(scores) or any(set(r["ids"]) != set(scores) for r in run["runs"].values()):
        raise ValueError("Inconsistent query set")
    per_query = {q: {m: measures(run["runs"][m]["ids"][q], table) for m in METHODS}
                 for q, table in scores.items()}
    summary = {m: summarize([data[m] for data in per_query.values()]) for m in METHODS}
    paired = {}
    for m in ("bm25", "faiss"):
        counts = dict(wins=0, losses=0, ties=0, undefined=0)
        for data in per_query.values():
            a, b = data["hybrid"]["ndcg10"], data[m]["ndcg10"]
            if a is None or b is None:
                counts["undefined"] += 1
            else:
                counts["ties" if abs(a-b) < 1e-12 else "wins" if a > b else "losses"] += 1
        paired[m] = counts
    return {"reviewer": grades["reviewer"], "review_sha256": fingerprint(review),
            "pool_size": len(pool), "grade_counts": dict(Counter(r["grade"] for r in grades["ratings"])),
            "summary": summary, "hybrid_vs_ndcg10": paired, "per_query": per_query}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("study", type=Path)
    cli.add_argument("grades", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    try:
        result = score(args.study, args.grades)
        with args.out.open("x", encoding="utf-8") as f:
            json.dump(result, f, indent=2)
        print(result["reviewer"], "grades", result["pool_size"])
        for method, summary in result["summary"].items():
            print(method, summary)
        print("Hybrid compared by nDCG@10", result["hybrid_vs_ndcg10"])
    except (OSError, ValueError, TypeError, KeyError) as exc:
        cli.exit(1, f"Scoring failed: {exc}\n")


if __name__ == "__main__":
    main()
