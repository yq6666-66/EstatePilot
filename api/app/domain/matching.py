"""Hard constraints, missing evidence and preference ranking are independent."""

from fractions import Fraction

from .inventory import COMMUTE_VERSION, INVENTORY_VERSION, route
from .profile import validate_profile

RULE_VERSION = "rent-v1"
GROUPS = {"fit": 0, "verify": 1, "excluded": 2}


def _check_budget(p: dict, home: dict, conflicts: list, unknown: list, positives: list) -> None:
    limit = p["max_rent"]
    if limit is None:
        return
    rent = home["rent"]
    if rent <= limit:
        positives.append(f"月租在通常上限 {limit} 元内")
        return
    exc = p["exception"]
    if not exc or rent > exc["max_rent"]:
        upper = exc["max_rent"] if exc else limit
        conflicts.append(f"月租超过{'例外' if exc else '通常'}上限 {upper} 元")
        return
    dest, maximum = exc["destination"], exc["minutes"]
    if p["destination"] and dest != p["destination"]:
        unknown.append("目的地已变化，需重新确认步行例外")
        return
    minutes = route(home, dest, exc["transport"])
    if minutes is None:
        unknown.append(f"高于通常上限 {rent - limit} 元，缺少步行到{dest}的用时")
    elif minutes > maximum:
        conflicts.append(f"步行到{dest}需 {minutes} 分钟，超过例外条件 {maximum} 分钟")
    else:
        positives.append(f"步行到{dest} {minutes} 分钟，符合 {exc['max_rent']} 元预算例外")


def _preferences(p: dict, home: dict, minutes: int | None) -> tuple[list, list[str]]:
    parts, reasons = [], []
    if target := p["target"]:
        rent = home["rent"]
        part = 1 - Fraction(max(0, rent - target), target)
        parts.append(("rent", 30, max(0, part), rent))
        if rent == target:
            reasons.append("月租正好达到目标价")
        else:
            reasons.append(f"比目标价{'高' if rent > target else '低'} {abs(rent - target)} 元")
    if p["commute"] and p["destination"] and p["transport"]:
        part = None if minutes is None else min(1, Fraction(p["commute"], max(1, minutes)))
        parts.append(("commute", 25, part, minutes))
        reasons.append(
            f"{p['transport']}通勤 {minutes} 分钟"
            if minutes is not None
            else f"到{p['destination']}的{p['transport']}用时未知"
        )
    if p["metro"]:
        distance = home["metro_m"]
        part = None if distance is None else Fraction(1000, 1000 + distance)
        parts.append(("metro", 20, part, distance))
        reasons.append(f"距地铁站 {distance} 米" if distance is not None else "距站距离未知")
    if p["area"]:
        in_area = home["area"] in p["area"].replace("，", "、").replace(",", "、").split("、")
        parts.append(("area", 15, int(in_area), home["area"]))
        reasons.append("位于偏好区域" if in_area else "不在偏好区域")
    return parts, reasons


def _evaluate(p: dict, home: dict) -> tuple[tuple, dict]:
    conflicts, unknown, positives = [], [], []
    if not home["available"]:
        conflicts.append("房源已下架")
    wrong_layout = p["rooms_required"] and home["rooms"] != p["rooms"]
    if wrong_layout:
        conflicts.append(f"户型为 {home['rooms']} 居，不符合只看 {p['rooms']} 居的要求")
    if p["cat"] is True:
        if home["cat"] is False:
            conflicts.append("房东明确禁猫，与携猫入住冲突")
        elif home["cat"] is None:
            unknown.append("房东尚未确认能否养猫")
        else:
            positives.append("允许携猫入住")
    _check_budget(p, home, conflicts, unknown, positives)
    group = "excluded" if conflicts else "verify" if unknown else "fit"
    minutes = route(home, p["destination"], p["transport"])
    office = p["exception"]["destination"] if p["exception"] else p["destination"]
    walking = route(home, office, "步行")
    if p["destination"] and p["destination"] != office:
        walking = None

    reasons = conflicts + unknown
    detail = []
    raw_score = None
    if group == "fit":
        parts, preference_notes = _preferences(p, home, minutes)
        reasons = preference_notes + positives
        total = sum(weight for _, weight, _, _ in parts)
        if total:
            raw_score = Fraction(0)
            for field, weight, ratio, raw in parts:
                points = Fraction(weight * 100, total) * (ratio or 0)
                raw_score += points
                detail.append(
                    {
                        "field": field,
                        "weight": weight,
                        "raw": raw,
                        "unknown": ratio is None,
                        "points": round(float(points), 4),
                    }
                )
    # No preference ever outranks a hard conflict. Within the excluded group,
    # show active homes of the requested layout first to explain the conflict.
    order = (
        GROUPS[group],
        -raw_score if raw_score is not None else 0,
        not home["available"],
        wrong_layout,
        home["rent"],
        home["id"],
    )
    return order, {
        **home,
        "commute": minutes,
        "walk": walking,
        "group": group,
        "score": round(float(raw_score), 2) if raw_score is not None else None,
        "reasons": reasons or ["已满足现有条件，暂无可计分偏好"],
        "score_parts": detail,
        "rule_version": RULE_VERSION,
        "inventory_version": INVENTORY_VERSION,
        "commute_version": COMMUTE_VERSION,
    }


def match(profile: dict, listings: list[dict]) -> list[dict]:
    """Return a new projection. Neither trials nor explanations change inventory."""
    p = validate_profile(profile)
    ranked = [_evaluate(p, home) for home in listings]
    ranked.sort(key=lambda pair: pair[0])
    return [row for _, row in ranked]
