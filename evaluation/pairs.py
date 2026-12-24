"""Recompute paired timing results locally. Only study codes and adjudicated counts are accepted."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from statistics import median

COLUMNS = {"code", "batch", "arm", "mode", "state", "ms", "errors", "critical"}
MODES = {"manual": {"manual"}, "assisted": {"live", "fallback", "blocked"}}
STATES = {"saved", "failed", "pending", "excluded"}


def aggregate(rows):
    people = {}
    batch = None
    states = Counter()
    for i, row in enumerate(rows, 1):
        if (
            not isinstance(row, dict)
            or row.keys() != COLUMNS
            or not all(
                isinstance(row[k], str) and re.fullmatch("[A-Za-z0-9_-]{1,32}", row[k])
                for k in ("batch", "code", "arm", "mode", "state")
            )
        ):
            raise ValueError(f"第 {i} 行字段或代号不符合约定")
        batch = batch or row["batch"]
        if row["batch"] != batch:
            raise ValueError("一次只处理一个批次")
        arm, mode, state = row["arm"], row["mode"], row["state"]
        if (
            state not in STATES
            or mode not in MODES.get(arm, set())
            or (mode == "blocked" and state != "excluded")
        ):
            raise ValueError(
                "只允许手工、真实模型、真实尝试后转手工或未获放行的排除记录"
            )
        if type(row["ms"]) is not int or row["ms"] <= 0:
            raise ValueError("耗时使用正整数毫秒，全程计时")
        if state == "saved":
            if (
                type(row["errors"]) is not int
                or not 0 <= row["errors"] <= 11
                or type(row["critical"]) is not bool
            ):
                raise ValueError("首份定稿需要核分及严重错误标记")
        elif row["errors"] is not None or row["critical"] is not None:
            raise ValueError("无定稿时不得填入质量成绩")
        pair = people.setdefault(row["code"], {})
        if arm in pair:
            raise ValueError("同一人同一方式不能重复计分")
        pair[arm] = row
        states[state] += 1
    valid = [
        (p["manual"], p["assisted"])
        for p in people.values()
        if len(p) == 2 and all(r["state"] == "saved" for r in p.values())
    ]
    n = len(valid)
    report = {
        "participants": len(people),
        "pairs": n,
        "rounds": dict(states),
        "unpaired": len(people) - n,
        "fallback_rounds": sum(
            r["mode"] == "fallback" for p in people.values() for r in p.values()
        ),
        "time_reduction": None,
        "criteria_met": None,
    }
    if not n:
        return report
    a = sum(x["ms"] for x, _ in valid)
    b = sum(y["ms"] for _, y in valid)
    deltas = [x["ms"] - y["ms"] for x, y in valid]
    errors = [sum(p[i]["errors"] for p in valid) for i in (0, 1)]
    critical = sum(y["critical"] for _, y in valid)
    report.update(
        manual_total_ms=a,
        assisted_total_ms=b,
        manual_mean_ms=a / n,
        assisted_mean_ms=b / n,
        time_reduction=(a - b) / a,
        median_personal_reduction=median(1 - y["ms"] / x["ms"] for x, y in valid),
        median_delta_ms=median(deltas),
        min_delta_ms=min(deltas),
        max_delta_ms=max(deltas),
        core_fields_per_arm=n * 11,
        manual_errors=errors[0],
        assisted_errors=errors[1],
        manual_error_rate=errors[0] / (n * 11),
        assisted_error_rate=errors[1] / (n * 11),
        assisted_critical=critical,
        criteria_met=(5 * (a - b) >= 2 * a and errors[1] <= errors[0] and critical == 0)
        if n >= 5 and not states["pending"]
        else None,
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="仅复算已审阅的同批次成对用时，不验证人员身份或同意记录。"
    )
    parser.add_argument("records", type=Path)
    args = parser.parse_args()
    records = [
        json.loads(x)
        for x in args.records.read_text(encoding="utf-8-sig").splitlines()
        if x.strip()
    ]
    print(json.dumps(aggregate(records), ensure_ascii=False, indent=2))
