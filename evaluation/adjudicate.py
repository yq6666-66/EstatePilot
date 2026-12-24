"""Join completed private receipts with a frozen rubric and human semantic decisions offline."""

import argparse
import json
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "api")]


def _index(raw):
    from app.ai.evaluation_inputs import parse

    rows = [parse(line) for line in raw.decode("utf-8-sig").splitlines()]
    indexed = {row["id"]: row for row in rows}
    if len(indexed) != len(rows):
        raise ValueError("记录编号重复。")
    return indexed


def adjudicate(directory: Path) -> dict:
    from app.ai.evaluation_inputs import (
        MODEL_KEY,
        TASK,
        VERSION,
        check_freeze,
        inspect_cases,
        private_directory,
        read_private,
    )
    from score import score

    directory = private_directory(directory)
    summary, questions = inspect_cases(directory)
    frozen, digest = check_freeze(directory, summary)
    ids = {q.id for q in questions}
    results = _index(read_private(directory, "results.jsonl"))
    if ids != results.keys():
        raise ValueError("生成记录不全。")
    receipts = set()
    for question in questions:
        row = results[question.id]
        if row["manifest_sha256"] != digest:
            raise ValueError("批次不符。")
        if row["state"] == "not_started":
            if "receipt" in row or "candidate" in row:
                raise ValueError("未启动记录不符。")
            continue
        receipt = row["receipt"]
        status = receipt["status"]
        expected_state = {"candidate": "first", "timeout": "timeout"}.get(
            status, "failed"
        )
        if (
            receipt["id"] in receipts
            or receipt["case_id"] != question.fingerprint
            or receipt["model"] != MODEL_KEY
            or receipt["version"] != VERSION
            or receipt["task"] != TASK
            or status
            not in {
                "candidate",
                "timeout",
                "invalid",
                "failed",
                "unknown_usage",
                "withheld",
            }
            or row["state"] != expected_state
            or ("candidate" in row) != (status == "candidate")
        ):
            raise ValueError("回执不符或任务待核。")
        receipts.add(receipt["id"])
    # Only a complete generation snapshot can open the separately held, normalized rubric.
    rubric_raw = read_private(directory, "rubric.jsonl")
    if sha256(rubric_raw).hexdigest() != frozen.rubric_sha256:
        raise ValueError("评分口径与冻结摘要不符。")
    rubric = _index(rubric_raw)
    groups = Counter(row["group"] for row in rubric.values())
    if (
        ids != rubric.keys()
        or any(
            row.keys() != {"id", "group", "paths", "expected"}
            for row in rubric.values()
        )
        or groups != frozen.group_counts
    ):
        raise ValueError("评分题目、分组或结构不符。")
    usable = {key for key, row in results.items() if row["state"] == "first"}
    reviews = _index(read_private(directory, "reviews.jsonl")) if usable else {}
    if reviews.keys() != usable:
        raise ValueError("逐题登记人工语义判定，不能省略有首稿的题。")

    records = []
    for key, item in rubric.items():
        row = {**item, "state": results[key]["state"]}
        if key in reviews:
            decision = reviews[key]
            if (
                decision.keys() - {"id", "receipt_id", "draft", "review", "final"}
                or decision["receipt_id"] != results[key]["receipt"]["id"]
            ):
                raise ValueError("人工判定与回执不一致。")
            row.update(
                draft=decision["draft"], review=decision.get("review", "no_final")
            )
            if "final" in decision:
                row["final"] = decision["final"]
        records.append(row)
    report = score(records)
    with (directory / "records.jsonl").open("x", encoding="utf-8") as output:
        for row in records:
            output.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="离线复算人工核对后的正式记录。")
    parser.add_argument("directory", type=Path)
    try:
        print(
            json.dumps(
                adjudicate(parser.parse_args().directory), ensure_ascii=False, indent=2
            )
        )
    except (ValueError, TypeError, KeyError, OSError, AttributeError, RecursionError):
        sys.exit("复算未完成，请核对私有目录的清单、回执、冻结评分口径和人工判定。")
