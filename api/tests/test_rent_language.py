import pytest

from app.ai.rent_evidence import supported_price


@pytest.mark.parametrize(
    "source,goal,cap",
    [
        ("每月房租希望二千八，最多三千二", 2800, 3200),
        ("目标每月两千四，通常上限两千八百元", 2400, 2800),
        ("按月算房租目标2500,最高2900元", 2500, 2900),
        ("月租理想是二千八。上限三千。", 2800, 3000),
        ("房租目标2600最高2900", 2600, 2900),
        ("月租目标2600,3000封顶", 2600, 3000),
    ],
)
def test_adjacent_prices_keep_their_roles(source, goal, cap):
    assert supported_price("target", goal, source, source)
    assert supported_price("max_rent", cap, source, source)
    assert not supported_price("max_rent", goal, source, source)
    assert not supported_price("target", cap, source, source)


def test_single_quote_can_inherit_the_previous_rent_subject():
    source = "想租两居，房租两千四左右，最多两千八。"
    assert supported_price("target", 2400, "房租两千四左右", source)
    assert supported_price("max_rent", 2800, "最多两千八", source)
    assert not supported_price("max_rent", 2008, "最多两千八", source)


@pytest.mark.parametrize(
    "source",
    [
        "押金每月最多两千八",
        "每月最多两千八，包含水电",
        "他每月最多两千八",
        "按月领补贴，每月最多两千八",
        "朋友说，每月最多两千八",
        "只要有电梯，每月最多两千八",
        "每月最多两千八，前提是精装修",
        "并非每月最多两千八",
        "每月最多两千八百五",
        "每月最多两千八。上限改成三千。",
        "每月最多两千八。每月最多两千八。",
        "每月最多两千八左右",
        "每月最多两千八万",
        "每月最多两千八？",
    ],
)
def test_quoted_price_is_rejected_in_unsafe_context(source):
    assert not supported_price("max_rent", 2800, "每月最多两千八", source)


def test_reject_incomplete_or_ambiguous_prices():
    assert not supported_price("target", 2400, "两千四", "月租目标两千四")
    assert not supported_price("target", 2400, "月租目标2400", "月租目标24000")
    assert not supported_price("max_rent", 2800, "最多两千八", "押金两千四，最多两千八")
    assert not supported_price("max_rent", 130, "每月最多130", "每月最多130,200元")
    assert not supported_price("target", 2400, "月租两千四", "月租两千四")
    assert not supported_price("target", 2400, "月租目标2400,上限2", "月租目标2400,上限2900")
    assert not supported_price("max_rent", 2800, "最多两千八", "如果可养猫，月租目标两千四。最多两千八")
    assert not supported_price("max_rent", 2800, "最多两千八", "月租目标三千。最多两千八")


def test_later_ceiling_replaces_the_old_ceiling_but_a_target_does_not():
    quote = "租金封顶 2900"
    assert not supported_price("max_rent", 2900, quote, quote + "。\n房租本身最多 2600。")
    assert supported_price("max_rent", 2900, quote, quote + "。\n房租目标 2600。")
    quote = "每月目标两千四"
    assert not supported_price("target", 2400, quote, quote + "。现在目标两千六。")
    assert supported_price("target", 2400, quote, quote + "。现在最多两千六。")
