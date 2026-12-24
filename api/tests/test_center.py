"""The only providers in these tests are in-process functions. Never contact a model."""

import json
import os
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from multiprocessing import get_context
from threading import Barrier, Event
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.ai import center, center_batch
from app.ai.center_batch import ReviewedEndpoint, SharedBatchLedger
from app.ai.center_ledger import (
    INPUT_LIMIT,
    OUTPUT_LIMIT,
    POOLS,
    TOTAL,
    UNIT,
    Attempt,
    Catalog,
    Fiction,
    Invitation,
    Policy,
    Reply,
    reserve,
    serialize,
    settle,
    usage,
)
from app.ai.provider import ApprovedBatch, ProviderConfig
from app.common import now
from app.main import create_app
from app.saas import RegistryBase

DEFAULT = {"task": "requirements", "case_id": "first", "revision": 1}
GOOD = Reply('{"changes":{"target":3000},"evidence":{"target":"预算三千左右"},"questions":[]}', 135, 58)


@pytest.fixture
def ledger(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path.as_posix()}/usage.db",
        execution_options={"schema_translate_map": {"public": None}},
    )
    RegistryBase.metadata.create_all(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


def attempt(user="a", workspace="team", rate=1000, pool="trial"):
    return Attempt(
        username=user,
        workspace=workspace,
        request_id=uuid4().hex,
        task="requirements",
        case_id="first",
        revision=1,
        pool=pool,
        model_key="bailian/flash",
        version="v1",
        input_rate=rate,
        output_rate=rate,
        price_at=now(),
    )


def claim(db, entry, limit=UNIT, count=10):
    serialize(db)
    reserve(db, entry=entry, pool=entry.pool, limit=limit, max_attempts=count)


def test_hold_survives_restart_and_idempotent_settlement(ledger):
    db = ledger
    upper = (INPUT_LIMIT + OUTPUT_LIMIT) * 1000
    original = attempt()
    claim(db, original, upper)
    original.status = "timeout"
    db.commit()
    with Session(db.get_bind()) as restarted:
        with pytest.raises(HTTPException, match="额度不足"):
            claim(restarted, attempt(user="b"), upper)
        row = restarted.scalar(select(Attempt))
        assert row.held == upper and row.charged is None
        with pytest.raises(HTTPException):
            settle(row, 8193, 0)
        assert row.held == upper and row.charged is None
        settle(row, 25, 10)
        settle(row, 25, 10)
        with pytest.raises(HTTPException):
            settle(row, 25, 11)
        assert row.held == 0 and row.charged == 35000 and row.status == "timeout"
        restarted.commit()
    with pytest.raises(HTTPException, match="次数不足"):
        claim(db, attempt(), count=1)
    assert usage(db, TOTAL)["spent"] == "0.000035"


def test_pools_are_non_additive_and_cleanup_does_not_refund(ledger):
    db = ledger
    assert sum(POOLS.values()) == TOTAL == 10 * UNIT
    held = attempt()
    claim(db, held)
    db.add(Policy(workspace="team", routes={}, available=[], ceiling=UNIT, budget=UNIT))
    db.add(
        Fiction(
            key="C",
            workspace="team",
            username="a",
            revision=1,
            state="pending",
            source="虚构",
            submitted=now(),
        )
    )
    db.commit()
    before = usage(db, TOTAL)
    center.purge_workspace(db, "team")
    db.commit()
    assert db.get(Fiction, "C") is None and db.get(Policy, "team") is None
    assert held.username != "a" and held.case_id == "expired"
    assert usage(db, TOTAL) == before
    with pytest.raises(HTTPException, match="额度不足"):
        claim(db, attempt(workspace="other", rate=350000), TOTAL)
    cross = attempt(workspace="other", rate=350000, pool="evaluation")
    claim(db, cross, TOTAL)
    assert usage(db, TOTAL)["attempts"] == 2


def test_requirements_and_other_outputs_are_checked_against_the_case():
    accepted = center.validate_candidate("requirements", GOOD.content, "预算三千左右")
    assert accepted["profile"]["target"] == 3000
    rejected = center.validate_candidate("requirements", GOOD.content, "尚未确定预算")
    assert rejected["unverified"] == ["target"] and not rejected["evidence"]
    with pytest.raises(ValueError):
        center.validate_candidate(
            "advisor", '{"suggestion":"可考虑","evidence":["错误原句"]}', "预算三千左右"
        )
    with pytest.raises(ValueError):
        center.validate_candidate("advisor", '{"suggestion":"电话13800000000","evidence":["预算"]}', "预算")
    with pytest.raises(ValueError):
        center.validate_candidate(
            "advisor", '{"suggestion":"已预约","evidence":["预算"],"commit":true}', "预算"
        )


def call(c, path="", body=None, status=200, key=None):
    url = "/api/v1" + (path if path.startswith("/portal") else "/models" + path)
    res = c.request(
        "GET" if body is None else "POST", url, json=body, headers={"Idempotency-Key": key or uuid4().hex}
    )
    assert res.status_code == status, (path, res.status_code, res.text[:160])
    return res.json()


def refresh(c):
    portal = call(c, "/portal")
    c.headers["X-EP-Context"] = portal["context"]
    return portal["active"]


def login(app, username, password=None, *, client_ip="testclient"):
    c = TestClient(app, base_url="https://testserver", client=(client_ip, 50000))
    if password:
        call(c, "/portal/login", {"username": username, "password": password})
    else:
        call(c, "/portal/register", {"username": username, "name": username, "password": uuid4().hex})
    refresh(c)
    return c


@pytest.fixture(scope="module")
def live_registry():
    url = os.getenv("EP_TEST_CENTER_URL")
    if not url:
        pytest.skip("请提供独立空 PostgreSQL 测试库 EP_TEST_CENTER_URL")
    info = make_url(url)
    if info.get_backend_name() != "postgresql" or not (info.database or "").endswith("_test"):
        pytest.fail("仅允许隔离测试库")
    engine = create_engine(url)
    if inspect(engine).get_table_names():
        pytest.fail("需要空白 EP_TEST_CENTER_URL")
    engine.dispose()
    password = uuid4().hex
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("APP_ENV", "saas")
        patch.setenv("DATABASE_URL", url)
        patch.setenv("EP_PLATFORM_USERNAME", "operator")
        patch.setenv("EP_PLATFORM_PASSWORD", password)
        app = create_app()
        with TestClient(app):
            platform = login(app, "operator", password)
            yield app, platform


def install(op, vendor, model="flash", version="v1", enabled=True):
    return call(
        op,
        "/catalog",
        {
            "vendor": vendor,
            "model": model,
            "version": version,
            "enabled": enabled,
            "input_price": 1,
            "output_price": 1,
        },
    )["key"]


def grant(op, workspace, username, attempts=8):
    return call(
        op,
        "/invite",
        {
            "workspace": workspace,
            "username": username,
            "tasks": ["requirements", "advisor"],
            "hours": 4,
            "attempts": attempts,
        },
    )


def enterprise(app, op, name):
    admin = login(app, name)
    onboarding = call(op, "/portal/onboard", {"name": "模拟门店 " + name, "username": name})
    call(admin, "/portal/accept", {"token": onboarding["token"]})
    return admin, refresh(admin)


def assign(op, tid, keys, limit="0.3"):
    return call(op, "/allocation", {"workspace": tid, "available": keys, "ceiling": limit})


def routes(admin, key, limit="0.3", status=200):
    return call(admin, "/routes", {"routes": {"requirements": key, "advisor": key}, "budget": limit}, status)


def test_fiction_revision_permissions_and_zero_requests_without_adapter(live_registry, monkeypatch):
    app, op = live_registry
    a = login(app, "trial_a")
    b = login(app, "trial_b")
    ta, tb = refresh(a), refresh(b)
    first = install(op, "bailian")
    assign(op, ta, [first])
    call(a, "/run", DEFAULT, 403)
    call(a, "/allocation", {"workspace": ta, "available": [], "ceiling": "0"}, 403)
    routes(a, first, status=403)
    call(
        op,
        "/invite",
        {"workspace": ta, "username": "trial_b", "tasks": ["advisor"], "hours": 1, "attempts": 2},
        403,
    )
    grant(op, ta, "trial_a")
    grant(op, tb, "trial_b")
    call(a, "/cases", {"source": "手机号13800000000", "fictional": True}, 422)
    call(a, "/cases", {"source": "客户C-024希望租房", "fictional": True}, 422)
    call(a, "/cases", {"source": "月租三千左右", "fictional": False}, 422)
    item = call(a, "/cases", {"source": "预算三千左右", "fictional": True})
    pending = {"case_id": item["id"], "revision": 1}
    call(a, "/run", {**DEFAULT, **pending}, 409)
    call(a, "/review", {**pending, "decision": "approved"}, 403)
    call(op, "/review", {**pending, "decision": "approved"})
    call(b, "/run", {**DEFAULT, **pending}, 403)
    snapshot = call(b)
    assert not snapshot["cases"] and "available" not in snapshot["budget"]
    before = call(op)["budget"]
    assert not center.ADAPTERS
    assert "未接入" in call(a, "/run", {**DEFAULT, **pending}, 409)["detail"]
    assert call(op)["budget"] == before
    call(a, "/cases", {**pending, "source": "预算再调整到三千左右", "fictional": True})
    call(op, "/review", {**pending, "decision": "approved"}, 409)
    call(a, "/run", {**DEFAULT, **pending}, 409)
    call(a, "/run", {**DEFAULT, **pending, "revision": 2}, 409)
    with monkeypatch.context() as clock:
        clock.setattr(center, "now", lambda: now() + timedelta(hours=5))
        call(a, "/run", DEFAULT, 403)
    call(op, "/revoke", {"workspace": ta, "username": "trial_a"})
    call(a, "/run", DEFAULT, 403)
    assert call(op)["budget"] == before


def test_two_offline_adapters_switch_and_timeout_reconcile(live_registry, monkeypatch):
    app, op = live_registry
    c, tid = enterprise(app, op, "forge")
    first, second = install(op, "bailian"), install(op, "deepseek")
    assign(op, tid, [first, second])
    routes(c, first, "0.4", 409)
    routes(c, "openai/not-authorized", status=403)
    routes(c, first)
    grant(op, tid, "forge")
    seen = []

    def success(spec):
        seen.append(spec)
        return GOOD

    def late(spec):
        seen.append(spec)
        raise TimeoutError()

    monkeypatch.setitem(center.ADAPTERS, "bailian", success)
    monkeypatch.setitem(center.ADAPTERS, "deepseek", late)
    result = call(c, "/run", DEFAULT, key="single")
    assert result["candidate"]["profile"]["target"] == 3000
    assert seen[0].source == center.BASE_CASES["first"]["source"]
    assert call(c, "/run", DEFAULT, key="single")["receipt"]["id"] == result["receipt"]["id"]
    call(c, "/run", dict(DEFAULT, case_id="full"), 409, key="single")
    assert len(seen) == 1
    routes(c, second)
    timeout = call(c, "/run", DEFAULT)["receipt"]
    assert len(seen) == 2 and timeout["status"] == "timeout" and Decimal(timeout["held"]) > 0
    install(op, "deepseek", version="v2", enabled=False)
    call(c, "/run", DEFAULT, 409)
    assert len(seen) == 2
    body = {"attempt_id": timeout["id"], "input_tokens": 27, "output_tokens": 11, "confirmed": True}
    call(c, "/reconcile", body, 403)
    final = call(op, "/reconcile", body)
    assert final["charged"] == "0.000038" and final["status"] == "timeout" and final["version"] == "v1"
    assert call(op, "/reconcile", body)["charged"] == final["charged"]
    call(op, "/reconcile", {**body, "input_tokens": 28}, 409)
    call(op, "/reconcile", {**body, "input_tokens": True}, 422)
    assert len(call(c)["comparison"]) == 2


def test_concurrent_reservation_and_inflight_revocation(live_registry, monkeypatch):
    app, op = live_registry
    c, tid = enterprise(app, op, "racer")
    other = login(app, "partner")
    token = call(c, "/portal/invite", {"username": "partner", "store": "store01", "role": "agent"})
    call(other, "/portal/accept", {"token": token["token"]})
    assert refresh(other) == tid
    key = install(op, "bailian")
    assign(op, tid, [key], "0.0093")
    routes(c, key, "0.0093")
    grant(op, tid, "racer")
    grant(op, tid, "partner")
    seen = []
    gate = Barrier(2)
    sent, release = Event(), Event()

    def held(spec):
        seen.append(spec)
        sent.set()
        assert release.wait(12)
        return GOOD

    monkeypatch.setitem(center.ADAPTERS, "bailian", held)

    def start(client):
        gate.wait(4)
        return client.post("/api/v1/models/run", json=DEFAULT, headers={"Idempotency-Key": uuid4().hex})

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(start, client) for client in (c, other)]
        try:
            assert sent.wait(8)
            from concurrent.futures import FIRST_COMPLETED, wait

            done, _ = wait(results, timeout=6, return_when=FIRST_COMPLETED)
            assert len(done) == 1
            assert next(iter(done)).result().status_code == 409
            assert len(seen) == 1
            for username in ("racer", "partner"):
                call(op, "/revoke", {"workspace": tid, "username": username})
        finally:
            release.set()
    assert sorted(f.result().status_code for f in results) == [403, 409]
    summary = call(c)
    assert summary["runs"][0]["status"] == "withheld"
    assert summary["budget"]["attempts"] == 1 and Decimal(summary["budget"]["spent"]) > 0
    assert not summary["budget"]["held"].strip("0.")
    with Session(app.state.engine) as db:
        assert db.get(Invitation, (tid, "partner")).revoked
        assert db.get(Catalog, key).enabled


