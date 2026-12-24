"""Exercise real portal permissions and billing with a strictly in-process model."""

import json
import os
from decimal import Decimal
from secrets import token_hex
from uuid import uuid4

import pytest
import test_center as center_tests
from sqlalchemy.orm import Session

from app.ai import center, compatible
from app.ai.center_ledger import ModelConnection, Reply

live_registry = center_tests.live_registry
call = center_tests.call
FIRST = "https://one.example.org/v1"
SECOND = "https://two.example.org/v1"
PROBE = Reply("OK", 37, 2)


@pytest.fixture(scope="module", autouse=True)
def private_registry():
    """Reuse the center fixture, but never reuse its PostgreSQL database."""
    url = os.getenv("EP_TEST_CONNECTIONS_URL")
    if not url:
        pytest.skip("请提供独立空 PostgreSQL 测试库 EP_TEST_CONNECTIONS_URL")
    if url == os.getenv("EP_TEST_CENTER_URL"):
        pytest.fail("EP_TEST_CONNECTIONS_URL 不能复用模型中心测试库")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("EP_TEST_CENTER_URL", url)
        patch.setenv("EP_MODEL_MASTER_KEY", token_hex(32))
        yield


@pytest.fixture(autouse=True)
def provider(monkeypatch):
    prepared, sent = [], []

    def dispatch(url, key, spec):
        prepared.append((url, key, spec.task))

        def execute():
            sent.append((url, key, spec.task))
            return PROBE if spec.task == "probe" else center_tests.GOOD

        return execute

    monkeypatch.setattr(compatible, "prepare", dispatch)
    return prepared, sent


def connection(model_key, secret, url=FIRST):
    return {"model_key": model_key, "base_url": url, "api_key": secret, "confirmed": True}


def catalog(client, key):
    return next(model for model in call(client)["catalog"] if model["key"] == key)


def test_platform_probe_once_ciphertext_and_restricted_projection(live_registry, provider, monkeypatch):
    app, op = live_registry
    prepared, sent = provider
    agent = center_tests.login(app, "connection_agent")
    key = center_tests.install(op, "compatible", "lab/alpha:t1")
    center_tests.assign(op, center_tests.refresh(agent), [key])
    secret = token_hex(24)
    body = connection(key, secret)
    before = call(op)["pools"]
    call(agent, "/connection", body, 403)
    call(agent, "/disconnect", {"model_key": key, "confirmed": True}, 403)
    call(op, "/connection", {**body, "confirmed": False}, 422)
    with monkeypatch.context() as patch:
        patch.delenv("EP_MODEL_MASTER_KEY")
        assert not call(op)["credential_storage"]
        call(op, "/connection", body, 503)
    assert not prepared and not sent
    assert call(op)["pools"] == before

    request_id = uuid4().hex
    result = call(op, "/connection", body, key=request_id)
    assert result["connected"] and result["receipt"]["status"] == "verified"
    repeated = call(op, "/connection", body, key=request_id)
    assert repeated["receipt"]["id"] == result["receipt"]["id"]
    assert sent == [(FIRST, secret, "probe")]
    after = call(op)["pools"]
    assert after["trial"] == before["trial"] and after["evaluation"] == before["evaluation"]
    assert after["integration"]["attempts"] == before["integration"]["attempts"] + 1
    delta = Decimal(after["integration"]["spent"]) - Decimal(before["integration"]["spent"])
    assert delta == Decimal("0.000039")

    public = catalog(agent, key)
    private = catalog(op, key)
    assert public["connected"] and not public.get("connection_url")
    assert private["connected"] and private["has_key"] and private["connection_url"] == FIRST
    assert FIRST not in json.dumps(call(agent))
    assert secret not in json.dumps([result, repeated, call(op), call(agent)])
    with Session(app.state.engine) as db:
        saved = db.get(ModelConnection, key)
        assert saved.base_url == FIRST and saved.ciphertext
        assert secret not in str(saved.ciphertext)


