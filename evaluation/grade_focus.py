"""Recheck one suggested focus per public development case, never a holdout score.

Input is JSONL of {id, status, candidate} after center.validate_candidate.
Use the same evidence rules as the run when interpreting the gate diagnostic.
No model calls, service imports, raw text, or candidate values in the report.
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "api"))

# Phrases registered from the public questions at their published reference date.
# A phrase must include the day AND the time for a definite viewing.
PHRASES = {
    "2027-03-01": "三月一日",
    "2026-12-29": "下周二",
    "2027-01-08": "一月八号",
    "2026-12-26T14:00:00+08:00": "周六下午两点",
    "2026-12-24T18:30:00+08:00": "周四晚上六点半",
    "2026-12-27T09:00:00+08:00": "周日上午九点",
    "驾车": "开车",
}
ALTERNATIVES = {
    "A09": "公交",
    "D03": "云港区",
    "D07": "开车",
    "D13": "一月一号",
    "D17": "周六中午",
    "D19": "东站",
}
SCOPES = ("value", "blank", "limited", "unsupported")
OUTCOMES = ("correct", "wrong", "omitted", "failed", "undetermined", "not_started", "pending", "no_record")


def read_rows(path):
    rows = {}
    with Path(path).open(encoding="utf-8-sig") as stream:
        for n, line in enumerate(stream, 1):
            record = json.loads(line)
            key = record.get("id") if isinstance(record, dict) else None
            if not isinstance(key, str) or not key or key in rows:
                raise ValueError(f"第 {n} 行题号缺失或重复")
            rows[key] = record
    if not rows:
        raise ValueError("输入为空")
    return rows


def scope(focus):
    if focus["field"] == "metro_m":
        return "unsupported"
    if focus["status"] == "missing":
        return "blank"
    if focus["value"] is None or (focus["status"] == "negated" and focus["field"] != "cat"):
        return "limited"
    return "value"


def blocked_by_gate(focus, source):
    """One-sided test. Finding a substring doesn't prove the entire draft can pass."""
    from app.ai.evidence import _supported

    field, value = focus["field"], focus["value"]
    if scope(focus) != "value" or isinstance(value, (str, list)):
        return False

    def possible(name, target):
        return any(
            _supported(name, target, source[i:j], source)
            for i in range(len(source))
            for j in range(i + 1, len(source) + 1)
        )

    # The only positive conditional case needs this stated base cap too.
    if focus["id"] == "A12" and not possible("max_rent", 3100):
        return True
    if field == "rooms" and focus["status"] == "required" and not possible("rooms_required", True):
        return True
    return not possible(field, value)


def compare(focus, profile, evidence):
    key, field, target = focus["id"], focus["field"], focus["value"]
    value = profile[field]
    if field == "rooms" and value == target:
        hard = "rooms_required" in evidence and profile["rooms_required"]
        if hard != (focus["status"] == "required"):
            return "wrong", "room_strength"
    if isinstance(target, list):
        # The public C13 asks for both options. Their order is immaterial.
        if value in target:
            return "wrong", "one_area_only"
        if value in ("或".join(target), "或".join(reversed(target))):
            return "correct", "both_areas"
        return "undetermined", "review_text"
    if isinstance(target, str):
        phrase = PHRASES.get(target, target)
        other = ALTERNATIVES.get(key)
        if other and other in value:
            if phrase in value:
                return "undetermined", "mixed_text"
            return "wrong", "old_or_excluded_value"
        if value == target or value == phrase:
            return "correct", "text"
        if field in {"move_in", "viewing"} and phrase in value:
            return "correct", "time_phrase"
        return "undetermined", "review_text"
    if value == target:
        return "correct", "value"
    return "wrong", "different_value"