def test_late_reply_cannot_replace_manually_reconciled_timeout(live_registry, monkeypatch):
    app, op = live_registry
    admin, tid = enterprise(app, op, "late")
    key = install(op, "bailian")
    assign(op, tid, [key])
    routes(admin, key)
    grant(op, tid, "late")

    def finished_after_reconciliation(spec):
        attempt = call(op)["runs"][0]
        assert attempt["status"] == "reserved"
        invoice = {"attempt_id": attempt["id"], "input_tokens": 17, "output_tokens": 10, "confirmed": True}
        call(op, "/reconcile", invoice, 409)
        with monkeypatch.context() as clock:
            clock.setattr(center, "now", lambda: now() + timedelta(seconds=40))
            call(op, "/reconcile", invoice)
        return GOOD

    monkeypatch.setitem(center.ADAPTERS, "bailian", finished_after_reconciliation)
    result = call(admin, "/run", DEFAULT)
    assert result["candidate"] is None
    assert result["receipt"]["status"] == "timeout"
    assert Decimal(result["receipt"]["charged"]) == Decimal("0.000027")


def provider_config():
    return ProviderConfig(
        endpoint="https://example.invalid/chat/completions",
        model="offline",
        key="fixture-only",
        task_limit=5,
        batch_limit=7,
        batch_cost_limit=Decimal("0.5"),
        per_call_ceiling=Decimal("0.01"),
        currency="CNY",
        approved=True,
    )


