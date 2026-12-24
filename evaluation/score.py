"""Offline, aggregate-only scoring of adjudicated semantic fields. No model imports."""

import argparse
import json
from collections import Counter
from pathlib import Path

CORE = frozenset(
    {
        "target",
        "max_rent",
        "rooms",
        "area",
        "metro",
        "destination",
        "transport",
        "commute",
        "move_in",
        "cat",
        "viewing",
    }
)
EXCEPTION = frozenset(f"exception.{name}" for name in ("max_rent", "destination", "transport", "minutes"))
ALL = CORE | EXCEPTION | {"cat_count", "follow_up_at"}
GROUPS = ("完整明确", "信息缺失", "模糊偏好", "多轮更正", "否定或冲突")
USABLE = {"first", "repaired"}
STARTED = USABLE | {"failed", "timeout", "pending"}


def _ratio(top: int, total: int) -> dict:
    return {"numerator": top, "denominator": total, "value": top / total if total else None}


def _same(left: object, right: object) -> bool:
    # Don't let Python's True == 1 turn a wrong field type into a correct one.
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
        right, sort_keys=True, allow_nan=False
    )


def _validate(row: dict) -> None:
    state = row["state"]
    if state not in STARTED | {"excluded", "not_started"} or row["group"] not in GROUPS:
        raise ValueError("任务状态或题型不在约定范围内。")
    if not row["id"] or not isinstance(row["id"], str):
        raise ValueError("缺少题号。")
    if (state in USABLE) != ("draft" in row):
        raise ValueError("首稿与任务状态不一致。")
    review = row.get("review")
    if state in USABLE:
        if review not in {"compared", "rejected", "no_final", "changed_input"}:
            raise ValueError("请声明首稿是否可参与复核对照。")
    elif review is not None:
        raise ValueError("无可用首稿，无法计算人工修改。")
    if (review == "compared") != ("final" in row):
        raise ValueError("可比定稿与人审状态不符。")
    paths = row["paths"]
    if not isinstance(paths, list) or len(set(paths)) != len(paths) or not set(paths) <= ALL or not paths:
        raise ValueError("请逐题登记参与判分的字段。")
    if set(paths) & EXCEPTION and not EXCEPTION <= set(paths):
        raise ValueError("请同时登记四项预算例外字段。")
    for record in (row["expected"], row.get("draft", {}), row.get("final", {})):
        if not isinstance(record, dict) or record.keys() - set(paths):
            raise ValueError("发现未登记的字段。")
        if any(not isinstance(v, dict) or not v.get("status") or "value" not in v for v in record.values()):
            raise ValueError("字段需同时标明语义类别和规范值。")
        if any(v["status"] == "missing" for v in record.values()):
            raise ValueError("未提及的字段须省略，不能算正例。")


def _fields(rows: list[dict], scope: frozenset[str]) -> dict:
    required = correct = missed = empty = invented = modified = comparable = 0
    for row in rows:
        if row["state"] not in STARTED:
            continue
        gold = row["expected"]
        draft = row.get("draft", {})
        final = row.get("final", {})
        for key in scope.intersection(row["paths"]):
            if key in gold:
                required += 1
                missed += key not in draft
                correct += key in draft and _same(gold[key], draft[key])
            elif "draft" in row:
                empty += 1
                invented += key in draft
            if "final" in row and (key in final or key in draft):
                comparable += 1
                modified += not _same(draft.get(key), final.get(key))
    return {
        "first_draft_accuracy": _ratio(correct, required),
        "missed": missed,
        "unsupported": _ratio(invented, empty),
        "editing": _ratio(modified, comparable),
    }


def _summarize(rows: list[dict]) -> dict:
    states = Counter(row["state"] for row in rows)
    reviews = Counter(
        ("empty_union" if r["review"] == "compared" and not (r["final"] or r["draft"]) else r["review"])
        for r in rows
        if r.get("review")
    )
    started = sum(states[k] for k in STARTED)
    usable = states["first"] + states["repaired"]
    exception_cases = [r for r in rows if r["state"] in STARTED and EXCEPTION <= r["expected"].keys()]
    exception_ok = sum(
        all(_same(r["expected"][k], r.get("draft", {}).get(k)) for k in EXCEPTION) for r in exception_cases
    )
    return {
        "planned": len(rows),
        "started": started,
        "states": dict(states),
        "reviews": dict(reviews),
        "first_usable": _ratio(states["first"], started),
        "eventually_usable": _ratio(usable, started),
        "review_coverage": _ratio(reviews["compared"], started),
        "exception_complete": _ratio(exception_ok, len(exception_cases)),
        "core": _fields(rows, CORE),
        "all": _fields(rows, ALL),
    }


def score(rows: list[dict]) -> dict:
    seen = set()
    for row in rows:
        _validate(row)
        if row["id"] in seen:
            raise ValueError("一题只能有一份主评分记录，请先合并重试。")
        seen.add(row["id"])
    if any(r["state"] == "pending" for r in rows):
        raise ValueError("仍有任务待核，不输出最终成绩。")
    return {
        "mode": "offline-adjudicated-fields",
        "overall": _summarize(rows),
        "groups": {group: _summarize([r for r in rows if r["group"] == group]) for group in GROUPS},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="本地复算已判定的字段差异，仅输出汇总。")
    parser.add_argument("records", type=Path, help="已去标识化、经复核的 JSONL 记录")
    records = parser.parse_args().records.read_text(encoding="utf-8").splitlines()
    print(json.dumps(score([json.loads(line) for line in records]), indent=2, ensure_ascii=False))
