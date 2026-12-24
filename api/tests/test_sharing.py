"""Cross-store lifecycle in a disposable PostgreSQL registry, with real HTTP sessions."""

import os
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url

from app import sharing
from app.common import LOCAL, now
from app.main import create_app


def call(c, path, body=None, code=200, method=None, **headers):
    res = c.request(
        method or ("GET" if body is None else "POST"),
        "/api/v1" + path,
        json=body,
        headers={"Idempotency-Key": uuid4().hex, **headers},
    )
    assert res.status_code == code, (path, res.status_code, res.text[:220])
    return res.json()


def context(c):
    data = call(c, "/portal")
    c.headers["X-EP-Context"] = data["context"]
    return data


def preview(c, cid, action, payload, code=200):
    return call(
        c, "/actions/preview", {"customer_id": cid, "version": 1, "action": action, "payload": payload}, code
    )


def confirm(c, p, code=200):
    return call(
        c, f"/actions/{p['action_id']}/confirm", {"confirmation_token": p["confirmation_token"]}, code
    )


def do(c, cid, action, payload):
    return confirm(c, preview(c, cid, action, payload))["result"]


def test_demo_sharing_forbidden(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path.as_posix()}/demo.db")
    with TestClient(create_app()) as c:
        call(c, "/sessions", {"user_id": "zhou"})
        call(c, "/sharing", code=403)
        call(c, "/sharing", {"mode": "company", "support_enabled": True}, 403, "PATCH")
        call(c, "/sharing/support/read", {"ticket": "T-999"}, 404)
        assert "sharing_policy" not in inspect(c.app.state.engine).get_table_names()


def policy(admin, mode, support=False):
    return call(admin, "/sharing", {"mode": mode, "support_enabled": support}, method="PATCH")


def session(app, user, psw=None):
    c = TestClient(app, base_url="https://testserver")
    if psw:
        call(c, "/portal/login", {"username": user, "password": psw})
    else:
        call(c, "/portal/register", {"username": user, "password": uuid4().hex, "name": user})
    context(c)
    return c


def join(app, admin, username, store, role="agent"):
    c = session(app, username)
    invite = call(admin, "/portal/invite", {"username": username, "store": store, "role": role})
    call(c, "/portal/accept", {"token": invite["token"]})
    context(c)
    return c


def support_lifecycle(admin, user, operator, cid, enterprise, monkeypatch):
    body = {"customer_id": cid, "staff": "operator", "ticket": "CASE-12", "fields": ["budget"], "minutes": 15}
    header = {"X-Support-Tenant": enterprise}
    ticket = {"ticket": "CASE-12"}
    call(admin, "/sharing/tickets", body, 403)
    policy(admin, "direct", True)
    call(user, "/sharing/tickets", body, 403)
    grant = call(admin, "/sharing/tickets", body)
    call(user, "/sharing/support/read", ticket, 403, **header)
    call(operator, "/sharing/support/read", {"ticket": "CASE-13"}, 403, **header)
    data = call(operator, "/sharing/support/read", ticket, **header)
    assert data["customer"] == {"id": cid, "profile": {"target": 3300, "max_rent": None}}
    call(operator, "/customers/" + cid, code=403, **header)
    call(operator, "/sharing/requests", {"customer_id": cid}, 403, **header)
    with monkeypatch.context() as patch:
        patch.setattr(sharing, "now", lambda: now() + timedelta(minutes=16))
        call(operator, "/sharing/support/read", ticket, 403, **header)
    call(admin, f"/sharing/tickets/{grant['id']}/revoke", {})
    call(operator, "/sharing/support/read", ticket, 403, **header)
    call(admin, "/sharing/tickets", {**body, "ticket": "CASE-13"})
    policy(admin, "direct", False)
    policy(admin, "direct", True)
    call(operator, "/sharing/support/read", {"ticket": "CASE-13"}, 403, **header)
    log = call(admin, "/sharing")["audit"]
    assert any(r["event"] == "支持只读访问" and r["actor"] == "operator" for r in log)