def test_unreviewed_external_evaluation_has_no_network_path(monkeypatch):
    monkeypatch.setenv("APP_ENV", "evaluation")
    monkeypatch.setenv("AI_MODE", "live")
    with pytest.raises(ValueError, match="共享账本"):
        ApprovedBatch(provider_config(), {"test": "预算三千左右"})
    with pytest.raises(ValueError, match="测试传输"):
        ApprovedBatch(provider_config(), {"test": "预算三千左右"}, transport=object())
    assert not center_batch.REVIEWED_ENDPOINTS


def profile():
    return ReviewedEndpoint("deepseek", "offline", "r1", provider_config().endpoint, 1000, 1000, len)


def worker(engine, batch_id):
    return SharedBatchLedger(engine, batch_id, "deepseek", "r1")


def simulation(handler, ledger, cfg=None):
    return ApprovedBatch(
        cfg or provider_config(),
        {"blind-id": "预算三千左右", "other": "月租两千元"},
        ledger=ledger,
        transport=httpx.MockTransport(handler),
    )


def packet(message, usage=None):
    return httpx.Response(
        200,
        json={
            "choices": [{"message": message}],
            "usage": usage if usage is not None else {"prompt_tokens": 123, "completion_tokens": 11},
        },
    )


def test_batch_tally_for_connect_retry_tool_round_and_repair(live_registry, monkeypatch):
    app, op = live_registry
    install(op, "deepseek", "offline", "r1")
    monkeypatch.setenv("APP_ENV", "evaluation")
    monkeypatch.setenv("AI_MODE", "live")
    ledger = worker(app.state.engine, "internal-batch")
    with pytest.raises(ValueError, match="尚未核准"):
        ApprovedBatch(provider_config(), {"test": "预算三千左右"}, ledger=ledger)
    validated = []

    def count(raw):
        validated.append(raw)
        return len(raw)

    monkeypatch.setattr(center_batch, "REVIEWED_ENDPOINTS", (replace(profile(), input_bound=count),))
    sent = []

    def dispatch(req):
        assert req.content == validated[-1]
        assert "blind-id" not in req.content.decode()
        assert json.loads(req.content)["max_tokens"] == OUTPUT_LIMIT
        sent.append(req.content)
        if len(sent) == 1:
            raise httpx.ConnectError("模拟网络异常")
        if len(sent) == 2:
            return packet({"tool_calls": [{"function": {"name": "get_customer_history", "arguments": "{}"}}]})
        if len(sent) == 3:
            assert json.loads(req.content)["messages"][-1]["role"] == "tool"
            return packet({"content": "broken"})
        return packet({"content": GOOD.content})

    batch = simulation(dispatch, ledger)
    assert batch.run("blind-id")["profile"]["target"] == 3000
    assert len(sent) == len(validated) == 4
    assert [e["state"] for e in batch.attempts] == ["connect_failed", "tool_call", "invalid", "candidate"]
    assert batch.reserved == Decimal("0.009216")
    assert batch.attempts[-1]["actual_cost"] == Decimal("0.000134")
    overview = call(op)
    assert overview["pools"]["evaluation"]["attempts"] == 4
    assert "internal-batch" not in json.dumps(overview) and "blind-id" not in json.dumps(overview)
    with Session(app.state.engine) as db:
        entries = list(db.scalars(select(Attempt).where(Attempt.workspace == ledger.workspace)))
        assert len(entries) == 4 and sum(e.held for e in entries) == 9_216_000
        assert sum(e.charged or 0 for e in entries) == 402000
        assert all(e.case_id != "blind-id" and e.prompt == "candidate-1" for e in entries)


