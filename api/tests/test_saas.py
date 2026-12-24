"""Dedicated PostgreSQL database. Prove schema isolation, lifecycle and recovery over the HTTP API."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.common import now
from app.db import Settings, initialize, settings
from app.main import create_app
from app.portal import cleanup
from app.saas import Identity, Invitation, Workspace


def test_postgres_required(monkeypatch):
    monkeypatch.setenv("APP_ENV", "saas")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValueError, match="PostgreSQL"):
        settings()


def call(c, path, body=None, status=200):
    response = c.request(
        "GET" if body is None else "POST",
        "/api/v1" + path,
        json=body,
        headers={"Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == status, (path, response.status_code, response.text[:160])
    return response.json()


def refresh(c):
    value = call(c, "/portal")
    c.headers["X-EP-Context"] = value["context"]
    return value


def user(app, name, pw=None):
    c = TestClient(app, base_url="https://testserver", client=(f"{name}.test", 50000))
    if pw:
        call(c, "/portal/login", {"username": name, "password": pw})
    else:
        call(c, "/portal/register", {"name": name, "username": name, "password": uuid4().hex})
    refresh(c)
    return c


@pytest.fixture(scope="module")
def registry():
    url = os.getenv("EP_TEST_SAAS_URL")
    if not url:
        pytest.skip("需要空白 PostgreSQL 企业测试库")
    assert make_url(url).get_backend_name() == "postgresql" and make_url(url).database.endswith("_test")
    engine = create_engine(url)
    assert not inspect(engine).get_table_names()
    engine.dispose()
    with pytest.MonkeyPatch.context() as monkey:
        password = uuid4().hex
        monkey.setenv("APP_ENV", "saas")
        monkey.setenv("EP_PUBLIC", "0")
        monkey.setenv("EP_INSTANCE", "integration")
        monkey.setenv("DATABASE_URL", url)
        monkey.setenv("EP_PLATFORM_PASSWORD", password)
        monkey.setenv("EP_PLATFORM_USERNAME", "operator")
        with TestClient(create_app()) as live:
            yield live.app, password


def test_separate_workspaces_and_old_windows(registry):
    app, _pw = registry
    a, b = user(app, "tenant_a"), user(app, "tenant_b")
    sa, sb = refresh(a), refresh(b)
    assert sa["active"] != sb["active"]
    assert call(a, "/customers/C-024")["name"] == call(b, "/customers/C-024")["name"]
    old = call(b, "/session")["now"]
    call(a, "/demo/clock", {"now": "2026-12-26T10:00:00+08:00"})
    assert call(b, "/session")["now"] == old != call(a, "/session")["now"]
    call(b, "/portal/switch", {"id": sa["active"]}, 403)
    call(a, "/portal/switch", {"id": sa["active"], "account_id": "evaluator"}, 403)
    call(a, "/sessions", {"user_id": "manager"}, 403)
    call(a, "/portal/switch", {"id": sa["active"], "account_id": "manager"})
    call(a, "/session", status=409)
    refresh(a)
    assert call(a, "/session")["user"]["role"] == "manager"
    call(a, "/customers", status=403)
    call(a, "/portal/logout", {})
    call(a, "/session", status=401)


def test_approval_invitation_binding_and_recovery(registry):
    app, pw = registry
    actor = user(app, "owner_c")
    other = user(app, "owner_d")
    op = user(app, "operator", pw)
    call(op, "/customers", status=403)
    call(actor, "/portal/apply", {"name": "青屿租赁"})
    key = refresh(actor)["applications"][0]["id"]
    call(actor, "/portal/review", {"id": key, "approve": True}, 403)
    token = call(op, "/portal/review", {"id": key, "approve": True})["token"]
    call(op, "/portal/review", {"id": key, "approve": True}, 409)
    call(other, "/portal/accept", {"token": token}, 403)
    call(actor, "/portal/accept", {"token": token})
    data = refresh(actor)
    assert len(data["spaces"]) == 2 and data["members"][0]["admin"]
    call(actor, "/portal/accept", {"token": token}, 403)
    assert call(actor, "/customers") == []
    call(actor, "/portal/member", {"username": "owner_c", "enabled": False, "admin": False}, 409)
    call(actor, "/portal/seed", {})
    call(actor, "/portal/seed", {}, 409)
    call(actor, "/portal/stores", {"name": "第二门店", "region": "东区"})
    assert len(refresh(actor)["stores"]) == 2
    invite = {"username": "owner_d", "role": "agent", "store": "store01", "admin": True}
    token = call(actor, "/portal/invite", invite)["token"]
    call(actor, "/portal/revoke", {"id": token})
    call(other, "/portal/accept", {"token": token}, 403)
    token = call(actor, "/portal/invite", invite)["token"]
    with Session(app.state.engine) as db, db.begin():
        db.get(Invitation, token).expires_at = now() - timedelta(seconds=1)
    call(other, "/portal/accept", {"token": token}, 403)
    token = call(actor, "/portal/invite", invite)["token"]
    call(other, "/portal/accept", {"token": token})
    assert refresh(other)["active"] == data["active"]
    call(actor, "/portal/member", {"username": "owner_c", "enabled": True, "admin": False})
    call(actor, "/portal/stores", {"name": "不能建店", "region": "东区"}, 403)
    with TestClient(create_app(), base_url="https://testserver") as reboot:
        reboot.cookies.update(other.cookies)
        assert len(refresh(reboot)["stores"]) == 2


def test_expiry_and_late_cleanup(registry):
    app, _ = registry
    c = user(app, "short_trial")
    trial = refresh(c)["active"]
    with Session(app.state.engine) as db, db.begin():
        db.get(Workspace, trial).expires_at = now() + timedelta(minutes=1)
    call(c, "/portal/switch", {"id": trial})
    assert refresh(c)["active"] == trial
    with Session(app.state.engine) as db, db.begin():
        cleanup(db)
        assert db.get(Workspace, trial).expires_at > now() + timedelta(days=6)
        db.get(Workspace, trial).expires_at = now() - timedelta(minutes=1)
    call(c, "/customers", status=403)
    with Session(app.state.engine) as db, db.begin():
        cleanup(db)
        cleanup(db)
        assert db.get(Identity, "short_trial") and db.get(Workspace, trial) is None
        assert not db.scalar(text("select count(*) from pg_namespace where nspname=:name"), {"name": trial})
    assert not refresh(c)["active"]
    call(c, "/portal/trial", {})
    assert refresh(c)["active"] != trial


def test_guest_and_platform_separation(registry):
    app, _pw = registry
    c = TestClient(app, base_url="https://testserver")
    assert not call(c, "/portal")["principal"]
    call(c, "/portal/guest", {})
    assert refresh(c)["guest"]
    call(c, "/portal/apply", {"name": "不允许"}, 403)
    call(c, "/portal/onboard", {"name": "新店", "username": "tenant_b"}, 403)
    assert (
        c.post("/api/v1/portal/guest", headers={"Origin": "https://unrelated.invalid"}, json={}).status_code
        == 403
    )
    assert c.get("/api/v1/portal").headers.get("cache-control") == "no-store"
    with Session(app.state.engine) as db, db.begin():
        w = db.get(Workspace, refresh(c)["active"])
        w.expires_at = now() - timedelta(seconds=1)
        db.flush()
        cleanup(db)
        assert not db.scalar(select(Identity).where(Identity.guest))
    call(c, "/session", status=401)


def test_non_saas_process_refuses_registry(registry):
    app, _ = registry
    with pytest.raises(RuntimeError, match="拒绝"):
        initialize(app.state.engine, Settings("demo", os.environ["EP_TEST_SAAS_URL"]))


@pytest.mark.parametrize(("key", "value"), [("EP_PUBLIC", "1"), ("EP_INSTANCE", "public")])
def test_public_process_refuses_test_registry(registry, monkeypatch, key, value):
    app, _ = registry
    monkeypatch.setenv(key, value)
    monkeypatch.setenv("EP_PLATFORM_USERNAME", "must_not_be_created")
    with pytest.raises(RuntimeError, match="公开体验站禁止连接测试数据库"):
        initialize(app.state.engine, settings())
    with Session(app.state.engine) as db:
        assert not db.get(Identity, "must_not_be_created")


def test_full_trial_capacity_still_allows_enterprise_onboarding(registry, monkeypatch):
    app, password = registry
    op = user(app, "operator", password)
    with monkeypatch.context() as capped:
        capped.setenv("EP_TRIAL_LIMIT", "0")
        guest = TestClient(app, base_url="https://testserver")
        call(guest, "/portal/guest", {}, 503)
        assert not refresh(guest)["principal"]
        owner = user(app, "no_trial_owner")
        data = refresh(owner)
        assert data["principal"] == "no_trial_owner" and data["trial_full"]
        assert data["active"] is None and not data["spaces"]
        call(owner, "/portal/trial", {}, 503)
        call(owner, "/portal/apply", {"name": "海桥租赁"})
        key = refresh(owner)["applications"][0]["id"]
        call(op, "/portal/review", {"id": key, "approve": True})
        invitation = refresh(owner)["invitations"][0]
        assert invitation["store_name"] == "总店" and invitation["admin"]
        call(owner, "/portal/accept", {"token": invitation["token"]})
        spaces = refresh(owner)["spaces"]
        assert len(spaces) == 1 and spaces[0]["kind"] == "enterprise"
        assert call(owner, "/customers") == []
    assert not refresh(owner)["trial_full"]
    call(owner, "/portal/trial", {})
    assert {space["kind"] for space in refresh(owner)["spaces"]} == {"trial", "enterprise"}


def test_member_invitation_has_one_explicit_permission_set(registry):
    app, password = registry
    op = user(app, "operator", password)
    owner, member = user(app, "invite_admin"), user(app, "invite_receiver")
    invite = call(op, "/portal/onboard", {"name": "虹桥租赁", "username": "invite_admin"})
    call(owner, "/portal/accept", {"token": invite["token"]})
    refresh(owner)
    call(owner, "/portal/stores", {"name": "虹桥二店", "region": "东区"})
    store = next(s["id"] for s in refresh(owner)["stores"] if s["name"] == "虹桥二店")
    first = {"username": "invite_receiver", "role": "manager", "store": store, "admin": True}
    token = call(owner, "/portal/invite", first)["token"]
    replacement = {"username": "Invite_Receiver", "role": "agent", "store": "store01", "admin": False}
    call(owner, "/portal/invite", replacement, 409)
    for rows in (refresh(owner)["issued"], refresh(member)["invitations"]):
        assert len(rows) == 1
        assert rows[0]["store"] == store and rows[0]["store_name"] == "虹桥二店"
        assert rows[0]["role"] == "manager" and rows[0]["admin"]
    call(owner, "/portal/revoke", {"id": token})
    new_token = call(owner, "/portal/invite", replacement)["token"]
    call(member, "/portal/accept", {"token": token}, 403)
    call(member, "/portal/accept", {"token": new_token})
    data = refresh(member)
    joined = next(s for s in data["spaces"] if s["id"] == data["active"])
    assert not joined["admin"] and joined["store_name"] == "总店"
    assert call(member, "/session")["user"]["role"] == "agent"


def test_enterprise_lock_does_not_block_another_workspace(registry):
    app, pw = registry
    op = user(app, "operator", pw)
    first, second = user(app, "east_office"), user(app, "west_office")
    for account, c in (("east_office", first), ("west_office", second)):
        invite = call(op, "/portal/onboard", {"username": account, "name": "同名租赁门店"})
        call(c, "/portal/accept", {"token": invite["token"]})
        refresh(c)
    a, b = refresh(first)["active"], refresh(second)["active"]
    assert a != b
    with Session(app.state.engine) as db, db.begin():
        db.get(Workspace, a, with_for_update=True)
        with ThreadPoolExecutor(max_workers=1) as pool:
            request = pool.submit(call, second, "/portal/stores", {"name": "滨江分店", "region": "西区"})
            try:
                assert request.result(timeout=10)["ok"]
            finally:
                db.rollback()
    assert len(refresh(first)["stores"]) == 1 and len(refresh(second)["stores"]) == 2
    call(first, "/portal/switch", {"id": b}, 403)
    call(second, "/portal/switch", {"id": a}, 403)
