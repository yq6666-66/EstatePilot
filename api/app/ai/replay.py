"""Deterministic, disclosed example playback. Never infer on arbitrary input."""

from app.domain import validate_profile

FIRST = "我想在地铁附近租个两居室，预算三千左右，养了一只猫，希望通勤不要超过40分钟，周末可能有时间看房，但要等周五才能确定。"
UPDATE = "猫跟我一起住，只看两居。最多 3200 元。步行到云港中心如果不超过 15 分钟，3500 元也可以。"
METRO = "平时我坐地铁去云港中心上班。"
EXAMPLES = {
    "first": ("初次咨询", FIRST),
    "update": ("补充携猫与预算例外", UPDATE),
    "metro": ("确认通勤方式", METRO),
    "full": ("完整多轮对话", f"{FIRST}\n{UPDATE}\n{METRO}"),
}


def examples() -> list[dict]:
    return [{"id": key, "title": title, "text": text} for key, (title, text) in EXAMPLES.items()]


def replay(text: str, profile: dict) -> dict:
    sample_id = next((key for key, (_, content) in EXAMPLES.items() if text.strip() == content), None)
    if not sample_id:
        raise ValueError("回放仅支持内置示例，请切换手工录入或选择完整示例。")
    changes, evidence = {}, {}
    if sample_id in ("first", "full"):
        changes.update(
            target=3000,
            rooms=2,
            rooms_required=False,
            metro=True,
            cat_count=1,
            commute=40,
            viewing="周末待定，周五再确认",
        )
        evidence.update(
            target="预算三千左右",
            rooms="租个两居室",
            metro="地铁附近",
            cat_count="养了一只猫",
            commute="希望通勤不要超过40分钟",
            viewing="周末可能有时间看房，但要等周五才能确定",
        )
    if sample_id in ("update", "full"):
        changes.update(
            rooms=2,
            rooms_required=True,
            cat=True,
            max_rent=3200,
            exception={"destination": "云港中心", "transport": "步行", "minutes": 15, "max_rent": 3500},
        )
        evidence.update(
            rooms="只看两居",
            rooms_required="只看两居",
            cat="猫跟我一起住",
            max_rent="最多 3200 元",
            exception="步行到云港中心如果不超过 15 分钟，3500 元也可以",
        )
    if sample_id in ("metro", "full"):
        changes.update(destination="云港中心", transport="地铁")
        evidence.update(destination="云港中心", transport="坐地铁")
    proposed = validate_profile({**profile, **changes})
    questions = []
    if proposed["cat"] is None and proposed["cat_count"]:
        questions.append("小猫会一起入住吗？")
    if not proposed["transport"] or not proposed["destination"]:
        if proposed["exception"]:
            questions.append("您平时也去云港中心上班吗？通常乘什么交通工具？")
        else:
            questions.append("平时主要通勤到哪里，通常怎么过去？")
    if not proposed["max_rent"]:
        questions.append("月租最高可以接受多少？")
    if "待定" in proposed["viewing"]:
        questions.append("周五方便确认周末看房的具体时间吗？")
    if not proposed["move_in"]:
        questions.append("您希望什么时候入住？")
    return {"profile": proposed, "evidence": evidence, "questions": questions[:2], "mode": "replay"}