def test_evaluation_fee_bounds_before_each_dispatch(live_registry, monkeypatch):
    app, op = live_registry
    install(op, "deepseek", "offline", "r1")
    monkeypatch.setenv("APP_ENV", "evaluation")
    monkeypatch.setenv("AI_MODE", "live")
    meter = worker(app.state.engine, "test-price")
    called = []

    def fake(req):
        called.append(req.content)
        return packet({"content": GOOD.content}, usage={"prompt_tokens": 1})

    for bad in (
        replace(profile(), input_bound=lambda _: None),
        replace(profile(), input_bound=lambda _: INPUT_LIMIT + 1),
        replace(profile(), input_rate=999),
    ):
        monkeypatch.setattr(center_batch, "REVIEWED_ENDPOINTS", (bad,))
        with pytest.raises(ValueError, match="上界无法核实|价卡"):
            simulation(fake, meter).run("blind-id")
    monkeypatch.setattr(center_batch, "REVIEWED_ENDPOINTS", (profile(),))
    for restricted in (
        replace(provider_config(), per_call_ceiling=Decimal("0.001")),
        replace(provider_config(), currency="USD"),
        replace(provider_config(), batch_cost_limit=Decimal(7)),
    ):
        with pytest.raises(ValueError):
            simulation(fake, meter, restricted)
    assert not called
    with pytest.raises(ValueError, match="待核"):
        simulation(fake, meter).run("blind-id")
    assert len(called) == 1
    with Session(app.state.engine) as db:
        entry = db.scalar(select(Attempt).where(Attempt.workspace == meter.workspace))
        assert entry.charged is None and entry.held == 9216000 and entry.status == "unknown_usage"


