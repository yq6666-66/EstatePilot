"""Hand-written candidates exercise the evidence gate without calling a provider."""

import json

import pytest

from app.ai.evidence import review_candidate
from app.ai.transfer import merge_candidate
from app.domain import validate_profile


def test_preference_and_background_do_not_become_filters():
    result = review("孩子在南区上学。想住东区。", area=("南区", "南区"))
    assert result["unverified"] == ["area"]
    result = review("三居最好，两居也行。", rooms=(2, "两居"))
    assert result["unverified"] == ["rooms"]
    result = review("理想月租是2600元，最多3000元。", target=(2600, "理想月租是2600元"))
    assert result["evidence"] == {"target": "理想月租是2600元"}


def review(source, current=None, **items):
    raw = {
        "changes": {field: value for field, (value, _) in items.items()},
        "evidence": {field: quote for field, (_, quote) in items.items()},
        "questions": [],
    }
    return review_candidate(json.dumps(raw), source, current or {})


@pytest.mark.parametrize(
    "source,items",
    [
        (
            "先只看两居。\n现在不限制卧室数量了，只要有两个卫生间。",
            {"rooms": (2, "两居"), "rooms_required": (True, "只看两居")},
        ),
        (
            "我只接受一居，另一个人只接受三居，还没谈拢。",
            {"rooms": (1, "一居"), "rooms_required": (True, "只接受一居")},
        ),
        ("三月底搬入。\n还是再等等，具体入住日期待定。", {"move_in": ("三月底", "三月底搬入")}),
        ("家里想四月搬，我六月才有空，时间还没统一。", {"move_in": ("四月", "四月")}),
        (
            "公司房补上限 3800，合同上限是 3400，我还得找人事核对。",
            {"max_rent": (3400, "上限是 3400")},
        ),
        ("通勤希望 45 分钟。\n通勤时长不限了。", {"commute": (45, "通勤希望 45 分钟")}),
        ("要住地铁附近。\n现在不要求靠近地铁。", {"metro": (True, "地铁附近")}),
    ],
)
def test_retracted_or_disputed_facts_remain_visible_for_review_even_when_omitted(source, items):
    base = validate_profile({"rooms": 4, "rooms_required": True, "max_rent": 3200, "move_in": "下半年"})
    for proposal in (items, {}):
        result = review(source, **proposal)
        assert not result["evidence"]
        assert set(items) <= set(result["unverified"])
        assert result["profile"] == validate_profile({})
        assert merge_candidate(base, result)["profile"] == base
        assert review(source, base, **proposal)["profile"] == base


@pytest.mark.parametrize(
    "field,old,new",
    [
        ("rooms", (1, "想租一居"), (3, "改为只看三居")),
        ("transport", ("开车", "开车上班"), ("地铁", "以后改坐地铁")),
        ("move_in", ("三月初", "三月初起租"), ("三月十号", "三月十号入住")),
        ("max_rent", (2900, "租金封顶 2900"), (2600, "房租本身最多 2600")),
        ("target", (2700, "目标每月 2700"), (2800, "目标改为 2800")),
        ("cat_count", (2, "有两只猫"), (1, "只带一只猫入住")),
        ("commute", (50, "单程 50 分钟"), (30, "单程必须控制在 30 分钟内")),
    ],
)
def test_replacement_needs_its_own_evidence(field, old, new):
    source = f"{old[1]}。\n{new[1]}。"
    stale = review(source, **{field: old})
    assert field in stale["unverified"] and not stale["evidence"]
    fresh = review(source, **{field: new})
    assert fresh["evidence"] == {field: new[1]}
    assert fresh["profile"][field] == new[0]