def delegate_lifecycle(admin, other, cid, other_id, store, monkeypatch):
    tag = {"customer_id": cid, "member_id": other_id, "minutes": 2, "fields": ["rooms"]}
    grant = call(admin, "/sharing/grants", tag)
    visible = call(other, "/sharing")["customers"][0]
    assert visible["profile"] == {"rooms": 2} and "history" not in visible and visible["name"] != "林女士"
    call(other, "/customers/" + cid, code=403)
    call(other, "/sharing/grants", tag, 403)
    preview(other, cid, "message.send", {"text": "草稿"}, 403)
    call(admin, f"/sharing/grants/{grant['id']}/revoke", {})
    assert call(other, "/sharing")["customers"] == []
    access = {"customer_id": cid, "role": "agent", "store": store, "actions": ["message.send"], "minutes": 10}
    grant = call(admin, "/sharing/grants", access)
    p = preview(other, cid, "message.send", {"text": "请核实周末时间"})
    assert "林女士" not in p["summary"]
    with monkeypatch.context() as patch:
        patch.setattr(sharing, "now", lambda: now() + timedelta(minutes=11))
        confirm(other, p, 403)
    call(admin, f"/sharing/grants/{grant['id']}/revoke", {})
    call(admin, "/sharing/grants", access)
    confirm(other, p, 403)
    assert call(admin, "/outbox") == []
    do(other, cid, "message.send", {"text": "已确认宠物政策"})
    assert len(call(admin, "/outbox")) == 1
    assert call(other, "/customers") == [] and call(other, "/outbox") == []
    assert call(admin, "/customers/" + cid)["owner_id"] != other_id
    call(admin, "/sharing/grants", {**tag, "actions": ["profile.save"]}, 422)


