import json

import pytest

from app.ai.center import validate_candidate
from app.ai.suggestion_review import review_hints


@pytest.mark.parametrize(
    "source,text,flag",
    [
        ("明天内部到期", "已逾期", True),
        ("尚未逾期", "已经逾期", True),
        ("未逾期", "是否已逾期", False),
        ("内部明早截止", "原文未标注逾期", False),
        ("没有未来预约", "无逾期标记", False),
        ("没有未来预约", "无内部期限或逾期标记", False),
        ("当天有提醒", "原文未登记逾期标记", False),
        ("已逾期", "跟进逾期待办", False),
        ("准备退回，客户未确认。", "对方已退回", True),
        ("取消接收确认，仍待接收。", "已接收客户", True),
        ("已撤回，准备重新提交", "上次已撤回", False),
    ],
)
def test_handover_hints_preserve_generated_prose(source, text, flag):
    raw = json.dumps({"suggestion": text, "evidence": [source]})
    candidate = validate_candidate("handover", raw, source)
    assert candidate["suggestion"] == text
    assert bool(candidate.get("review_hints")) == flag


def test_review_follow_up_recipient_and_grouping():
    assert not review_hints("follow_up", "下一步核实\n给客户的草稿　您什么时候方便？", "内部提醒")
    assert review_hints("follow_up", "下一步联系客户，内部仍待确认。", "内部提醒")
    assert review_hints("follow_up", "下一步核实\n给客户的草稿　您在到期前能回复吗？", "内部提醒")
    assert review_hints("advisor", "首套推荐", "第二套待核实")
    assert not review_hints("advisor", "首套推荐，第二套待核实", "第二套待核实")


def test_review_sequence_and_rent_arithmetic():
    follow_up = "下一步先向房东询价。给客户的草稿　请问您需要车位吗？"
    assert review_hints("follow_up", follow_up, "客户未说明是否需要车位")
    assert not review_hints("follow_up", follow_up, "已明确有停车需求")
    source = "目标月租约3000元，通常上限3300元。"
    assert review_hints("advisor", "月租3150元，未超目标价3000元。", source)
    assert review_hints("advisor", "月租3150元；符合上限，未超目标价3000元。", source)
    assert not review_hints("advisor", "月租3150元，不超过通常上限。", source)
    assert not review_hints("advisor", "月租3150元。下一套月租3000元，正好等于目标。", source)
