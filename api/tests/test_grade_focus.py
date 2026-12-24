"""Public examples and hand-written changes only. No recorded responses or services."""

import json
import runpy
from pathlib import Path

import pytest

from app.ai.evidence import review_candidate

HERE = Path(__file__).resolve().parents[2] / "evaluation"
grader = runpy.run_path(str(HERE / "grade_focus.py"))
questions = grader["read_rows"](HERE / "development/turns.jsonl")
labels = grader["read_rows"](HERE / "development/focus.jsonl")


def record(key, **changes):
    source = "\n".join(questions[key]["turns"])
    raw = {
        "changes": {name: value for name, (value, _) in changes.items()},
        "evidence": {name: quote for name, (_, quote) in changes.items()},
        "questions": [],
    }
    return {"id": key, "status": "candidate", "candidate": review_candidate(json.dumps(raw), source, {})}


def assess(row):
    key = row["id"]
    return grader["assess"](labels[key], "\n".join(questions[key]["turns"]), row)


def test_fixed_denominators_and_gate_diagnostic():
    records = {key: record(key) for key in questions}
    report = grader["grade"](records, details=True)
    groups = report["by_scope"]
    assert groups["value"]["planned"] == groups["value"]["omitted"] == 48
    assert groups["blank"]["planned"] == groups["blank"]["correct"] == 16
    assert groups["limited"]["undetermined"] == 34
    assert groups["unsupported"]["undetermined"] == 2
    assert report["overall"]["correct"] == 16
    assert report["gate_blocked"]["planned"] == 0
    assert not any(r["gate_blocked"] for r in report["details"])
    assert grader["blocked_by_gate"](labels["A03"], "单程骑车到北区。")
    assert grader["blocked_by_gate"](labels["A12"], "步行到园区十分钟以内，最高 3300。")


def test_partial_run_statuses_and_no_response_text_in_output():
    rows = {
        "A01": {"status": "invalid", "candidate": None},
        "A02": {"status": "not_started", "candidate": None},
        "A03": {"status": "pending", "candidate": None},
        "D04": record("D04", cat=(False, "不带猫")),
        "B11": {"status": "failed", "candidate": None},
    }
    report = grader["grade"](rows, details=True)
    counts = report["overall"]
    assert counts["failed"] == 2
    assert counts["correct"] == counts["not_started"] == counts["pending"] == counts["candidates"] == 1
    assert counts["no_record"] == 95
    assert report["by_scope"]["blank"]["correct"] == 0
    assert "不带猫" not in json.dumps(report, ensure_ascii=False)


@pytest.mark.parametrize(
    "key,changes,expected",
    [
        ("A01", {"rooms": (3, "必须是三居")}, "wrong"),
        ("A01", {"rooms": (3, "必须是三居"), "rooms_required": (True, "必须是三居")}, "correct"),
        ("C02", {"rooms": (2, "两居比较理想")}, "correct"),
        ("A11", {"viewing": ("周六下午两点", "这周六下午两点")}, "correct"),
        ("A11", {"viewing": ("下午两点", "这周六下午两点")}, "undetermined"),
        ("A20", {"transport": ("开车", "平时开车往返")}, "correct"),
        ("C13", {"area": ("松石区或东林区", "松石区或东林区")}, "correct"),
        ("C13", {"area": ("松石区", "松石区")}, "wrong"),
        ("D13", {"move_in": ("一月八号入住", "一月八号入住")}, "correct"),
        ("E07", {"rooms": (1, "只接受一居")}, "undetermined"),
    ],
)
def test_focus(key, changes, expected):
    assert assess(record(key, **changes))["outcome"] == expected


@pytest.mark.parametrize(
    "key,field,value,quote,expected",
    [
        ("D03", "area", "云港区", "优先找云港区", "omitted"),
        ("D15", "max_rent", 4000, "最多四千", "omitted"),
        ("E01", "rooms", 3, "问三居的价钱", "correct"),
    ],
)
def test_rejected_value_and_previously_accepted_wrong_answer(key, field, value, quote, expected):
    row = record(key, **{field: (value, quote)})
    assert assess(row)["outcome"] == expected
    assert field in row["candidate"]["unverified"]
    # Historical records are already through the gate. The grader must still detect those errors.
    candidate = row["candidate"]
    candidate["unverified"].remove(field)
    candidate["profile"][field] = value
    candidate["evidence"][field] = quote
    assert assess(row)["outcome"] == "wrong"


def test_only_cited_values_count():
    row = record("A03", commute=(25, "单程骑车"))
    assert assess(row)["unverified"]
    row["candidate"]["profile"]["commute"] = 25
    assert assess(row)["outcome"] == "omitted"
    row = record("B19")
    row["candidate"]["profile"]["cat"] = False
    assert assess(row)["outcome"] == "correct"


def test_reject_inconsistent_inputs(tmp_path):
    path = tmp_path / "input.jsonl"
    path.write_text((json.dumps(record("A01")) + "\n") * 2, encoding="utf-8")
    with pytest.raises(ValueError, match="重复"):
        grader["read_rows"](path)
    with pytest.raises(ValueError, match="题号"):
        grader["grade"]({"unknown": record("A01")})
    with pytest.raises(ValueError):
        assess(record("A01") | {"status": "invalid"})
    with pytest.raises(TypeError):
        assess(record("A01") | {"candidate": None})
    with pytest.raises(ValueError):
        assess(record("A01", rooms=(3, "三居")) | {"id": "A02"})