def restart_evaluator():
    """A new interpreter has no memory of the parent process's holds or task IDs."""
    engine = create_engine(os.environ["EP_TEST_CENTER_URL"])
    try:
        center_batch.REVIEWED_ENDPOINTS = (profile(),)
        meter = worker(engine, "restart")
        cfg = replace(provider_config(), batch_cost_limit=Decimal("0.01"))
        states = []

        def offline(req):
            return packet({"content": GOOD.content})

        for turn in ("blind-id", "other"):
            try:
                simulation(offline, meter, cfg).run(turn)
                states.append("ok")
            except ValueError as exc:
                states.append(str(exc))
        return states
    finally:
        engine.dispose()


def test_cross_process_retry_refusal_then_late_reconciliation(live_registry, monkeypatch):
    app, op = live_registry
    install(op, "deepseek", "offline", "r1")
    monkeypatch.setenv("APP_ENV", "evaluation")
    monkeypatch.setenv("AI_MODE", "live")
    monkeypatch.setattr(center_batch, "REVIEWED_ENDPOINTS", (profile(),))
    meter = worker(app.state.engine, "restart")

    def timeout(req):
        raise httpx.ReadTimeout("模拟等待超时")

    batch = simulation(timeout, meter, replace(provider_config(), batch_cost_limit=Decimal("0.01")))
    with pytest.raises(ValueError, match="超时"):
        batch.run("blind-id")
    with ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as subprocess:
        duplicate, second = subprocess.submit(restart_evaluator).result(timeout=40)
        assert "已启动" in duplicate and "额度不足" in second
        body = {
            "attempt_id": batch.attempts[0]["receipt_id"],
            "input_tokens": 10,
            "output_tokens": 5,
            "confirmed": True,
        }
        assert call(op, "/reconcile", body)["status"] == "timeout"
        assert subprocess.submit(restart_evaluator).result(timeout=40)[1] == "ok"
    with Session(app.state.engine) as db:
        usage_after = usage(db, UNIT, Attempt.workspace == meter.workspace)
        assert (
            usage_after["attempts"] == 2 and usage_after["spent"] == "0.000149" and usage_after["held"] == "0"
        )


