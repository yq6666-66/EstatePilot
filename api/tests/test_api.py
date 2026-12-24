"""Request-level simulation. Every case uses a fresh, local synthetic database."""

import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from app.main import create_app
from app.models import Appointment, Event

ROOT = "/api/v1"
CID = "C-024"


def call(c, path, body=None, *, code=200, method=None, key=None):
    res = c.request(
        method or ("GET" if body is None else "POST"),
        ROOT + path,
        json=body,
        headers={"Idempotency-Key": key or uuid4().hex},
    )
    assert res.status_code == code, (path, res.status_code, res.text[:240])
    return res.json() if code != 204 else {}


def login(c, user="zhou"):
    return call(c, "/sessions", {"user_id": user})


def preview(c, action, body, cid=CID, version=2, *, code=200):
    return call(
        c,
        "/actions/preview",
        {"customer_id": cid, "version": version, "action": action, "payload": body},
        code=code,
    )


def commit(c, p, *, code=200, key=None):
    return call(
        c,
        f"/actions/{p['action_id']}/confirm",
        {"confirmation_token": p["confirmation_token"]},
        code=code,
        key=key or p["action_id"],
    )


def do(c, *args, **kwargs):
    return commit(c, preview(c, *args, **kwargs))


def book(lid="A-032", name="栖桐苑", hour="10:00", end="10:30"):
    return {
        "listing_id": lid,
        "start_at": f"2026-12-26T{hour}:00+08:00",
        "end_at": f"2026-12-26T{end}:00+08:00",
        "agreement": f"客户明确同意周六 {hour} 看{name}。",
    }


def task():
    return {"title": "核实周末时间", "due_at": "2026-12-25T09:30:00+08:00"}


def save(c, sample="full", cid=CID, version=2):
    example = next(e for e in call(c, "/examples") if e["id"] == sample)
    d = call(c, "/drafts", {"text": example["text"], "customer_id": cid, "mode": "replay"})
    data = {"draft_id": d["id"], "name": "林女士", "text": d["text"], "profile": d["profile"]}
    data["draft_revision"] = d["revision"]
    return do(c, "profile.save", data, cid, version)


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path.as_posix()}/demo.db")
    with TestClient(create_app()) as c:
        login(c)
        yield c


def test_session_demo_baseline_and_reopen(site):
    assert call(site, "/health")["listings"] == 300
    assert call(site, "/session")["now"].startswith("2026-12-25T09:20")
    assert not call(site, "/appointments")
    assert not call(site, "/outbox")
    assert not [t for t in call(site, "/tasks") if t["customer_id"] == CID]
    lin = call(site, "/customers/C-024")
    assert lin["version"] == 2
    assert lin["profile"]["target"] == 3000
    assert lin["profile"]["max_rent"] is None
    assert lin["profile"]["cat"] is None
    rid = do(site, "task.create", task())["result"]["task_id"]
    with TestClient(create_app()) as other:
        login(other)
        assert [t["id"] for t in call(other, "/tasks")].count(rid) == 1
        assert len(call(other, "/listings")) == 300
        assert call(other, "/appointments") == call(other, "/outbox") == []
        login(other, "xu")
        call(other, "/customers/C-024", code=403)
        call(other, "/tasks/" + rid, code=403)


def test_draft_guard_edit_and_issue_new_customer(site):
    secret = "手机号 13800000000"
    result = call(site, "/drafts", {"text": secret, "mode": "manual"}, code=422)
    assert secret not in str(result)
    call(site, "/drafts", {"text": "这段话未在样例库中", "mode": "replay"}, code=422)
    body = {"text": "请找一套一居", "mode": "manual"}
    d = call(site, "/drafts", body, key="same")
    assert call(site, "/drafts", body, key="same")["id"] == d["id"]
    call(site, "/drafts", {"text": "找两居", "mode": "manual"}, key="same", code=409)
    count = len(call(site, "/customers"))
    payload = {"name": "唐女士", "draft_id": d["id"], "profile": d["profile"], "text": d["text"]}
    preview(site, "profile.save", payload, None, None, code=409)
    payload["draft_revision"] = d["revision"]
    p = preview(site, "profile.save", payload, None, None)
    change = {"profile": {**d["profile"], "rooms": 1}, "revision": 1, "name": "唐女士", "selected": ["rooms"]}
    updated = call(site, "/drafts/" + d["id"], change, method="PATCH")
    assert updated["revision"] == 2 and updated["name"] == "唐女士"
    history = call(site, "/drafts/" + d["id"] + "/revisions")
    assert [item["revision"] for item in history] == [1, 2]
    assert history[0]["profile"] == d["profile"] and history[1]["selected"] == ["rooms"]
    commit(site, p, code=409)
    # A second tab may still be editing v1 when it requests its first preview.
    preview(site, "profile.save", payload, None, None, code=409)
    assert len(call(site, "/customers")) == count
    receipt = do(
        site,
        "profile.save",
        {**payload, "draft_revision": updated["revision"], "profile": updated["profile"]},
        None,
        None,
    )
    assert call(site, "/customers/" + receipt["customer_id"])["profile"]["rooms"] == 1
    assert not call(site, "/drafts")