@pytest.mark.parametrize(
    "source,field,value,quote",
    [
        ("单程骑车不超过二十分钟", "commute", 20, "单程骑车不超过二十分钟"),
        ("单程公交通勤最多一小时", "commute", 60, "公交通勤最多一小时"),
        ("坐地铁到公司半小时能到", "commute", 30, "坐地铁到公司半小时能到"),
        ("上班路程尽量十五分钟", "commute", 15, "路程尽量十五分钟"),
        ("去公司骑行，一刻钟内", "commute", 15, "一刻钟内"),
        ("我在商场上班，开车半小时以内", "commute", 30, "开车半小时以内"),
        ("从家步行到学校十五分钟", "commute", 15, "步行到学校十五分钟"),
        ("坐公交到公司半小时，超过几分钟没关系", "commute", 30, "坐公交到公司半小时，超过几分钟没关系"),
        ("最多能租到每月4300元", "max_rent", 4300, "最多能租到每月4300元"),
        ("要两居和独立厨房", "rooms", 2, "两居"),
        ("楼下有地铁就更好了", "metro", True, "有地铁就更好了"),
        ("我没有打算养猫", "cat", False, "没有打算养猫"),
        ("不带任何宠物", "cat", False, "不带任何宠物"),
        ("按月折算后不能高于 2500", "max_rent", 2500, "不能高于 2500"),
        ("月租不要超过 2800，押金另算", "max_rent", 2800, "月租不要超过 2800"),
        ("月租可以到 4100，再多就不行", "max_rent", 4100, "月租可以到 4100，再多就不行"),
        ("月租大概 3100 上下", "target", 3100, "月租大概 3100 上下"),
        ("月租往 3000 靠一靠", "target", 3000, "月租往 3000 靠一靠"),
    ],
)
def test_cited_field_can_be_adopted(source, field, value, quote):
    result = review(source, **{field: (value, quote)})
    assert result["profile"][field] == value
    assert result["evidence"] == {field: quote}
    assert not result["unverified"]


@pytest.mark.parametrize(
    "source,field,value,quote",
    [
        ("去地铁站单程 20 分钟", "commute", 20, "单程 20 分钟"),
        ("到公交站单程 20 分钟", "commute", 20, "单程 20 分钟"),
        ("单程外卖配送 20 分钟", "commute", 20, "单程外卖配送 20 分钟"),
        ("骑车去地铁站，一刻钟内", "commute", 15, "一刻钟内"),
        ("下班后散步锻炼一刻钟", "commute", 15, "锻炼一刻钟"),
        ("通勤一小时一刻钟", "commute", 15, "一刻钟"),
        ("如果步行到公司一刻钟内，可以加价", "commute", 15, "步行到公司一刻钟内"),
        ("两居或三居都成", "rooms", 2, "两居"),
        ("至少需要两居", "rooms", 2, "两居"),
        ("一居两居都行", "rooms", 1, "一居"),
        ("开车到高速口最好十分钟", "commute", 10, "开车到高速口最好十分钟"),
        ("到公司坐车那一段最多30分钟", "commute", 30, "最多30分钟"),
        ("通勤一个半小时", "commute", 30, "通勤一个半小时"),
        ("通勤一个半小时", "commute", 30, "半小时"),
        ("通勤 120 分钟", "commute", 20, "20 分钟"),
        ("通勤一小时十五分钟", "commute", 60, "通勤一小时"),
        ("我带十一只猫", "cat_count", 1, "一只猫"),
        ("我没说必须三居", "rooms", 3, "三居"),
        ("我不想住地铁旁", "metro", True, "地铁旁"),
        ("我没说不带猫", "cat", False, "不带猫"),
        ("不是在机场上班", "destination", "机场", "机场"),
        ("不考虑坐公交", "transport", "公交", "公交"),
        ("房租不能低于 3100", "max_rent", 3100, "房租不能低于 3100"),
        ("车位月租上限 500 元", "max_rent", 500, "月租上限 500 元"),
        ("按月折算后不低于 2500", "max_rent", 2500, "不低于 2500"),
        ("每月房补目标 1000", "target", 1000, "目标 1000"),
        ("月租目标 2800 元，通常上限 3200 元", "max_rent", 2800, "目标 2800 元，通常上限 3200 元"),
        ("月租大概 2600 上下", "max_rent", 2600, "月租大概 2600 上下"),
        ("月租不要超过 13,200 元", "max_rent", 13, "月租不要超过 13"),
        ("物业费，最多 2600 元", "max_rent", 2600, "最多 2600 元"),
        ("房租上限 3100 元，前提是允许转租", "max_rent", 3100, "上限 3100 元"),
        ("如果有车位，房租上限可以到 4200 元", "max_rent", 4200, "上限可以到 4200 元"),
    ],
)
def test_short_quote_cannot_drop_subject_unit_or_negation(source, field, value, quote):
    result = review(source, **{field: (value, quote)})
    assert not result["evidence"]
    assert field in result["unverified"]