@pytest.fixture
def review_trial(live_registry, monkeypatch):
    app, op = live_registry
    monkeypatch.setenv("EP_MODEL_MASTER_KEY", uuid4().hex)
    monkeypatch.setitem(center.ADAPTERS, "compatible", lambda spec: GOOD)
    username = "rev_" + uuid4().hex[:10]
    c = login(app, username, client_ip="192.0.2.20")
    space = refresh(c)
    model = install(op, "compatible", model=username)
    assign(op, space, [model])
    grant(op, space, username)
    return c, op, space, username, app


def test_live_import_review_confirmation_and_matching(review_trial):
    from test_api import call as business
    from test_api import commit, preview

    c, op, space, _, app = review_trial
    count = len(business(c, "/customers"))
    answer = call(c, "/run", DEFAULT, key="review-one")
    rid = answer["receipt"]["id"]
    before = call(c)["budget"]
    assert call(c, "/run", DEFAULT, key="review-one")["candidate"] is None
    assert call(c)["recoverable"][0]["attempt_id"] == rid
    assert not call(op)["recoverable"]
    with Session(app.state.engine) as db:
        stage = db.get(center.transfer.PendingReview, rid)
        assert "target" not in stage.ciphertext and "三千" not in stage.ciphertext
    body = {"attempt_id": rid}
    path = "/drafts/from-model"
    business(c, "/drafts", {"text": "租房", "mode": "live"}, code=422)
    business(c, path, {**body, "profile": {"target": 10}}, code=422)
    draft = business(c, path, body, key="import-once")
    assert draft["origin"]["attempt_id"] == rid and draft["mode"] == "live"
    assert draft["profile"]["target"] == 3000 and draft["evidence"]["target"] == "预算三千左右"
    assert not call(c)["recoverable"]
    assert business(c, path, body)["id"] == draft["id"]
    assert business(c, path, body, key="import-once")["id"] == draft["id"]
    assert len(business(c, "/drafts")) == 1 and call(c)["budget"] == before
    business(c, path, {**body, "customer_id": "C-024"}, code=409)
    result = business(
        c,
        "/drafts/" + draft["id"],
        {
            "revision": 1,
            "name": "方女士",
            "profile": {**draft["profile"], "target": 3100},
        },
        method="PATCH",
    )
    assert result["revision"] == 2 and result["origin"] == draft["origin"]
    payload = {"text": draft["text"], "draft_id": draft["id"], "profile": result["profile"], "name": "方女士"}
    payload["draft_revision"] = result["revision"]
    p = preview(c, "profile.save", payload, None, None)
    assert len(business(c, "/customers")) == count
    saved = commit(c, p)
    assert commit(c, p)["customer_id"] == saved["customer_id"]
    record = business(c, "/customers/" + saved["customer_id"])
    assert record["profile"]["target"] == 3100
    assert (
        len(
            business(c, "/matches/preview", {"customer_id": record["id"], "version": record["version"]})[
                "items"
            ]
        )
        == 300
    )
    assert len(business(c, "/customers")) == count + 1
    assert not business(c, "/appointments") and not business(c, "/outbox")
    business(c, path, body, code=409)
    call(c, "/portal/switch", {"id": space, "account_id": "manager"})
    refresh(c)
    report = business(c, "/reports/evaluation")
    assert report["live_samples"] == 1 and report["accuracy"] is None
    assert "方女士" not in str(report) and "三千左右" not in str(report)


