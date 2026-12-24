"""Run the fully local regression checks. Never constructs a provider or opens a database."""

import json
import sys
from collections import Counter
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "api"))

GROUPS = ("完整明确", "信息缺失", "模糊偏好", "多轮更正", "否定或冲突")
STATES = {
    "fact",
    "preference",
    "required",
    "conditional",
    "missing",
    "negated",
    "pending",
    "unlimited",
    "conflict",
}


def check(ok: bool, description: str) -> None:
    if not ok:
        raise ValueError(f"离线检查失败，{description}")


def read_rows(file: str) -> dict:
    path = HERE / "development" / file
    records = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        check(row["id"] not in records, f"{file} 编号重复")
        records[row["id"]] = row
    return records


def check_examples() -> dict:
    from app.ai import examples, guard_text
    from app.domain import Profile

    questions = read_rows("turns.jsonl")
    answers = read_rows("focus.jsonl")
    check(questions.keys() == answers.keys(), "题目和考点编号未对齐")
    check(len(questions) == 100, "开发题数量变化")
    seen = {row["text"] for row in examples()}
    groups = Counter()
    for key, row in questions.items():
        turns, answer = row["turns"], answers[key]
        check(isinstance(turns, list) and bool(turns) and all(t.strip() for t in turns), key)
        check(row["group"] != "多轮更正" or len(turns) > 1, key)
        raw = "\n".join(turns)
        guard_text(raw)
        check(raw not in seen, f"{key} 题面重复")
        seen.add(raw)
        groups[row["group"]] += 1
        quote = answer["quote"]
        check(answer["field"] in Profile.model_fields or answer["field"] == "metro_m", key)
        check(answer["status"] in STATES, key)
        check((not quote) == (answer["status"] == "missing") and quote in turns[-1], f"{key} 缺少原文依据")
        if answer["status"] in {"missing", "pending", "unlimited", "conflict"}:
            check(answer["value"] is None, key)
    check(groups == Counter(dict.fromkeys(GROUPS, 20)), "题型分布变化")
    return {"unique_texts": len(questions), "focus_labels": len(answers), "by_group": groups}


def check_matching() -> dict:
    from app.ai import analyze, examples
    from app.domain import listings, match

    homes = listings()
    check(len(homes) == len({h["id"] for h in homes}) == 300, "房源数量或编号重复")
    check(len({tuple(v for k, v in h.items() if k != "id") for h in homes}) == 300, "同一单元多个编号")
    check(all(h["rent"] > 0 and h["size"] > 0 and h["rooms"] > 0 for h in homes), "租金或面积异常")

    texts = {r["id"]: r["text"] for r in examples()}
    draft = {}
    for key in ("first", "update", "metro"):
        result = analyze(texts[key], draft, "replay")
        check(all(q in texts[key] for q in result["evidence"].values()), "回放原话依据")
        draft = result["profile"]
    check(draft == analyze(texts["full"], {}, "replay")["profile"], "多轮回放与合并回放不同")
    results = match(draft, homes)
    top = [(h["id"], h["group"], h["score"]) for h in results[:4]]
    check(
        top
        == [
            ("B-107", "fit", 92.67),
            ("A-032", "fit", 91.11),
            ("C-156", "verify", None),
            ("D-084", "excluded", None),
        ],
        "三项偏好的排名或分组",
    )
    base = draft | {"destination": "", "transport": "", "exception": None}
    check([h["score"] for h in match(base, homes)[:2]] == [89.0, 86.67], "两项偏好的评分")
    check(not any(h["group"] == "fit" for h in match({"max_rent": 100}, homes)), "无解时放宽了条件")

    # A separate expectation table keeps the oracle independent of the matcher.
    expected = {
        3200: ["fit", "fit", "fit"],
        3201: ["verify", "fit", "excluded"],
        3500: ["verify", "fit", "excluded"],
        3501: ["excluded", "excluded", "excluded"],
    }
    tested = 0
    for rent, (i, walk), cat, rooms in product(
        expected, enumerate((None, 15, 16)), (True, None, False), (2, 3)
    ):
        group = expected[rent][i]
        if rooms != 2 or cat is False:
            group = "excluded"
        elif cat is None and group == "fit":
            group = "verify"
        home = homes[0] | {"rent": rent, "walk": walk, "cat": cat, "rooms": rooms, "commute": 8}
        row = match(draft, [home])[0]
        check(row["group"] == group, f"租金 {rent}，步行 {walk}，猫 {cat}，{rooms} 居")
        check((row["score"] is not None) == (group == "fit"), "分组和评分资格不符")
        tested += 1
    return {
        "inventory_size": len(homes),
        "full_sample": Counter(h["group"] for h in results),
        "decision_examples": top,
        "boundary_combinations": tested,
        "versions": {k: results[0][k] for k in ("rule_version", "inventory_version", "commute_version")},
    }


def check_scoring() -> str:
    # Reproduce §07's hypothetical six-task example, never count it as a live batch.
    if __package__:
        from .score import CORE, score
    else:
        from score import CORE, score

    target = {"status": "preference", "value": 3000}
    gold = {
        "target": target,
        "rooms": {"status": "required", "value": 2},
        "cat": {"status": "required", "value": True},
        "viewing": {"status": "pending", "value": None},
    }
    error = {"max_rent": {"status": "required", "value": 3200}}
    base = {"group": GROUPS[0], "paths": sorted(CORE), "expected": gold}
    normal = base | {"state": "first", "draft": gold, "review": "compared", "final": gold}
    rows = [
        base | {"id": "01", "state": "not_started"},
        base | {"id": "02", "state": "timeout"},
        normal | {"id": "03", "draft": gold | error | {"target": target | {"value": 2900}}},
        normal | {"id": "04", "draft": gold | error},
        normal | {"id": "05"},
        base | {"id": "06", "state": "repaired", "draft": gold, "review": "rejected"},
    ]
    exercise = score(rows)["overall"]
    expected = [
        (exercise["first_usable"], 3, 5),
        (exercise["eventually_usable"], 4, 5),
        (exercise["review_coverage"], 3, 5),
        (exercise["core"]["first_draft_accuracy"], 15, 20),
        (exercise["core"]["unsupported"], 2, 28),
        (exercise["all"]["editing"], 3, 14),
    ]
    for result, top, total in expected:
        check((result["numerator"], result["denominator"]) == (top, total), "第 07 项分母复算")
    check(exercise["core"]["missed"] == 4, "整份失败漏提")
    check(score([])["overall"]["core"]["editing"]["value"] is None, "空分母应待测")
    for batch in (rows + rows, [base | {"id": "07", "state": "pending"}]):
        try:
            score(batch)
        except ValueError:
            continue
        raise ValueError("重复题号或待核任务不能参与正式计分。")
    return "synthetic arithmetic only, passed"


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    report = {
        "mode": "offline-regression",
        "development_integrity": check_examples(),
        "matching": check_matching(),
        "scoring_fixture": check_scoring(),
        "model_calls": 0,
        "independent_cases_run": 0,
        "participants": 0,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