def test_profile_matching_changes_and_non_writing_trials(site):
    save(site, "update")
    save(site, "metro", version=3)
    request = {"customer_id": CID, "version": 4}
    res = call(site, "/matches/preview", request)
    cases = {r["id"]: r for r in res["items"]}
    assert len(cases) == 300
    assert cases["A-032"]["score"] == 91.11 and cases["B-107"]["score"] == 92.67
    assert cases["C-156"]["group"] == "verify" and cases["D-084"]["group"] == "excluded"
    path = "/recommendation-lists/C-024/items"
    trial = call(site, "/matches/preview", {**request, "profile": {"max_rent": 5000}})
    call(site, path, {"match_id": trial["match_id"], "listing_ids": ["A-032"]}, method="PUT", code=409)
    call(site, path, {"match_id": res["match_id"], "listing_ids": ["C-156"]}, method="PUT", code=422)
    assert call(site, path, {"match_id": res["match_id"], "listing_ids": ["B-107"]}, method="PUT")[
        "listing_ids"
    ] == ["B-107"]
    assert call(site, "/customers/C-024")["profile"]["max_rent"] == 3200
    inp = {
        "text": "公司搬了",
        "affected_paths": ["destination", "exception"],
        "occurred_at": "2026-12-25T09:00:00+08:00",
    }
    sid = do(site, "source.register", inp, version=4)["result"]["source_id"]
    assert call(site, "/matches/" + res["match_id"])["stale"]
    assert not call(site, "/recommendation-lists/C-024")["listing_ids"]
    call(site, "/matches/preview", request, code=409)
    review = {
        "source_id": sid,
        "reason": "补充核实，仅同事搬迁",
        "decision": "unchanged",
        "paths": ["destination"],
    }
    do(site, "source.review", review, version=4)
    assert call(site, "/customers/C-024/sources")[0]["pending"] == ["exception"]
    call(site, "/matches/preview", request, code=409)
    do(site, "source.review", {**review, "paths": ["exception"]}, version=4)
    assert call(site, "/matches/preview", request)["versions"] == res["versions"]


def check_double_submit(c):
    p = preview(c, "appointment.create", book())
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: commit(c, p), range(2)))
    assert results[0] == results[1]
    assert call(c, "/actions/" + p["action_id"])["state"] == "succeeded"
    commit(c, p, key="new", code=409)
    overlap = book("B-107", "澜庭里", "10:15", "10:30")
    preview(c, "appointment.create", overlap, code=409)
    after = book("B-107", "澜庭里", "10:30", "11:00")
    chosen = do(c, "appointment.create", after)
    change = {"appointment_id": chosen["result"]["appointment_id"], **overlap}
    del change["listing_id"]
    preview(c, "appointment.reschedule", change, code=409)
    assert len(call(c, "/appointments")) == 2


def test_reply_weekday_is_not_the_appointment_date(site):
    for evidence in (
        "客户周五回复：我确认周日 10:00 看栖桐苑。",
        "客户周五回复：我确认12月27日周六 10:00 看栖桐苑。",
        "客户周五回复：我确认 10:00 看栖桐苑。",
        "客户周五回复：周六 10:00 看栖桐苑还没确认。",
        "客户周五回复：取消周六 10:00 看栖桐苑。",
        "客户周五回复：周五或周六 10:00 看栖桐苑。",
    ):
        preview(site, "appointment.create", {**book(), "agreement": evidence}, code=422)
    evidence = "模拟客户周五回复：我确认12月26日周六 10:00 看澜庭里。"
    prepared = preview(site, "appointment.create", {**book("B-107", "澜庭里"), "agreement": evidence})
    assert not call(site, "/appointments")
    commit(site, prepared)
    assert call(site, "/appointments")[0]["agreement"] == evidence.replace("：", ":")


