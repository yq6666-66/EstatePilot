"""Recount published, de-identified measurements. This does not call a provider."""

import argparse
import hashlib
import json
import sys
from collections import Counter
from decimal import Decimal
from math import ceil
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(name):
    return [
        json.loads(s) for s in (HERE / name).read_text(encoding="utf8").splitlines()
    ]


def summarize(rows):
    times = sorted(r["ms"] for r in rows)
    price = sum(Decimal(r["fee"]) for r in rows)
    tested = [r for r in rows if r["task"] == "requirements"]
    total = sum(r["fields"] for r in tested)
    missed = sum(len(r["miss"]) for r in tested)
    return {
        "requests": len(rows),
        "fee_cny": str(price),
        "p50_ms": times[ceil(0.50 * len(times)) - 1],
        "p95_ms": times[ceil(0.95 * len(times)) - 1],
        "hits": total - missed,
        "fields": total,
        "complete": sum(not r["miss"] for r in tested),
        "failures": Counter(f for r in tested for f in r["miss"]),
        "over_budget_cases": sum(r.get("above", 0) > 0 for r in rows),
        "top_three_over_budget": sum(r.get("top3_above", 0) for r in rows),
        "text_review": Counter(r["judgment"] for r in rows if "judgment" in r),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--old",
        action="store_true",
        help="Run with the baseline API source on PYTHONPATH.",
    )
    args = parser.parse_args()
    if not args.old:
        sys.path.insert(0, str(HERE.parents[2] / "api"))
    from app.ai.evidence import review_candidate

    cases = read("cases.jsonl")
    signature = hashlib.sha256(
        json.dumps(cases, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
    if signature != "9e05d3cb97cd82cb76c34dbcf8c449b0c8d9072e64620fd7905b1a514292b785":
        raise ValueError("Case manifest differs from the frozen pilot.")
    records = read("measurements.jsonl")
    original = [r for r in records if r["phase"] == "初测"]
    follow = [r for r in records if r["phase"] == "复测"]
    checks = read("ceilings.jsonl")
    b_cases = [c for c in cases if c["id"].startswith("B")]
    assert len(records) == 60 and len(checks) == 10
    for case, row in zip(cases + b_cases, original + follow, strict=True):
        assert (case["id"], case["task"]) == (row["id"], row["task"])
        assert row["status"] == "candidate"
        assert row["in"] * 2 + row["out"] * 8 == Decimal(row["fee"]) * 1_000_000
        if row["task"] == "requirements":
            assert (
                len(case["expected"]) == row["fields"]
                and set(row["miss"]) <= case["expected"].keys()
            )
        else:
            a, b = row["review1"], row["review2"]
            assert row["judgment"] == (
                "分歧" if a != b else "双评通过" if a else "双评未通过"
            )
    accepted = 0
    for item, case in zip(checks, b_cases, strict=True):
        assert (
            item["id"] == case["id"]
            and item["source"] == case["text"]
            and item["quote"] in case["text"]
        )
        assert item["amount"] == case["expected"]["max_rent"]
        payload = {
            "changes": {"max_rent": item["amount"]},
            "evidence": {"max_rent": item["quote"]},
            "questions": [],
        }
        draft = review_candidate(json.dumps(payload), item["source"], {})
        ok = (
            draft["profile"]["max_rent"] == item["amount"]
            and draft["evidence"] == payload["evidence"]
        )
        if ok != item["before" if args.old else "after"]:
            raise ValueError("Unexpected evidence decision on " + case["id"])
        accepted += int(ok)
    results = {
        "initial": summarize(original),
        "initial_B": summarize([r for r in original if r["id"].startswith("B")]),
        "retest_B": summarize(follow),
        "controlled_rent_evidence": accepted,
    }
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
