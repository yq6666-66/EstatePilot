"""No network, no provider key. Simulate both sides of the evaluation adapter."""

import json
from dataclasses import replace
from decimal import Decimal

import httpx
import pytest

from app.ai.evidence import review_candidate
from app.ai.provider import ApprovedBatch, ProviderConfig
from app.ai.replay import EXAMPLES, replay

TURN = "我只看两居，月租三千左右。"
GOOD = {
    "changes": {"target": 3000, "rooms": 2, "rooms_required": True},
    "evidence": {"target": "三千左右", "rooms": "两居", "rooms_required": "只看两居"},
    "questions": [],
}


def settings(**overrides):
    base = ProviderConfig(
        endpoint="https://not-a-model.invalid/v1/chat/completions",
        model="local-contract",
        key="mock-credential",
        task_limit=3,
        batch_limit=5,
        batch_cost_limit=Decimal("2.50"),
        per_call_ceiling=Decimal("0.50"),
        currency="CNY",
        approved=True,
    )
    return replace(base, **overrides)


def stub(message):
    return httpx.Response(200, json={"choices": [{"message": message}], "usage": {"prompt_tokens": 23}})


def test_provider_gates_environment_credentials_and_input(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("AI_MODE", "live")
    with pytest.raises(ValueError):
        ApprovedBatch(settings(), {"id": TURN})
    monkeypatch.setenv("APP_ENV", "evaluation")
    monkeypatch.setenv("AI_MODE", "replay")
    with pytest.raises(ValueError):
        ApprovedBatch(settings(), {"id": TURN})
    monkeypatch.setenv("AI_MODE", "live")
    for config in (
        settings(approved=False),
        settings(key=""),
        settings(endpoint="http://not-a-model.invalid/"),
        settings(per_call_ceiling=Decimal(0)),
        settings(batch_limit=0),
    ):
        with pytest.raises(ValueError):
            ApprovedBatch(config, {"id": TURN})
    with pytest.raises(ValueError):
        ApprovedBatch(settings(), {"id": "本人手机号 138 0000 0000"})
    with pytest.raises(ValueError):
        ApprovedBatch(settings(), {"id": "客户 C-024，月租上限 3300 元"})


def test_approved_synthetic_task_tools_no_duplicate_request(monkeypatch):
    monkeypatch.setenv("APP_ENV", "evaluation")
    monkeypatch.setenv("AI_MODE", "live")
    requests = []

    def server(req):
        body = json.loads(req.content)
        assert "participant-code" not in str(body)
        assert "mock-credential" not in str(body)
        assert [t["function"]["name"] for t in body["tools"]] == [
            "get_customer_profile",
            "get_customer_history",
        ]
        requests.append(body)
        if len(requests) == 1:
            return stub({"tool_calls": [{"function": {"name": "get_customer_history", "arguments": "{}"}}]})
        assert body["messages"][-1]["role"] == "tool"
        return stub({"content": json.dumps(GOOD)})

    batch = ApprovedBatch(settings(), {"participant-code": TURN}, transport=httpx.MockTransport(server))
    with pytest.raises(ValueError):
        batch.run("not-reviewed")
    assert not batch.attempts
    result = batch.run("participant-code")
    assert result["profile"]["target"] == 3000
    assert not result["profile"]["max_rent"]
    with pytest.raises(ValueError):
        batch.run("participant-code")
    assert len(requests) == 2
    assert [a["state"] for a in batch.attempts] == ["tool_call", "candidate"]
    assert batch.attempts[0]["tools"] == ["get_customer_history"]
    assert batch.reserved == Decimal(1)
    assert "mock-credential" not in str(batch.attempts)


@pytest.mark.parametrize(
    "task_limit,expected",
    [(2, ["connect_failed", "invalid"]), (3, ["connect_failed", "invalid", "candidate"])],
)
def test_retries_and_repair_share_task_allowance(monkeypatch, task_limit, expected):
    monkeypatch.setenv("APP_ENV", "evaluation")
    monkeypatch.setenv("AI_MODE", "live")
    calls = iter(["connect", "bad", "ok"])

    def server(req):
        what = next(calls)
        if what == "connect":
            raise httpx.ConnectError("模拟连接失败")
        return stub({"content": json.dumps(GOOD) if what == "ok" else "invalid"})

    batch = ApprovedBatch(
        settings(task_limit=task_limit), {"id": TURN}, transport=httpx.MockTransport(server)
    )
    if task_limit == 2:
        with pytest.raises(ValueError, match="额度不足"):
            batch.run("id")
    else:
        assert batch.run("id")["profile"]["rooms_required"]
    assert [a["state"] for a in batch.attempts] == expected


def test_abort_illegal_tool_and_reserve_unknown_fees(monkeypatch):
    monkeypatch.setenv("APP_ENV", "evaluation")
    monkeypatch.setenv("AI_MODE", "live")

    def server(req):
        return stub({"tool_calls": [{"function": {"name": "message.send", "arguments": "{}"}}]})

    batch = ApprovedBatch(
        settings(batch_cost_limit=Decimal("0.50")),
        {"a": TURN, "b": TURN},
        transport=httpx.MockTransport(server),
    )
    with pytest.raises(ValueError, match="工具"):
        batch.run("a")
    with pytest.raises(ValueError, match="额度不足"):
        batch.run("b")
    assert len(batch.attempts) == 1
    assert batch.attempts[0]["actual_cost"] is None


def test_candidate_rejects_fictional_and_unsupported_quotes():
    candidate = {
        "changes": {"max_rent": 3000, "cat": True, "destination": "云港中心"},
        "evidence": {"max_rent": "三千左右", "cat": "养了一只猫", "destination": "云港中心"},
        "questions": [],
    }
    result = review_candidate(json.dumps(candidate), TURN + "养了一只猫", {})
    assert set(result["unverified"]) == {"max_rent", "cat", "destination"}
    assert not result["evidence"]
    assert result["profile"]["max_rent"] is None and result["profile"]["cat"] is None


@pytest.mark.parametrize(
    ("source", "quote", "amount"),
    [
        ("想租两居，目标每月 2600 元，不能超过 2900 元，周末待定。", "不能超过 2900 元", 2900),
        ("一居优先，月租不能超过2400元，下个月入住。", "月租不能超过2400元", 2400),
        ("房租不要超过三千二百元。", "不要超过三千二百元", 3200),
    ],
)
def test_explicit_rent_ceiling_accepts_exact_evidence(source, quote, amount):
    raw = json.dumps({"changes": {"max_rent": amount}, "evidence": {"max_rent": quote}, "questions": []})
    result = review_candidate(raw, source, {})
    assert result["profile"]["max_rent"] == amount
    assert result["profile"]["target"] is None
    assert result["evidence"] == {"max_rent": quote}
    assert not result["unverified"]


def test_explicit_ceiling_without_a_candidate_does_not_fill_in_rent():
    raw = json.dumps({"changes": {}, "evidence": {}, "questions": []})
    result = review_candidate(raw, "月租不要超过4200元。", {})
    assert result["profile"]["max_rent"] is None
    assert result["evidence"] == {}


@pytest.mark.parametrize(
    ("source", "quote", "amount"),
    [
        ("通勤不能超过40分钟。", "不能超过40分钟", 40),
        ("押金不能超过3100元。", "不能超过3100元", 3100),
        ("物业费不要超过300元。", "不要超过300元", 300),
        ("车位月租不能超过500元。", "月租不能超过500元", 500),
        ("如果离地铁近，月租不能超过3500元。", "月租不能超过3500元", 3500),
        ("步行十分钟以内，月租不能超过3500元。", "不能超过3500元", 3500),
        ("月租不能低于3100元。", "月租不能低于3100元", 3100),
        ("我没说月租不能超过3100元。", "月租不能超过3100元", 3100),
        ("月租不能超过3100元左右。", "不能超过3100元", 3100),
        ("押金不能超过3100元，月租不能超过3100元。", "不能超过3100元", 3100),
        ("月租不能超过3100元，目标是2800元。", "月租不能超过3100元，目标是2800元", 2800),
        ("月租不要超过13100元。", "不要超过13100元", 3100),
    ],
)
def test_explicit_rent_ceiling_checks_source_scope_and_amount(source, quote, amount):
    raw = json.dumps({"changes": {"max_rent": amount}, "evidence": {"max_rent": quote}, "questions": []})
    result = review_candidate(raw, source, {"max_rent": 2500})
    assert result["profile"]["max_rent"] == 2500
    assert "max_rent" in result["unverified"]
    assert result["evidence"] == {}


@pytest.mark.parametrize("case", ["first", "update", "full"])
def test_replay_evidence_preserves_room_requirements_in_candidate_review(case):
    source = EXAMPLES[case][1]
    draft = replay(source, {})
    evidence = draft["evidence"]
    if case == "first":
        assert "rooms_required" not in evidence
    else:
        assert evidence["rooms_required"] == evidence["rooms"] == "只看两居"
    changes = {key: draft["profile"][key] for key in evidence}
    raw = json.dumps({"changes": changes, "evidence": evidence, "questions": draft["questions"]})
    result = review_candidate(raw, source, {})
    assert result["profile"] == draft["profile"]
    assert result["evidence"] == evidence and not result["unverified"]


@pytest.mark.parametrize("quote", [None, "最多3200元", "最多 3200 元。步行到云港中心"])
def test_exception_without_verified_base_rent_does_not_discard_other_fields(quote):
    source = EXAMPLES["full"][1]
    draft = replay(source, {})
    evidence = {key: draft["evidence"][key] for key in ("target", "exception")}
    if quote is not None:
        evidence["max_rent"] = quote
    changes = {key: draft["profile"][key] for key in evidence}
    raw = json.dumps({"changes": changes, "evidence": evidence, "questions": []})
    result = review_candidate(raw, source, {})
    assert result["profile"]["target"] == 3000
    assert result["profile"]["max_rent"] is None and result["profile"]["exception"] is None
    assert result["evidence"] == {"target": "预算三千左右"}
    assert set(result["unverified"]) == set(changes) - {"target"}


@pytest.mark.parametrize(
    ("source", "unverified"),
    [
        ("预算两千左右。最多 2600 元。步行至园区十分钟以内，三千元也行。", ["target", "exception"]),
        ("最多 2600 元。若步行到公园不超过 8 分钟，可到 2800 元。", ["exception"]),
        ("最多 2600 元。步行到地铁约十分钟。押金 1000 元。", []),
    ],
)
def test_omitted_budget_terms_trigger_review_without_fabricated_amounts(source, unverified):
    raw = json.dumps(
        {"changes": {"max_rent": 2600}, "evidence": {"max_rent": "最多 2600 元"}, "questions": []}
    )
    result = review_candidate(raw, source, {})
    assert result["unverified"] == unverified
    assert result["profile"]["exception"] is None and result["profile"]["target"] is None
    assert result["evidence"] == {"max_rent": "最多 2600 元"}


def test_missing_base_rent_does_not_bypass_strict_exception_schema():
    source = EXAMPLES["update"][1]
    draft = replay(source, {})
    candidate = {
        "changes": {"exception": draft["profile"]["exception"] | {"minutes": "15"}},
        "evidence": {"exception": draft["evidence"]["exception"]},
        "questions": [],
    }
    with pytest.raises(ValueError):
        review_candidate(json.dumps(candidate), source, {})


def test_exception_can_use_confirmed_rent_but_not_an_unverified_replacement():
    source = EXAMPLES["update"][1]
    draft = replay(source, {})
    current = {"max_rent": 3100}
    exception = draft["profile"]["exception"]
    candidate = {
        "changes": {"exception": exception},
        "evidence": {"exception": draft["evidence"]["exception"]},
        "questions": [],
    }
    accepted = review_candidate(json.dumps(candidate), source, current)
    assert accepted["profile"]["exception"] == exception
    candidate["changes"]["max_rent"] = 3200
    candidate["evidence"]["max_rent"] = "最多3200元"
    result = review_candidate(json.dumps(candidate), source, current)
    assert result["profile"]["max_rent"] == 3100 and result["profile"]["exception"] is None
    assert set(result["unverified"]) == {"exception", "max_rent"}


def test_candidate_escaped_sensitive_text_cannot_bypass_guard():
    raw = json.dumps(GOOD | {"questions": ["请确认手机号 13800000000"]}).replace("138", r"\u003138")
    with pytest.raises(ValueError, match="手机号"):
        review_candidate(raw, TURN, {})


def test_unacknowledged_response_stops_without_retry(monkeypatch):
    monkeypatch.setenv("APP_ENV", "evaluation")
    monkeypatch.setenv("AI_MODE", "live")

    def server(req):
        raise httpx.ReadTimeout("模拟等待超时")

    batch = ApprovedBatch(settings(), {"id": TURN}, transport=httpx.MockTransport(server))
    with pytest.raises(ValueError, match="超时"):
        batch.run("id")
    assert [a["state"] for a in batch.attempts] == ["timeout"]
    assert batch.reserved == Decimal("0.50")
    assert batch.attempts[0]["actual_cost"] is None


def test_numeric_evidence_must_match_field_unit_and_entire_number():
    source = "押金最多3200，月租三千五百左右。一只猫，想住两居，必须是三居。"
    candidate = {
        "changes": {"target": 3000, "max_rent": 3200, "rooms": 2, "rooms_required": True, "cat_count": 2},
        "evidence": {
            "target": "三千五百左右",
            "max_rent": "押金最多3200",
            "rooms": "两居",
            "rooms_required": "必须是三居",
            "cat_count": "一只猫，想住两居",
        },
        "questions": [],
    }
    result = review_candidate(json.dumps(candidate), source, {})
    assert set(result["unverified"]) == {"target", "max_rent", "rooms_required", "cat_count"}
    assert result["profile"]["rooms"] == 2
    assert not result["profile"]["rooms_required"]
    candidate["changes"]["target"] = 3500
    assert review_candidate(json.dumps(candidate), source, {})["profile"]["target"] == 3500