def test_double_submit_and_closed_action(site):
    for evidence in (
        "周末可能有时间，等周五再定",
        "栖桐苑 10:00 尚未同意",
        "周日 10:00 看栖桐苑",
        "2026-12-27 10:00 看栖桐苑",
        "周六 10:00 看澜庭里，11:00 看栖桐苑",
    ):
        preview(site, "appointment.create", {**book(), "agreement": evidence}, code=422)
    p = preview(site, "appointment.create", book())
    assert not call(site, "/appointments")
    assert call(site, "/actions/" + p["action_id"] + "/resolve", {})["state"] == "not_applied"
    commit(site, p, code=409)
    check_double_submit(site)
    apt = call(site, "/appointments")[1]
    do(site, "appointment.cancel", {"appointment_id": apt["id"]})
    assert call(site, "/appointments")[1]["status"] == "cancelled"


def test_same_key_different_body_tamper_and_expired_login(site):
    p = preview(site, "message.send", {"text": "本周六是否方便？"})
    path = "/actions/" + p["action_id"] + "/confirm"
    call(site, path, {"confirmation_token": p["confirmation_token"], "text": "替换"}, code=422)
    commit(site, {**p, "confirmation_token": "bad"}, code=403)
    call(site, "/session", method="DELETE", code=204)
    call(site, "/customers", code=401)
    login(site)
    commit(site, p, code=403)
    assert not call(site, "/outbox")
    do(site, "message.send", {"text": "是否方便？"})
    assert len(call(site, "/outbox")) == 1
    login(site, "manager")
    assert call(site, "/reports/store")["followed"] == 0
    call(site, "/tasks", code=403)
    metrics = call(site, "/reports/evaluation")
    assert metrics["accuracy"] is None and metrics["unauthorized_messages"] == 0


def test_rollback_on_failed_audit(site):
    p = preview(site, "appointment.create", book())

    def broken(*args):
        raise RuntimeError("audit-failed")

    event.listen(Event, "before_insert", broken)
    try:
        with pytest.raises(RuntimeError, match="audit-failed"):
            commit(site, p)
    finally:
        event.remove(Event, "before_insert", broken)
    assert call(site, "/appointments") == []
    assert call(site, "/actions/" + p["action_id"])["state"] == "prepared"
    commit(site, p)


def test_handoff_failure_recovery_time_and_history(site):
    h = do(site, "handoff.create", {"to_id": "xu", "summary": "请确认周五时间"})["result"]["handoff_id"]
    login(site, "xu")
    old = preview(site, "handoff.accept", {"handoff_id": h}, None, None)
    assert call(site, "/actions/" + old["action_id"])["state"] == "prepared"
    login(site)
    task_id = do(site, "task.create", task())["result"]["task_id"]
    login(site, "xu")
    assert not call(site, "/handoffs/" + h)["summary"]
    preview(site, "handoff.accept", {"handoff_id": h}, None, None, code=409)
    login(site)
    do(site, "appointment.create", book())
    call(site, "/demo/clock", {"now": "2026-12-25T10:00:00+08:00"})
    new = do(site, "handoff.create", {"to_id": "xu", "summary": "下一步核实押金"})["result"]["handoff_id"]
    login(site, "xu")
    assert len(call(site, "/handoffs/" + new)["appointments"]) == 1
    do(site, "handoff.accept", {"handoff_id": new}, None, None)
    assert call(site, "/tasks/" + task_id)["owner_id"] == "xu"
    assert call(site, "/appointments")[0]["owner_id"] == "xu"
    login(site)
    call(site, "/customers/C-024", code=403)
    call(site, "/tasks/" + task_id, code=403)
    assert not call(site, "/handoffs/" + new)["customer_id"]
    login(site, "manager")
    before = call(site, "/reports/store?as_of=2026-12-25T09:45:00%2B08:00")["overdue_tasks"]
    after = call(site, "/reports/store")["overdue_tasks"]
    assert next(t["owner_name"] for t in before if t["id"] == task_id) == "周宁"
    assert next(t["owner_name"] for t in after if t["id"] == task_id) == "许然"
    assert all(not set(t).intersection(["title", "customer_id", "customer_name"]) for t in after)


