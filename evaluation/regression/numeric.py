"""Offline, anonymous numeric scores. No human adjudication or profile updates."""

import json
import sys
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "api"))

FIELDS = ("target", "max_rent", "rooms", "commute")


def classify(expected, actual, usable):
    if expected is not None:
        if actual is None:
            return "missing" if usable else "failed_positive"
        return "hit" if expected == actual else "wrong"
    if not usable:
        return "failed_blank"
    return "blank" if actual is None else "extra"


def evaluate(directory, *, reference=False, diagnostic=False):
    from app.ai.evaluation_inputs import (
        MODEL_KEY,
        VERSION,
        check_freeze,
        inspect_cases,
        parse,
        private_directory,
        read_private,
    )

    directory = private_directory(directory)
    summary, questions = inspect_cases(directory)
    manifest, digest = check_freeze(directory, summary)
    outputs = [
        parse(row) for row in read_private(directory, "results.jsonl").splitlines()
    ]
    seen = set()
    charge = Decimal(0)
    held = Decimal(0)
    times = []
    for item, output in zip(questions, outputs, strict=True):
        receipt = output["receipt"]
        timeout = diagnostic and receipt["status"] == "timeout"
        if timeout:
            if receipt["charged"] is not None or Decimal(receipt["held"]) != Decimal(
                summary["per_call_max_cny"]
            ):
                raise ValueError("超时预留金额不匹配")
            held += Decimal(receipt["held"])
        else:
            if (
                receipt["status"] not in {"candidate", "invalid"}
                or Decimal(receipt["held"]) != 0
                or Decimal(receipt["charged"]) * 1000000
                != 2 * receipt["input_tokens"] + 8 * receipt["output_tokens"]
            ):
                raise ValueError("费用未结算或不匹配")
            charge += Decimal(receipt["charged"])
        if (
            output["id"] != item.id
            or output["manifest_sha256"] != digest
            or output["state"]
            != {"candidate": "first", "invalid": "failed", "timeout": "timeout"}[
                receipt["status"]
            ]
            or receipt["id"] in seen
            or receipt["model"] != MODEL_KEY
            or receipt["version"] != VERSION
            or receipt["task"] != "requirements"
            or receipt["case_id"] != item.fingerprint
        ):
            raise ValueError("回执重复、未结算或不匹配")
        seen.add(receipt["id"])
        times.append(receipt["elapsed_ms"])
        candidate = output.get("candidate")
        if (output["state"] == "first") != isinstance(candidate, dict):
            raise ValueError("候选状态不匹配")
        if reference and candidate is not None:
            candidate = output["reference"]
        if candidate and any(
            not q or q not in item.source for q in candidate["evidence"].values()
        ):
            raise ValueError("引文无法定位")
    if manifest.max_cost_fen and (charge + held) * 100 > manifest.max_cost_fen:
        raise ValueError("费用超出批次额度")
    rubric = read_private(directory, "rubric.jsonl")
    if sha256(rubric).hexdigest() != manifest.rubric_sha256:
        raise ValueError("评分口径发生变化")
    labels = [parse(row) for row in rubric.splitlines()]
    if Counter(x["group"] for x in labels) != manifest.group_counts:
        raise ValueError("题型数量变化")
    counts = {field: Counter() for field in FIELDS}
    groups = {group: Counter() for group in manifest.group_counts}
    for label, output in zip(labels, outputs, strict=True):
        if (
            label["id"] != output["id"]
            or label["paths"] != list(FIELDS)
            or label["expected"].keys() - set(FIELDS)
        ):
            raise ValueError("题序或评分字段有变")
        c = output.get("reference" if reference else "candidate")
        for key in FIELDS:
            value = c["profile"][key] if c and key in c["evidence"] else None
            gold = label["expected"].get(key)
            if gold and (gold["status"] != "numeric" or type(gold["value"]) is not int):
                raise ValueError("非数值口径")
            if value is not None and type(value) is not int:
                raise ValueError("低置信字段或非数值")
            state = classify(gold["value"] if gold else None, value, c is not None)
            counts[key][state] += 1
            groups[label["group"]][state] += 1
    return {
        "manifest_sha256": digest,
        "contract": manifest.contract,
        "calls": len(times),
        "statuses": dict(Counter(x["receipt"]["status"] for x in outputs)),
        "fee": str(charge),
        "held": str(held),
        "diagnostic": diagnostic,
        "reference": reference,
        "max_cost_fen": manifest.max_cost_fen,
        "p50_ms": sorted(times)[(len(times) - 1) // 2],
        "p95_ms": sorted(times)[(95 * len(times) - 1) // 100],
        "fields": counts,
        "groups": groups,
        "overall": sum(counts.values(), Counter()),
    }


if __name__ == "__main__":
    try:
        data = evaluate(
            Path(sys.argv[1]),
            reference="--reference" in sys.argv,
            diagnostic="--diagnostic" in sys.argv,
        )
        print(json.dumps(data, ensure_ascii=False, indent=2))
    except (
        ValueError,
        TypeError,
        KeyError,
        OSError,
        IndexError,
        ArithmeticError,
        AttributeError,
    ):
        sys.exit("请核对私有评分副本、冻结清单及完整已结算回执。")