def test_live_import_respects_tenant_agent_revocation_and_case_version(review_trial):
    from test_api import call as business

    c, op, space, username, app = review_trial
    path = "/drafts/from-model"
    rid = call(c, "/run", DEFAULT)["receipt"]["id"]
    body = {"attempt_id": rid}
    other = login(app, "other_" + uuid4().hex[:8])
    business(other, path, body, code=403)
    call(c, "/portal/switch", {"id": space, "account_id": "xu"})
    refresh(c)
    assert not call(c)["recoverable"]
    business(c, path, body, code=403)
    call(c, "/portal/switch", {"id": space, "account_id": "zhou"})
    refresh(c)
    call(op, "/revoke", {"workspace": space, "username": username})
    assert not call(c)["recoverable"]
    business(c, path, body, code=409)
    grant(op, space, username)
    business(c, path, body, code=409)
    source = {"source": "预算三千左右，地铁附近。", "fictional": True}
    key = call(c, "/cases", source)["id"]
    version = {"case_id": key, "revision": 1}
    call(op, "/review", {**version, "decision": "approved"})
    result = call(c, "/run", {**DEFAULT, **version})
    call(c, "/cases", {**source, **version, "source": "调整为两千左右。"})
    assert not call(c)["recoverable"]
    business(c, path, {"attempt_id": result["receipt"]["id"]}, code=409)
    assert not business(c, "/drafts")


def test_expiry_old_profile_and_rejection(review_trial, monkeypatch):
    from test_api import call as business

    c, _, _, _, app = review_trial
    monkeypatch.setitem(
        center.ADAPTERS,
        "compatible",
        lambda spec: Reply(
            '{"changes":{"max_rent":3200},"evidence":{"max_rent":"最多 3200 元"},"questions":[]}', 100, 50
        ),
    )
    request = dict(DEFAULT, case_id="update")
    rid = call(c, "/run", request)["receipt"]["id"]
    path = "/drafts/from-model"
    with Session(app.state.engine) as db, db.begin():
        db.get(center.transfer.PendingReview, rid).expires = now() - timedelta(seconds=1)
    assert not call(c)["recoverable"]
    business(c, path, {"attempt_id": rid}, code=409)
    customer = business(c, "/customers/C-024")
    rid = call(c, "/run", request)["receipt"]["id"]
    body = {"attempt_id": rid, "customer_id": "C-024"}
    draft = business(c, path, body)
    assert draft["profile"] == {**customer["profile"], "max_rent": 3200}
    assert draft["version"] == customer["version"]
    business(c, "/drafts/" + draft["id"] + "/reject", {"revision": 1})
    assert not business(c, "/drafts")
    business(c, path, body, code=409)
    assert business(c, "/customers/C-024") == customer


def test_fiction_task_is_review_bound_and_cannot_become_a_customer(review_trial, monkeypatch):
    from test_api import call as business

    c, op, *_ = review_trial
    monkeypatch.setitem(
        center.ADAPTERS,
        "compatible",
        lambda spec: Reply('{"suggestion":"可考虑该房源","evidence":["近地铁"]}', 100, 50),
    )
    body = {"task": "advisor", "source": "这套房近地铁。", "fictional": True}
    item = call(c, "/cases", body)
    row = {"case_id": item["id"], "revision": 1}
    call(c, "/cases", {**body, "task": "handover"}, 403)
    call(op, "/review", {**row, "decision": "approved"})
    call(c, "/run", {**row, "task": "requirements"}, 409)
    call(c, "/cases", {**row, **body, "task": "requirements"}, 409)
    result = call(c, "/run", {**row, "task": "advisor"})
    assert result["candidate"]["evidence"] == ["近地铁"] and not call(c)["recoverable"]
    business(c, "/drafts/from-model", {"attempt_id": result["receipt"]["id"]}, code=409)