def test_feedback_outcome_reports(site):
    call(site, "/demo/clock", {"now": "2026-12-26T12:15:00+08:00"})
    texts = "A-032 临街太吵，B-107 想再问押金"
    for kind in ("advisor", "follow_up", "viewing", "handover"):
        answer = call(site, "/suggestions", {"kind": kind, "customer_id": CID, "text": texts})
        assert answer["suggestion"] or answer["questions"]
    items = [
        {"listing_id": "A-032", "feedback": "临街太吵"},
        {"listing_id": "B-107", "feedback": "想再问押金"},
    ]
    do(site, "visit.create", {"items": items, "visited_at": "2026-12-26T11:40:00+08:00"})
    assert len(call(site, "/visits")[0]["items"]) == 2
    do(site, "stage.set", {"stage": "暂缓", "reason": "搬迁"})
    do(site, "stage.set", {"stage": "持续跟进", "reason": "重新核对"})
    login(site, "manager")
    info = call(site, "/reports/store")
    assert info["visits"] == info["followed"] == 1
    assert call(site, "/reports/store?as_of=2026-12-26T12:00:00%2B08:00")["visits"] == 0
    login(site, "evaluator")
    call(site, "/reports/store", code=403)
    call(site, "/customers", code=403)
    assert call(site, "/reports/evaluation")["live_samples"] == 0


def test_viewing_notes_are_isolated_and_consumed_only_once(site):
    path = "/visit-drafts/" + CID
    empty = call(site, path)
    item = {"listing_id": "B-107", "feedback": "希望再核对押金"}
    data = {
        "revision": 0,
        "items": [{**item, "attitude": "考虑中"}],
        "raw": "B 的押金",
        "visited": "2026-12-25T09:00:00+08:00",
    }
    first = call(site, path, data, method="PUT")
    call(site, path, data, method="PUT", code=409)
    assert first == call(site, path)
    assert not call(site, "/visits")
    payload = {"items": [item], "visited_at": data["visited"], "draft_revision": first["revision"]}
    before = preview(site, "visit.create", payload)
    newer = call(site, path, {**first, "raw": "B 的押金待问"}, method="PUT")
    commit(site, before, code=409)
    preview(site, "visit.create", payload, code=409)
    login(site, "xu")
    call(site, path, code=403)
    login(site)
    do(site, "visit.create", {**payload, "draft_revision": newer["revision"]})
    assert len(call(site, "/visits")) == 1
    assert call(site, path) == empty
    assert call(site, path, data, method="PUT")["revision"] > newer["revision"]
    preview(site, "visit.create", payload, code=409)


def test_openapi_describes_approval_shapes():
    doc = create_app().openapi()
    endpoint = doc["paths"][ROOT + "/actions/preview"]["post"]
    shapes = endpoint["requestBody"]["content"]["application/json"]["schema"]["discriminator"]["mapping"]
    assert "appointment.create" in shapes and "visit.create" in shapes
    assert any(p["name"] == "Idempotency-Key" and p["required"] for p in endpoint["parameters"])


def test_pending_reply_invalidates_handoff_and_old_booking(site):
    hid = do(site, "handoff.create", {"to_id": "xu", "summary": "请核实预算"})["result"]["handoff_id"]
    second = TestClient(site.app)
    try:
        login(second, "xu")
        accept = preview(second, "handoff.accept", {"handoff_id": hid}, None, None)
        old = preview(site, "appointment.create", book())
        source = {
            "text": "上班地点改了",
            "affected_paths": ["destination"],
            "occurred_at": "2026-12-25T08:15:00+08:00",
        }
        sid = do(site, "source.register", source)["result"]["source_id"]
        commit(site, old, code=409)
        commit(second, accept, code=409)
        assert not call(second, "/handoffs/" + hid)["summary"]
        original = call(site, "/customers/" + CID)
        preview(
            site,
            "profile.save",
            {
                "text": "另外的客户回复",
                "name": original["name"],
                "profile": original["profile"],
                "source_ids": [sid],
            },
            code=409,
        )
        assert call(site, "/customers/" + CID + "/sources")[0]["pending"] == ["destination"]
        preview(site, "appointment.create", book(), code=409)
        assert not call(site, "/appointments")
        do(site, "task.create", task())
    finally:
        second.close()


