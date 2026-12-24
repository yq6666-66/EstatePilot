"""No network, no provider key. Simulate both sides of the evaluation adapter."""

import json
from dataclasses import replace
from decimal import Decimal

import httpx
import pytest

from app.ai.evidence import review_candidate
from app.ai.provider import ApprovedBatch, ProviderConfig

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
