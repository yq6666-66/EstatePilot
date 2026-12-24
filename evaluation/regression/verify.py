"""Offline cross-check of the published development scores, synthetic trials and cost."""

import json
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent


def rows(filename):
    return [
        json.loads(line)
        for line in (HERE / filename).read_text(encoding="utf8").splitlines()
    ]


def stats(filename):
    return json.loads((HERE / filename).read_text(encoding="utf8"))


def fee(items):
    total = Decimal(0)
    for r in items:
        assert r["status"] in {"candidate", "invalid"}
        amount = Decimal(r["fee"])
        assert 2 * r["in"] + 8 * r["out"] == amount * 1000000
        total += amount
    return total


def independent(name):
    summary = stats(name)
    assert summary["calls"] == sum(summary["statuses"].values()) == 100
    assert 100 * Decimal(summary["fee"]) <= summary["max_cost_fen"]
    assert set(summary["fields"]) == {"target", "max_rent", "commute", "rooms"}
    counts = Counter(summary["overall"])
    for key, n in (("fields", 100), ("groups", 80)):
        assert all(sum(row.values()) == n for row in summary[key].values())
        assert sum((Counter(row) for row in summary[key].values()), Counter()) == counts
    failed = summary["calls"] - summary["statuses"]["candidate"]
    assert counts["failed_blank"] + counts["failed_positive"] == 4 * failed
    positive = sum(counts[k] for k in ("hit", "wrong", "missing", "failed_positive"))
    print(
        name,
        "numeric hits",
        counts["hit"],
        "/",
        positive,
        "unexpected",
        counts["extra"],
    )
    return summary


def main():
    if not __debug__:
        raise ValueError("Run with asserts enabled.")
    cases = rows("../ui50/live/cases.jsonl")
    signature = sha256(
        json.dumps(cases, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
    assert (
        signature == "9e05d3cb97cd82cb76c34dbcf8c449b0c8d9072e64620fd7905b1a514292b785"
    )
    prior = [r for r in rows("../ui50/live/measurements.jsonl") if r["phase"] == "初测"]
    model, public, pairs = (
        rows("model50.jsonl"),
        rows("public100.jsonl"),
        rows("pair-fees.jsonl"),
    )
    assert (len(model), len(public), len(pairs)) == (100, 300, 50)
    assert [r["id"] for r in pairs] == [r["id"] for r in rows("../paired/cases.jsonl")]
    dev = rows("../development/turns.jsonl")
    new_fee = fee(pairs)
    for version in (5, 6, 7):
        current = (
            prior if version == 5 else [r for r in model if r["version"] == version]
        )
        assert len(current) == len(cases) == 50
        assert [(r["task"], r["id"]) for r in current] == [
            (r["task"], r["id"]) for r in cases
        ]
        extracted = [r for r in current if r["task"] == "requirements"]
        assert sum(r["fields"] for r in extracted) == 160
        hits = sum(r["fields"] - len(r["miss"]) for r in extracted)
        passed = sum(
            r["review1"] and r["review2"]
            for r in current
            if r["task"] != "requirements"
        )
        scored = [r for r in public if r["version"] == version]
        assert [r["id"] for r in scored] == [r["id"] for r in dev]
        assert Counter(r["scope"] for r in scored) == {
            "value": 48,
            "blank": 16,
            "limited": 34,
            "unsupported": 2,
        }
        correct = Counter(r["scope"] for r in scored if r["outcome"] == "correct")
        assert sum("risk_adopted" in r for r in scored) == 4
        risks = sum(r.get("risk_adopted", False) for r in scored)
        print(
            version,
            "hits",
            hits,
            "dual pass",
            passed,
            "public",
            dict(correct),
            "unsafe",
            risks,
        )
        if version > 5:
            new_fee += fee(scored) + fee(current)
    initial = independent("independent.json")
    baseline = independent("reference.json")
    revised = independent("comparison.json")
    assert (
        baseline["manifest_sha256"]
        == revised["manifest_sha256"]
        != initial["manifest_sha256"]
    )
    assert baseline["fee"] == revised["fee"]
    new_fee += Decimal(initial["fee"]) + Decimal(revised["fee"])
    assert (
        baseline["held"] == revised["held"]
        and revised["diagnostic"]
        and baseline["reference"]
    )
    held = Decimal(revised["held"])
    assert new_fee + held <= Decimal("1.50")
    print("Held separately", held)
    print(
        "550 new requests, estimated CNY",
        new_fee,
        "ledger total",
        new_fee + Decimal("0.283798"),
    )


if __name__ == "__main__":
    main()