def test_preview_expiry_and_session_changes(site):
    p = preview(site, "message.send", {"text": "想问一下预算范围"})
    call(site, "/demo/clock", {"now": "2026-12-25T09:35:00+08:00"})
    commit(site, p, code=409)
    assert call(site, "/actions/" + p["action_id"])["state"] == "prepared"
    assert call(site, "/actions/" + p["action_id"] + "/resolve", {})["state"] == "not_applied"
    assert not call(site, "/outbox")


def test_replacing_message_invalidates_old_token(site):
    first = preview(site, "message.send", {"text": "原正文"})
    second = preview(site, "message.send", {"text": "核对后正文"})
    third = preview(site, "message.send", {"text": "另一位客户"}, "C-019", 1)
    commit(site, first, code=409)
    commit(site, second, code=409)
    commit(site, third)
    assert [msg["text"] for msg in call(site, "/outbox")] == ["另一位客户"]


def test_partial_fact_review_retains_unresolved_topics(site):
    aid = do(site, "appointment.create", book())["result"]["appointment_id"]
    reply = {
        "text": "上限改为三千二，携猫还在问",
        "affected_paths": ["budget", "cat"],
        "occurred_at": "2026-12-25T09:10:00+08:00",
    }
    sid = do(site, "source.register", reply)["result"]["source_id"]
    current = call(site, "/customers/" + CID)
    do(
        site,
        "profile.save",
        {
            "text": reply["text"],
            "source_ids": [sid],
            "name": current["name"],
            "profile": {**current["profile"], "max_rent": 3200},
        },
    )
    assert call(site, "/customers/" + CID + "/sources")[0]["pending"] == ["cat"]
    assert call(site, "/appointments/" + aid)["requires_review"]
    preview(site, "message.send", {"text": "推荐这套房源"}, version=3, code=409)
    do(site, "appointment.cancel", {"appointment_id": aid}, version=3)
    assert not call(site, "/appointments")[0]["requires_review"]


def test_environment_isolation(site, monkeypatch):
    monkeypatch.setenv("APP_ENV", "demo")
    with pytest.raises(RuntimeError, match="标记"), TestClient(create_app()):
        pass


def confirm_response(client, prepared):
    oid = prepared["action_id"]
    return client.post(
        ROOT + f"/actions/{oid}/confirm",
        headers={"Idempotency-Key": oid},
        json={"confirmation_token": prepared["confirmation_token"]},
    )


def handoff_race(site):
    prepare = {"to_id": "xu", "summary": "周末需核对通勤"}
    p1, p2 = (preview(site, "handoff.create", prepare) for _ in range(2))
    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(lambda p: confirm_response(site, p), [p1, p2]))
    assert sorted(response.status_code for response in outcomes) == [200, 409]
    offers = call(site, "/handoffs")
    assert len(offers) == 1
    hid = offers[0]["id"]
    second = TestClient(site.app)
    try:
        login(second, "xu")
        accept = preview(second, "handoff.accept", {"handoff_id": hid}, None, None)
        withdraw = preview(site, "handoff.withdraw", {"handoff_id": hid}, None, None)
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(confirm_response, [site, second], [withdraw, accept]))
        assert sorted(response.status_code for response in outcomes) == [200, 409]
        owner, other = (site, second) if outcomes[0].status_code == 200 else (second, site)
        assert call(owner, "/customers/" + CID)["owner_id"] == call(owner, "/session")["user"]["id"]
        call(other, "/customers/" + CID, code=403)
        assert call(site, "/handoffs/" + hid)["status"] in ("withdrawn", "accepted")
    finally:
        second.close()


def test_handoff_creation_and_decision_races(site):
    handoff_race(site)


def test_handoff_blocked_by_assignee_schedule(site):
    task_id = do(site, "task.create", task())["result"]["task_id"]
    do(site, "appointment.create", book())
    hid = do(site, "handoff.create", {"to_id": "xu", "summary": "已有周六安排"})["result"]["handoff_id"]
    login(site, "xu")
    conflict = do(site, "appointment.create", book("B-107", "澜庭里"), "C-020", 1)
    preview(site, "handoff.accept", {"handoff_id": hid}, None, None, code=409)
    assert call(site, "/handoffs/" + hid)["status"] == "pending"
    call(site, "/tasks/" + task_id, code=403)
    call(site, "/customers/" + CID, code=403)
    assert len(call(site, "/appointments")) == 1
    do(site, "appointment.cancel", {"appointment_id": conflict["result"]["appointment_id"]}, "C-020", 1)
    do(site, "handoff.accept", {"handoff_id": hid}, None, None)
    assert call(site, "/tasks/" + task_id)["owner_id"] == "xu"
    assert call(site, "/customers/" + CID)["owner_id"] == "xu"
    assert [a["owner_id"] for a in call(site, "/appointments") if a["customer_id"] == CID] == ["xu"]