def assess(focus, source, record):
    from app.domain import validate_profile

    if record is None:
        return {"outcome": "no_record"}
    status = record.get("status")
    if not isinstance(status, str) or not status.strip() or "candidate" not in record:
        raise ValueError("缺少 status 或 candidate")
    candidate = record["candidate"]
    if status != "candidate":
        if candidate is not None:
            raise ValueError("非候选状态必须搭配 null")
        if status in {"not_started", "excluded"}:
            return {"outcome": "not_started"}
        return {"outcome": "pending" if status == "pending" else "failed"}
    if not isinstance(candidate, dict) or not isinstance(candidate.get("profile"), dict):
        raise TypeError("缺少已验候选档案")
    profile = validate_profile(candidate["profile"])
    evidence, unverified = candidate.get("evidence"), candidate.get("unverified", [])
    if not isinstance(evidence, dict) or not isinstance(unverified, list):
        raise TypeError("引文或待核字段结构异常")
    for name, quote in evidence.items():
        if (
            profile.get(name) in (None, "")
            or name in unverified
            or not isinstance(quote, str)
            or not quote.strip()
            or quote not in source
        ):
            raise ValueError("候选引文与题面或已验档案不符")
    field, kind = focus["field"], scope(focus)
    quoted = field in evidence
    if kind in {"unsupported", "limited"}:
        outcome, reason = "undetermined", kind
    elif kind == "blank":
        outcome, reason = ("wrong", "unexpected_fill") if quoted else ("correct", "left_blank")
    elif not quoted:
        outcome, reason = "omitted", "no_cited_value"
    else:
        outcome, reason = compare(focus, profile, evidence)
    return {"outcome": outcome, "reason": reason, "quoted": quoted, "unverified": field in unverified}


def counts(rows):
    outcomes = Counter(item["outcome"] for item in rows)
    return {
        "planned": len(rows),
        "candidates": sum("quoted" in item for item in rows),
        "quoted": sum(item.get("quoted", False) for item in rows),
        "unverified": sum(item.get("unverified", False) for item in rows),
        **{name: outcomes[name] for name in OUTCOMES},
    }


def grade(records, details=False):
    questions = read_rows(HERE / "development/turns.jsonl")
    labels = read_rows(HERE / "development/focus.jsonl")
    if len(labels) != 100 or labels.keys() != questions.keys() or not records.keys() <= labels.keys():
        raise ValueError("仅接受与 100 条公开开发题对应的题号")
    rows = []
    for key, focus in labels.items():
        question = questions[key]
        source = "\n".join(question["turns"])
        try:
            result = assess(focus, source, records.get(key))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{key} 候选记录无效，请检查结构、引文和状态") from exc
        rows.append(
            {
                "id": key,
                "group": question["group"],
                "field": focus["field"],
                "scope": scope(focus),
                "gate_blocked": blocked_by_gate(focus, source),
                **result,
            }
        )
    report = {
        "scope": "公开开发题单考点复核，非独立评测。只核有引文的最终值，户型另核强度。",
        "denominators": (
            "value 和 blank 各以本组 planned 为分母，前者核值，后者核留空。"
            "limited 表达有限，unsupported 无字段，两组不判对错。"
            "可用候选缺少应提值计 omitted，失败单列。非标短语待人工核对。"
            "gate_blocked 是 value 子集，现行证据规则找不到支持目标值的连续片段。"
        ),
        "overall": counts(rows),
        "by_scope": {kind: counts([r for r in rows if r["scope"] == kind]) for kind in SCOPES},
        "by_group": {
            group: counts([r for r in rows if r["group"] == group])
            for group in sorted({r["group"] for r in rows})
        },
        "gate_blocked": counts([r for r in rows if r["gate_blocked"]]),
    }
    if details:
        report["details"] = rows
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="只复核公开开发题。输入为已验需求候选 JSONL。")
    parser.add_argument("results", type=Path)
    parser.add_argument("--details", action="store_true", help="列出题号和归类，不展示原话或候选值")
    args = parser.parse_args()
    try:
        print(json.dumps(grade(read_rows(args.results), args.details), ensure_ascii=False, indent=2))
    except (OSError, ValueError) as error:
        parser.error(str(error))