def test_retest_never_forwards_old_key_and_failed_rotation_preserves_connection(
    live_registry, provider, monkeypatch
):
    _, op = live_registry
    prepared, sent = provider
    key = center_tests.install(op, "compatible", "rotation")
    first, replacement = token_hex(24), token_hex(24)
    call(op, "/connection", connection(key, first))
    call(op, "/connection", connection(key, None, FIRST + "/chat/completions"))
    assert sent == [(FIRST, first, "probe")] * 2
    before = call(op)["pools"]
    call(op, "/connection", connection(key, None, SECOND), 422)
    assert prepared == sent and call(op)["pools"] == before

    def upstream_failure():
        raise RuntimeError("upstream includes " + replacement)

    with monkeypatch.context() as patch:
        patch.setattr(compatible, "prepare", lambda url, key, spec: upstream_failure)
        failed = call(op, "/connection", connection(key, replacement, SECOND))
    assert not failed["connected"]
    assert replacement not in json.dumps([failed, call(op)])
    with monkeypatch.context() as patch:
        patch.setattr(compatible, "prepare", lambda *args: lambda: Reply("", -1, -1))
        incomplete = call(op, "/connection", connection(key, replacement, SECOND))
    assert not incomplete["connected"] and incomplete["receipt"]["status"] == "unknown_usage"
    assert Decimal(incomplete["receipt"]["held"]) > 0
    assert catalog(op, key)["connection_url"] == FIRST
    call(op, "/connection", connection(key, None))
    assert sent[-1] == (FIRST, first, "probe")

    call(op, "/connection", connection(key, replacement, SECOND))
    assert catalog(op, key)["connection_url"] == SECOND
    call(op, "/connection", connection(key, None, SECOND))
    assert sent[-2:] == [(SECOND, replacement, "probe")] * 2


def test_disconnect_during_retest_cannot_reinstall_credentials(live_registry, monkeypatch):
    app, op = live_registry
    key = center_tests.install(op, "compatible", "pending")
    call(op, "/connection", connection(key, token_hex(24)))

    def disconnect_then_reply():
        call(op, "/disconnect", {"model_key": key, "confirmed": True})
        return PROBE

    monkeypatch.setattr(compatible, "prepare", lambda *args: disconnect_then_reply)
    call(op, "/connection", connection(key, None), 409)
    assert not catalog(op, key)["connected"]
    with Session(app.state.engine) as db:
        assert db.get(ModelConnection, key) is None
    latest = call(op)["runs"][0]
    assert latest["status"] == "withheld" and Decimal(latest["charged"]) == Decimal("0.000039")


def test_mismatched_storage_key_blocks_reuse_before_dispatch(live_registry, provider, monkeypatch):
    _, op = live_registry
    prepared, sent = provider
    key = center_tests.install(op, "compatible", "restored")
    call(op, "/connection", connection(key, token_hex(24)))
    before = call(op)["pools"]
    with monkeypatch.context() as patch:
        patch.setenv("EP_MODEL_MASTER_KEY", token_hex(32))
        assert not catalog(op, key)["connected"]
        call(op, "/connection", connection(key, None), 409)
    assert len(prepared) == len(sent) == 1
    assert call(op)["pools"] == before and catalog(op, key)["connected"]


def test_trial_requires_invite_and_disconnect_withholds_inflight_response(
    live_registry, provider, monkeypatch
):
    app, op = live_registry
    _, sent = provider
    key = center_tests.install(op, "compatible", "invited")
    secret = token_hex(24)
    call(op, "/connection", connection(key, secret))
    agent = center_tests.login(app, "invited_agent")
    tenant = center_tests.refresh(agent)
    center_tests.assign(op, tenant, [key])
    before = call(op)["pools"]
    call(agent, "/run", center_tests.DEFAULT, 403)
    assert sent == [(FIRST, secret, "probe")]
    center_tests.grant(op, tenant, "invited_agent")
    result = call(agent, "/run", center_tests.DEFAULT)
    assert result["candidate"]["profile"]["target"] == 3000
    assert sent[-1] == (FIRST, secret, "requirements")
    assert call(op)["pools"]["integration"] == before["integration"]
    assert call(agent)["budget"]["attempts"] == 1

    def prepare(url, credential, spec):
        assert (url, credential, spec.source) == (FIRST, secret, center.BASE_CASES["first"]["source"])

        def execute():
            removed = call(op, "/disconnect", {"model_key": key, "confirmed": True})
            assert secret not in json.dumps(removed)
            return center_tests.GOOD

        return execute

    with monkeypatch.context() as patch:
        patch.setattr(compatible, "prepare", prepare)
        call(agent, "/run", center_tests.DEFAULT, 403)
    summary = call(agent)
    assert summary["runs"][0]["status"] == "withheld"
    assert Decimal(summary["runs"][0]["charged"]) > 0
    assert not catalog(op, key)["has_key"] and not catalog(agent, key)["connected"]
    call(agent, "/run", center_tests.DEFAULT, 409)
    assert call(agent)["budget"] == summary["budget"] and len(sent) == 2


def test_probe_rejected_before_dispatch_when_integration_cap_exceeded(live_registry, provider):
    _, op = live_registry
    _, sent = provider
    key = call(
        op,
        "/catalog",
        {
            "vendor": "compatible",
            "model": "expensive",
            "version": "v1",
            "input_price": 1000,
            "output_price": 1000,
            "enabled": True,
        },
    )["key"]
    before = call(op)["pools"]
    call(op, "/connection", connection(key, token_hex(24)), 409)
    assert not sent and call(op)["pools"] == before
    assert not catalog(op, key)["has_key"]