def test_deadline_change_replaces_offer_not_profile(site):
    monday = call(site, "/customers/" + CID)
    job = {"title": "核实押金", "due_at": "2026-12-27T16:00:00+08:00"}
    tid = do(site, "task.create", job)["result"]["task_id"]
    old = do(site, "handoff.create", {"to_id": "xu", "summary": "周日核实"})["result"]["handoff_id"]
    now = "2026-12-26T12:15:00+08:00"
    call(site, "/demo/clock", {"now": now})
    do(
        site,
        "source.register",
        {"text": "请在周日中午前回复押金", "affected_paths": ["deadline"], "occurred_at": now},
    )
    assert call(site, "/handoffs/" + old)["status"] == "expired"
    assert call(site, "/tasks/" + tid)["due_at"] == job["due_at"]
    assert call(site, "/customers/" + CID)["version"] == monday["version"]
    call(site, "/matches/preview", {"customer_id": CID, "version": monday["version"]})
    do(
        site,
        "task.update",
        {
            **job,
            "task_id": tid,
            "due_at": "2026-12-27T11:30:00+08:00",
            "requested_by_at": "2026-12-27T12:00:00+08:00",
        },
    )
    hid = do(site, "handoff.create", {"to_id": "xu", "summary": "押金按新期限核实"})["result"]["handoff_id"]
    login(site, "xu")
    offer = call(site, "/handoffs/" + hid)
    assert len(offer["tasks"]) == 1 and not offer["appointments"]
    assert offer["tasks"][0]["promised_by_at"] is None
    do(site, "handoff.accept", {"handoff_id": hid}, None, None)
    call(site, "/demo/clock", {"now": "2026-12-27T11:40:00+08:00"})
    login(site, "manager")
    rows = call(site, "/reports/store?owner_id=xu")["overdue_tasks"]
    row = next(t for t in rows if t["id"] == tid)
    assert row["owner_name"] == "许然" and row["minutes"] == 10
    assert "requested_by_at" not in row and "promised_by_at" not in row


@pytest.mark.skipif(not os.getenv("EP_TEST_POSTGRES_URL"), reason="请提供独立 PostgreSQL 17 测试库")
def test_postgresql_fresh_install_and_race(monkeypatch):
    url = os.environ["EP_TEST_POSTGRES_URL"]
    info = make_url(url)
    if info.get_backend_name() != "postgresql" or not (info.database or "").endswith("_test"):
        pytest.fail("只允许独立的 PostgreSQL 测试库（名称以 _test 结尾）")
    engine = create_engine(url)
    with engine.connect() as conn:
        if inspect(conn).get_table_names():
            pytest.fail("请提供空白测试库")
        assert conn.dialect.server_version_info[0] == 17
    engine.dispose()
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", url)
    with TestClient(create_app()) as c:
        login(c)
        assert call(c, "/health")["listings"] == 300
        check_double_submit(c)
        unused_id = preview(c, "task.create", task())["action_id"]
        with c.app.state.engine.connect() as con:
            assert (
                con.scalar(
                    text(
                        "SELECT count(*) FROM pg_constraint WHERE conrelid='appointments'::regclass AND contype='x'"
                    )
                )
                == 3
            )
            # Isolate each exclusion constraint without bypassing ownership in the HTTP API.
            original = con.execute(select(Appointment).order_by(Appointment.start_at)).mappings().first()
            for key in ("owner_id", "listing_id", "customer_id"):
                duplicate = dict(
                    original,
                    owner_id="xu",
                    listing_id="B-107",
                    customer_id="C-020",
                    action_id=unused_id,
                    id="test-overlap",
                )
                duplicate[key] = original[key]
                with pytest.raises(IntegrityError) as conflict, con.begin_nested():
                    con.execute(Appointment.__table__.insert().values(**duplicate))
                assert conflict.value.orig.sqlstate == "23P01"
                assert conflict.value.orig.diag.constraint_name == "no_overlapping_" + key
    with TestClient(create_app()) as other:
        login(other)
        assert len(call(other, "/appointments")) == 2
        handoff_race(other)