@pytest.mark.skipif(not os.getenv("EP_TEST_SHARING_URL"), reason="需独立 PostgreSQL 共享权限测试库")
def test_enterprise_http_sharing(monkeypatch):
    url = os.environ["EP_TEST_SHARING_URL"]
    info = make_url(url)
    if info.get_backend_name() != "postgresql" or not (info.database or "").endswith("_test"):
        pytest.fail("只允许独立 PostgreSQL 测试库")
    engine = create_engine(url)
    with engine.connect() as conn:
        assert not inspect(conn).get_table_names()
    engine.dispose()
    psw = uuid4().hex
    for key, value in {
        "APP_ENV": "saas",
        "DATABASE_URL": url,
        "EP_PLATFORM_USERNAME": "operator",
        "EP_PLATFORM_PASSWORD": psw,
    }.items():
        monkeypatch.setenv(key, value)
    app = create_app()
    with TestClient(app, base_url="https://testserver") as admin:
        operator = session(app, "operator", psw)
        call(admin, "/portal/register", {"username": "chief", "password": uuid4().hex, "name": "周宁"})
        context(admin)
        policy_data = {"mode": "company", "support_enabled": True}
        call(admin, "/sharing", policy_data, 403, "PATCH")
        invite = call(operator, "/portal/onboard", {"username": "chief", "name": "合成示范企业"})
        call(admin, "/portal/accept", {"token": invite["token"]})
        wid = context(admin)["active"]
        call(admin, "/portal/stores", {"name": "北店", "region": "总部"})
        call(admin, "/portal/stores", {"name": "南店", "region": "南区"})
        stores = {s["name"]: s["id"] for s in context(admin)["stores"]}
        north = stores["北店"]
        other = join(app, admin, "north", north)
        other_id = call(other, "/session")["user"]["id"]
        old_manager = join(app, admin, "boss1", "store01", "manager")
        new_manager = join(app, admin, "boss2", north, "manager")
        far = join(app, admin, "south", stores["南店"])
        successor = join(app, admin, "next", north)
        call(admin, "/portal/seed", {})
        assert len(call(other, "/listings")) == 300
        cid = do(
            admin,
            None,
            "profile.save",
            {"name": "林女士", "profile": {"target": 3300, "rooms": 2}, "text": "优先近地铁"},
        )["customer_id"]
        assert call(other, "/sharing")["customers"] == []
        support_lifecycle(admin, other, operator, cid, wid, monkeypatch)
        delegate_lifecycle(admin, other, cid, other_id, north, monkeypatch)
        handoff = {"summary": "核实押金", "to_id": other_id}
        stale = preview(admin, cid, "handoff.create", handoff)
        policy(admin, "isolated")
        preview(admin, cid, "handoff.create", handoff, 403)
        policy(admin, "region")
        confirm(admin, stale, 409)
        preview(other, cid, "message.send", {"text": "旧授权不应恢复"}, 403)
        assert call(other, "/sharing")["customers"][0]["profile"]["target"] == 3300
        assert call(far, "/sharing")["customers"] == []
        call(far, "/sharing/requests", {"customer_id": cid}, 403)
        policy(admin, "company")
        assert len(call(far, "/sharing")["customers"]) == 1
        request = call(other, "/sharing/requests", {"customer_id": cid})
        assert call(admin, "/sharing")["requests"][0]["id"] == request["id"]
        start = (now().astimezone(LOCAL) + timedelta(days=2)).replace(
            hour=10, minute=0, second=0, microsecond=0
        )
        do(admin, cid, "task.create", {"title": "核实宠物政策", "due_at": start.isoformat()})
        slot = {
            "listing_id": "A-032",
            "start_at": start.isoformat(),
            "end_at": (start + timedelta(minutes=30)).isoformat(),
            "agreement": "客户明确同意 10:00 看栖桐苑。",
        }
        call(
            admin,
            "/sharing/grants",
            {"customer_id": cid, "member_id": other_id, "actions": ["appointment.create"], "minutes": 10},
        )
        do(other, cid, "appointment.create", slot)
        assert call(admin, "/appointments")[0]["owner_id"] != other_id
        assert call(other, "/appointments") == []
        # The old store keeps its history; open work and stage follow the new owner.
        h = do(admin, cid, "handoff.create", handoff)
        assert call(admin, "/sharing")["requests"] == []
        view = call(other, "/handoffs/" + h["handoff_id"])
        assert "林女士" not in str(view) and slot["agreement"] not in str(view)
        do(other, None, "handoff.accept", h)
        assert call(other, "/appointments")[0]["owner_id"] == other_id
        assert call(other, "/tasks")[0]["owner_id"] == other_id
        assert call(admin, "/customers") == [] and not call(admin, "/handoffs")[0]["summary"]
        assert call(old_manager, "/reports/store")["new_customers"] == 1
        assert call(old_manager, "/reports/store")["stages"] == {}
        assert call(new_manager, "/reports/store")["new_customers"] == 0
        assert call(new_manager, "/reports/store")["stages"] == {"需求确认中": 1}
        assert call(old_manager, "/reports/evaluation")["reviewed"] == 1
        grant = call(
            admin,
            "/sharing/grants",
            {
                "customer_id": cid,
                "member_id": call(successor, "/session")["user"]["id"],
                "minutes": 10,
                "fields": ["name", "profile"],
                "actions": ["profile.save"],
            },
        )
        source = call(successor, "/sharing")["customers"][0]
        assert source["name"] == "林女士" and "history" not in source
        data = {
            "name": source["name"],
            "profile": {**source["profile"], "target": 3510},
            "text": "新的目标租金",
        }
        preview(successor, cid, "profile.save", {**data, "source_ids": ["SRC-DUMMY"]}, 403)
        do(successor, cid, "profile.save", data)
        assert call(other, "/customers/" + cid)["profile"]["target"] == 3510
        assert call(successor, "/customers") == []
        disable = {"username": "north", "enabled": False, "admin": False}
        call(admin, "/portal/member", disable, 409)
        call(admin, "/portal/member", {**disable, "successor": call(successor, "/session")["user"]["id"]})
        assert call(successor, "/customers")[0]["id"] == cid
        assert len(call(successor, "/tasks")) == len(call(successor, "/appointments")) == 1
        assert (
            next(g for g in call(admin, "/sharing")["grants"] if g["id"] == grant["id"])["status"]
            == "revoked"
        )
