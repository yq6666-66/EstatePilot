"""Audit 50 simulated paired entries without reading any session data or calling a model."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from statistics import median

TIMES = ("entry_ms", "review_ms", "save_ms", "ui_ms", "wall_ms", "transfer_ms", "total_ms")
CLOCKS = (*TIMES, "steps", "clicks", "fills", "edits", "first_correct", "final_correct")
BASE = {
    "rooms": None,
    "rooms_required": False,
    "max_rent": None,
    "target": None,
    "area": "",
    "move_in": "",
    "viewing": "",
    "cat": None,
    "cat_count": None,
    "metro": False,
    "exception": None,
    "commute": None,
    "destination": "",
    "transport": "",
}
FIELDS = {"rooms", "max_rent", "target", "area", "move_in", "viewing"}


def check(test, detail):
    if not test:
        raise ValueError(detail)


def read(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line]


def order(n):
    return ("manual", "live") if n % 2 else ("live", "manual")


def profile(gold, actual):
    # The form edits bedroom count and the required/preferred flag in one control.
    check(set(actual) == set(BASE), "档案字段不齐全")
    wrong = {k for k, v in gold.items() if type(actual[k]) is not type(v) or actual[k] != v}
    extra = {k for k in actual.keys() - gold.keys() if actual[k] != BASE[k]}
    return wrong, extra


def groups(paths):
    return {"rooms" if p == "rooms_required" else p for p in paths}


def compact(directory, sources_path):
    sources = read(sources_path)
    rounds = read(directory / "rounds.jsonl")
    audit = read(directory / "audit.jsonl")
    check(len(sources) == 50 and len(rounds) == 100, "样本或记录数量异常")
    check(
        audit[0]["stage"] == "start" and audit[0]["saved"] == 0 and audit[0]["remaining"] == 50,
        "缺少开始记录",
    )
    check(
        audit[-1]["stage"] == "verified" and audit[-1]["remaining"] == 0 and audit[-1]["saved"] == 100,
        "缺少回查记录",
    )
    check(not any(audit[-1][k] for k in ("blocked", "pageErrors", "httpErrors")), "存在浏览器异常")
    records = []
    for i, r in enumerate(rounds):
        s = sources[i // 2]
        check(r["id"] == s["id"] and r["confirmed"] == 1 and not r["uiDifferent"], "回执异常")
        check(
            s["task"] == "requirements"
            and "rooms_required" in s["expected"]
            and len(groups(s["expected"])) == 3,
            "标准答案结构错误",
        )
        check(s["expected"]["rooms_required"] == ("只接受" in s["text"]), "户型要求与原文不符")
        check(
            all(
                str(v) in s["text"] for k, v in s["expected"].items() if k not in ("rooms", "rooms_required")
            ),
            "原文无法定位预期值",
        )
        check(r["actions"][-2:] == ["click:preview", "click:confirm"], "缺少预览或确认")
        if r["arm"] == "manual":
            check(r["initial"] == BASE, "手工组初始值非空")
        else:
            check(type(r["origin_ms"]) is int and r["origin_ms"] >= 0, "未记录真实模型草稿生成时间")
        row = {"id": r["id"], "position": i % 2 + 1, "arm": r["arm"]}
        row.update({k: r[k] for k in TIMES})
        row.update(
            steps=r["steps"],
            clicks=sum(a.startswith("click:") for a in r["actions"]),
            fills=sum(a.startswith("fill:") for a in r["actions"]),
            edits=len(r["edits"]),
            operations="|".join(r["edits"]),
        )
        for stage, key in [("first", "initial"), ("final", "stored")]:
            wrong, extra = profile(s["expected"], r[key])
            check(wrong == set(r[stage]["different"]) and extra == set(r[stage]["extra"]), "双算不一致")
            check(r[stage]["exact"] == (not wrong and not extra), "完全匹配标记错误")
            row[stage + "_correct"] = 3 - len(groups(wrong))
            row[stage + "_different"] = "|".join(sorted(wrong))
            row[stage + "_extra"] = "|".join(sorted(extra))
        records.append(row)
    return records


def unpack(text):
    return text.split("|") if text else []


def summary(records):
    check(len(records) == 100, "应有 50 对记录")
    for i, r in enumerate(records):
        n = i // 2 + 1
        check(
            r["id"] == f"P{n:02}" and r["arm"] == order(n)[i % 2] and int(r["position"]) == i % 2 + 1,
            "配对或顺序错误",
        )
        for k in CLOCKS:
            v = float(r[k])
            check(0 <= v < 10_000_000, "负值或超出范围")
            r[k] = int(v) if v.is_integer() else v
        check(r["ui_ms"] == r["entry_ms"] + r["review_ms"] + r["save_ms"] > 0, "界面计时不一致")
        check(abs(r["total_ms"] - r["ui_ms"] - r["wall_ms"] - r["transfer_ms"]) < 1e-5, "总计时不一致")
        check(
            r["wall_ms"] > 0 if r["arm"] == "live" else r["wall_ms"] + r["transfer_ms"] == 0,
            "真实请求计时异常",
        )
        check(r["clicks"] + r["fills"] == r["steps"] >= 6, "操作数不一致")
        check(r["edits"] == len(unpack(r["operations"])), "修改数不一致")
        for op in unpack(r["operations"]):
            action, key = op.split(":")
            check(action in ("add", "change", "select", "remove") and key in BASE, "修改分类错误")
        for phase in ("first", "final"):
            errors = set(unpack(r[phase + "_different"]))
            check(
                groups(errors) <= FIELDS and set(unpack(r[phase + "_extra"])) <= BASE.keys(),
                "存在未识别的字段",
            )
            check(r[phase + "_correct"] == 3 - len(groups(errors)) >= 0, "字段计数错误")

    arms = {arm: [r for r in records if r["arm"] == arm] for arm in ("manual", "live")}
    result = {"pairs": 50, "simulated": True, "human_participants": 0, "expected_groups_per_arm": 150}
    for arm, rows in arms.items():
        data = {}
        for k in CLOCKS:
            values = [r[k] for r in rows]
            data[k] = {"total": sum(values), "mean": sum(values) / len(rows), "median": median(values)}
        for phase in ("first", "final"):
            data[phase + "_exact"] = sum(r[phase + "_correct"] == 3 and not r[phase + "_extra"] for r in rows)
            data[phase + "_extra"] = sum(len(unpack(r[phase + "_extra"])) for r in rows)
            data[phase + "_different"] = dict(
                Counter(path for r in rows for path in unpack(r[phase + "_different"]))
            )
        data["operations"] = dict(Counter(op for r in rows for op in unpack(r["operations"])))
        data["edited_cases"] = sum(bool(r["edits"]) for r in rows)
        result[arm] = data
    result["difference"] = {}
    for key in ("ui_ms", "total_ms", "steps"):
        deltas = [a[key] - b[key] for a, b in zip(arms["manual"], arms["live"], strict=True)]
        result["difference"][key] = {
            "manual_minus_live": sum(deltas),
            "median_manual_minus_live": median(deltas),
            "fraction_of_manual": sum(deltas) / result["manual"][key]["total"],
            "live_lower": sum(d > 0 for d in deltas),
            "tied": deltas.count(0),
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="本地配对结果目录或已导出的 paired.csv")
    parser.add_argument("--verify", action="store_true", help="只读核对公开题组、逐轮记录、明细表和汇总")
    args = parser.parse_args()
    src = args.source
    if args.verify:
        rows = compact(src, src / "cases.jsonl")
        result = summary(rows)
        with (src / "paired.csv").open(encoding="utf-8-sig", newline="") as inp:
            csv_rows = list(csv.DictReader(inp))
        check(summary(csv_rows) == result, "CSV 汇总不符")
        check(csv_rows == [{**r, "position": str(r["position"])} for r in rows], "CSV 明细不符")
        check(json.loads((src / "summary.json").read_text(encoding="utf-8-sig")) == result, "JSON 汇总不符")
    elif src.is_dir():
        rows = compact(src, src.parent / "pairs-cases.jsonl")
        result = summary(rows)
        with (src / "paired.csv").open("x", newline="", encoding="utf-8") as out:
            w = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
        with (src / "summary.json").open("x", encoding="utf-8") as out:
            json.dump(result, out, indent=2, ensure_ascii=False)
            out.write("\n")
    else:
        with src.open(encoding="utf-8-sig", newline="") as inp:
            result = summary(list(csv.DictReader(inp)))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