def test_three_price_roles_and_revocation_are_independent():
    source = "月租 2400 左右，基础预算 2600 封顶，步行至新城区十五分钟以内，最高 2900。"
    exception = {"destination": "新城区", "minutes": 15, "transport": "步行", "max_rent": 2900}
    items = {
        "target": (2400, "月租 2400 左右"),
        "max_rent": (2600, "基础预算 2600 封顶"),
        "exception": (exception, "步行至新城区十五分钟以内，最高 2900"),
    }
    assert review(source, **items)["profile"]["exception"] == exception
    revised = review(source + "\n昨天提到的加价条件取消了。", **items)
    assert revised["profile"]["target"] == 2400 and revised["profile"]["max_rent"] == 2600
    assert revised["profile"]["exception"] is None and revised["unverified"] == ["exception"]
    assert review(source, max_rent=(2900, "最高 2900"))["profile"]["max_rent"] is None


def test_conflicting_price_roles_do_not_discard_independent_fields():
    result = review(
        "目标月租 3800，房租不能超过 3300，想租两居。",
        target=(3800, "目标月租 3800"),
        max_rent=(3300, "房租不能超过 3300"),
        rooms=(2, "想租两居"),
    )
    assert result["evidence"] == {"rooms": "想租两居"}
    assert result["profile"] == validate_profile({"rooms": 2})
    assert set(result["unverified"]) == {"target", "max_rent"}


@pytest.mark.parametrize(
    "base,source,field,amount",
    [
        ({"target": 3300}, "租金上限 3100 元", "max_rent", 3100),
        ({"max_rent": 3000}, "租金目标 3200 元", "target", 3200),
    ],
)
def test_import_never_combines_a_conflicting_price_with_a_confirmed_one(base, source, field, amount):
    old = validate_profile(base)
    candidate = review(source + "，想租三居。", **{field: (amount, source)}, rooms=(3, "想租三居"))
    assert merge_candidate(validate_profile({}), candidate) == candidate
    imported = merge_candidate(old, candidate)
    assert imported["profile"] == old | {"rooms": 3}
    assert imported["evidence"] == {"rooms": "想租三居"}
    assert set(imported["unverified"]) == {"target", "max_rent"}
    assert any("目标租金高于通常上限" in question for question in imported["questions"])
    assert candidate["evidence"][field] == source
    assert not candidate["unverified"]


def test_import_cannot_keep_a_conditional_price_when_its_new_base_was_rejected():
    base = validate_profile({"target": 3100})
    exception = {"destination": "园区", "minutes": 10, "transport": "步行", "max_rent": 3300}
    candidate = review(
        "房租最高 2800，步行到园区十分钟以内，最高 3300。",
        max_rent=(2800, "房租最高 2800"),
        exception=(exception, "步行到园区十分钟以内，最高 3300"),
    )
    assert candidate["profile"]["exception"] == exception
    imported = merge_candidate(base, candidate)
    assert imported["profile"] == base
    assert not imported["evidence"]
    assert set(imported["unverified"]) == {"target", "max_rent", "exception"}


def test_hard_room_number_must_be_attached_to_the_requirement():
    source = "想住两居，必须是三居。"
    result = review(source, rooms=(2, "想住两居"), rooms_required=(True, source))
    assert result["profile"]["rooms"] == 2 and not result["profile"]["rooms_required"]
    assert result["unverified"] == ["rooms_required"]
    detached = review(source, rooms_required=(True, "必须是三居"))
    assert detached["unverified"] == ["rooms_required"]
    assert detached["evidence"] == {}
