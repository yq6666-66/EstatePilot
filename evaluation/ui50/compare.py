"""Validate paired UI evidence. Never drop an incomplete case or select a best retry."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

GROUPS = dict(
    zip(
        "ABCDE",
        ["需求匹配", "手工建档", "窄屏跟进", "经理看板", "团队交接"],
        strict=True,
    )
)
IDS = [f"{letter}{i:02d}" for letter in GROUPS for i in range(1, 11)]
LABELS = {
    "cat": "提示与携猫结论矛盾",
    "rooms": "中文户型需重填",
    "tabs": "跟进标签被裁切",
    "badge": "待办计数不一致",
    "name": "撤回或退回后负责人看不到称呼",
    "reason": "退回人看不到自己填写的原因",
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checks(key, m):
    """Successful explicit checks only. Missing evidence must not count as a pass."""
    if key[0] == "A":
        return {
            "cat": "猫是否随住" not in m["hint"]
            and "猫会随住" in m["hint"]
            and "周末" in m["hint"]
        }
    if key in {"B01", "B02"}:
        return {"rooms": m["chinese"] == "两居优先"}
    if key[0] == "C":
        return {"tabs": not m["hidden"] and m["overflow"] == 0}
    if key == "E01":
        return {"badge": m["sidebar"] == m["total"] == 3}
    if key in {"E03", "E04", "E07", "E08"}:
        result = {"name": m["ownerName"] is True}
        if key in {"E04", "E08"}:
            result["reason"] = m["recipientReason"] is True
        return result
    return {}


def read_run(folder):
    expected = {k + "-1" for k in IDS}
    found = {p.name for p in folder.iterdir() if p.is_dir()}
    require(expected == found, f"{folder} missing/extra attempts {found ^ expected}")
    require(
        read_json(folder / "audit.json") == {g: [10, 10, 0] for g in GROUPS},
        "Unexpected trial / model counts",
    )
    rows = {}
    for key in IDS:
        sub = folder / (key + "-1")
        events = [
            json.loads(line)
            for line in (sub / "events.jsonl").read_text(encoding="utf8").splitlines()
        ]
        [start] = [x for x in events if x.get("stage") == "ready"]
        [end] = [x for x in events if x.get("stage") == "end"]
        require(start["id"] == key and end["ok"], f"{key} incomplete")
        require(
            all(
                "error" not in x and x.get("status", 200) < 400 and x.get("ok", True)
                for x in events
            ),
            f"{key} browser or request failure",
        )
        calls = Counter(x["path"] for x in events if x.get("method") == "POST")
        require(calls["/api/v1/portal/guest"] == 1, f"{key} guest count")
        require(
            not any("/models/" in url for url in calls), f"{key} external model request"
        )
        metrics = end.get("metrics", {})
        confirmations = calls["/api/v1/actions/OP/confirm"]
        expected_confirm = (
            0
            if key[0] == "D"
            else ({"E07": 4, "E08": 4, "E10": 1}.get(key, 2) if key[0] == "E" else 1)
        )
        require(
            confirmations == expected_confirm,
            f"{key} confirmation count {confirmations}",
        )
        if key in {"E04", "E08"}:
            require(
                metrics["senderReason"] is True, f"{key} reason missing from sender"
            )
        rows[key] = {
            "scenario": end["scenario"],
            "version": start["version"],
            "initial": start["viewport"],
            "viewport": end["finalViewport"],
            "observed": end["observed"],
            "confirmations": confirmations,
            "screenshots": len(list(sub.glob("*.png"))),
            "issues": end["issues"],
            "metrics": metrics,
            "flags": [LABELS[k] for k, v in checks(key, metrics).items() if not v],
        }
    return rows


def summarize(rows):
    flags = Counter(v for row in rows.values() for v in row["flags"])
    return {
        "completed": len(rows),
        "unaffected": sum(not row["flags"] for row in rows.values()),
        "affected": sum(bool(row["flags"]) for row in rows.values()),
        "occurrences": flags.total(),
        "by_issue": {name: flags[name] for name in LABELS.values()},
        "by_role": {
            group: sum(bool(rows[k]["flags"]) for k in IDS if k.startswith(group))
            for group in GROUPS
        },
        "all_checks_clear": sum(not row["issues"] for row in rows.values()),
        "confirmations": sum(r["confirmations"] for r in rows.values()),
        "screenshots": sum(r["screenshots"] for r in rows.values()),
    }


def compare(before, after, out):
    a, b = read_json(before / "config.json"), read_json(after / "config.json")
    require(
        a["runner"] == b["runner"] and a["firstPort"] == b["firstPort"],
        "Test runner or environment differs",
    )
    old, new = read_run(before), read_run(after)
    details = []
    for k in IDS:
        left, right = old[k], new[k]
        for field in (
            "scenario",
            "version",
            "initial",
            "viewport",
            "confirmations",
            "observed",
        ):
            require(left[field] == right[field], f"{k} differs in {field}")
        size = left["viewport"]
        details.append(
            [
                k,
                GROUPS[k[0]],
                left["scenario"],
                f"{size['width']}×{size['height']}",
                "完成",
                "完成",
                *[" / ".join(row["flags"]) or "无" for row in (left, right)],
                *[" / ".join(row["issues"]) or "无" for row in (left, right)],
                left["observed"],
                left["confirmations"],
            ]
        )
    out.mkdir(parents=True, exist_ok=False)
    result = {"before": summarize(old), "after": summarize(new)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    result["cases"] = {k: {"before": old[k], "after": new[k]} for k in IDS}
    result["config"] = {"before": a, "after": b}
    (out / "paired.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8"
    )
    with (out / "paired.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            [
                "样本",
                "角色",
                "任务",
                "操作视口",
                "修复前",
                "修复后",
                "原六项问题·前",
                "原六项问题·后",
                "全部观察·前",
                "全部观察·后",
                "两版核验结果",
                "每版确认请求数",
            ]
        )
        writer.writerows(details)
    if any(row["issues"] or row["flags"] for row in new.values()):
        raise SystemExit("Unresolved issues. Inspect paired.json.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("before", "after", "out"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    compare(args.before, args.after, args.out)
