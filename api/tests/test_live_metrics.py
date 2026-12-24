"""Only imported, synthetic drafts in disposable SQLite. No model credentials or network."""

import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common import now
from app.domain import validate_profile
from app.main import create_app
from app.models import Account, Customer, Draft, Event, Operation

REPORT = "/reports/evaluation"
TEXT = "虚构访客要两居，月租目标 3500 元左右，上限 3700 元，不带猫。如果步行到云港 15 分钟以内可到 3900 元。"


def request(site, path, body=None, *, method=None, code=200, key=None):
    response = site.request(
        method or ("GET" if body is None else "POST"),
        "/api/v1" + path,
        json=body,
        headers={"Idempotency-Key": key or uuid4().hex},
    )
    assert response.status_code == code, (path, response.text[:200])
    return response.json()


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path.as_posix()}/metrics.db")
    with TestClient(create_app()) as client:
        request(client, "/sessions", {"user_id": "zhou"})
        yield client


def imported(site, changes, *, cid=None, prompt="p1", ms=100, user="zhou"):
    did = "DL-" + uuid4().hex
    with Session(site.app.state.engine) as db:
        customer = db.get(Customer, cid) if cid else None
        base = validate_profile(customer.profile if customer else {})
        content = {
            "profile": validate_profile({**base, **changes}),
            "evidence": dict.fromkeys(changes, TEXT),
            "unverified": ["viewing"],
            "origin": {
                "model": "vendor/model",
                "version": "v2",
                "prompt": prompt,
                "elapsed_ms": ms,
                "case_id": "hidden-case",
                "revision": 3,
                "attempt_id": "hidden-attempt",
            },
        }
        db.add(
            Draft(
                id=did,
                mode="live",
                customer_id=cid,
                user_id=user,
                version=customer.version if customer else 0,
                source=TEXT,
                initial={**content, "base_profile": base},
                current=content,
                duration_ms=99999,
                created_at=now(),
            )
        )
        db.commit()
    return did


def preview(site, did, **edits):
    draft = request(site, "/drafts/" + did)
    return request(
        site,
        "/actions/preview",
        {
            "action": "profile.save",
            "customer_id": draft["customer_id"],
            "version": draft["version"] or None,
            "payload": {
                "name": "虚拟访客",
                "text": draft["text"],
                "profile": draft["profile"] | edits,
                "draft_id": did,
                "draft_revision": draft["revision"],
            },
        },
    )


def commit(site, action):
    return request(
        site,
        f"/actions/{action['action_id']}/confirm",
        {"confirmation_token": action["confirmation_token"]},
        key=action["action_id"],
    )


def test_only_confirmed_reviews_count_and_field_totals_are_reproducible(site):
    request(site, REPORT, code=403)
    did = imported(site, {"target": 3500, "max_rent": 3700, "cat": False, "rooms": 2}, cid="C-019")
    # Original target and rooms are identical to the proposal. An unchecked budget stays empty.
    draft = request(site, "/drafts/" + did)
    request(
        site,
        "/drafts/" + did,
        {"profile": {**draft["profile"], "target": 3450}, "revision": 1},
        method="PATCH",
    )
    p = preview(site, did, max_rent=None, viewing="人工补问", area="人工补录")
    assert commit(site, p) == commit(site, p)
    manual = request(site, "/drafts", {"text": "虚构场景", "mode": "manual"})
    commit(site, preview(site, manual["id"], rooms=1))
    request(site, "/drafts", {"text": request(site, "/examples")[0]["text"], "mode": "replay"})
    request(site, "/sessions", {"user_id": "manager"})
    data = request(site, REPORT)
    live = data["live"]
    assert data["live_samples"] == live["reviewed"] == live["drafts"] == 1
    assert data["manual_drafts"] == data["replay_drafts"] == data["reviewed"] == data["edited"] == 1
    assert live["accepted"] == live["modified"] == live["not_adopted"] == live["unchanged"] == 1
    assert live["manual"] == live["applied"] == 2
    assert data["edit_rate"] == live["edit_rate"] == 0.5
    assert data["accuracy"] is data["time_saved"] is None
    fields = {row["path"]: row for row in live["fields"]}
    assert set(fields) == {"target", "rooms", "cat", "max_rent", "viewing", "area"}
    assert fields["target"]["modified"] == fields["cat"]["accepted"] == fields["rooms"]["unchanged"] == 1
    assert fields["viewing"]["manual"] == fields["area"]["manual"] == fields["max_rent"]["not_adopted"] == 1
    assert fields["max_rent"]["edit_rate"] is None
    serialized = json.dumps(data, ensure_ascii=False)
    for secret in (TEXT, did, "hidden-case", "hidden-attempt", "虚拟访客", "C-019", "人工补问", "人工补录"):
        assert secret not in serialized
    with Session(site.app.state.engine) as db:
        # Historical payloads without a precomputed breakdown must not read today's profile.
        event = db.scalar(select(Event).where(Event.action_id == p["action_id"]))
        event.snapshot = {k: v for k, v in event.snapshot.items() if k != "live_fields"}
        db.get(Customer, "C-019").profile = validate_profile({"rooms": 4})
        db.commit()
    assert request(site, REPORT) == data


def test_pending_rejected_and_missing_receipts_do_not_enter_denominator(site):
    preview(site, imported(site, {"cat": False}, ms=0))
    did = imported(site, {"cat": False}, ms=None)
    request(site, f"/drafts/{did}/reject", {"revision": 1})
    p = preview(site, imported(site, {"cat": False}, ms=-1))
    commit(site, p)
    with Session(site.app.state.engine) as db:
        db.get(Operation, p["action_id"]).state = "not_applied"
        db.commit()
    request(site, "/sessions", {"user_id": "evaluator"})
    data = request(site, REPORT)
    live = data["live"]
    assert data["live_samples"] == live["applied"] == 0
    assert data["edit_rate"] is None and not live["fields"]
    assert live["drafts"] == 3 and live["pending"] == live["rejected"] == live["unconfirmed"] == 1
    assert live["timed"] == 1 and live["p50_ms"] == live["p95_ms"] == 0


def test_no_comparable_fields_and_redacted_history(site):
    did = imported(site, {"target": 3500, "rooms": 2}, prompt="sk-" + "this-is-not-a-credential")
    with Session(site.app.state.engine) as db:
        draft = db.get(Draft, did)
        draft.initial = {**draft.initial, "evidence": {"target": "没有这句原话", "rooms": TEXT}}
        db.commit()
    p = preview(site, did, rooms=None)
    commit(site, p)
    with Session(site.app.state.engine) as db:
        event = db.scalar(select(Event).where(Event.action_id == p["action_id"]))
        extra = {"隐藏字段": "modified", "viewing": "隐藏文字"}
        event.snapshot = {**event.snapshot, "live_fields": {**event.snapshot["live_fields"], **extra}}
        db.commit()
    request(site, "/sessions", {"user_id": "manager"})
    live = request(site, REPORT)["live"]
    assert live["reviewed"] == live["not_adopted"] == live["manual"] == 1
    assert live["applied"] == 0 and live["edit_rate"] is None
    assert {item["path"] for item in live["fields"]} == {"target", "rooms"}
    assert live["versions"][0]["prompt"] == "未知"


def test_prompt_latency_distribution_and_store_scope(site):
    with Session(site.app.state.engine) as db:
        db.add(Account(id="remote", name="异店", role="agent", store="store02"))
        db.commit()
    imported(site, {"rooms": 2}, user="remote", prompt="other-store", ms=9000)
    p = preview(site, imported(site, {"rooms": 2}, prompt="other-store", ms=999))
    commit(site, p)
    with Session(site.app.state.engine) as db:
        event = db.scalar(select(Event).where(Event.action_id == p["action_id"]))
        event.snapshot = {**event.snapshot, "actor_store": "store02"}
        db.commit()
    for ms in (900, 100, 200):
        commit(site, preview(site, imported(site, {"rooms": 2}, ms=ms)))
    exception = {"destination": "云港", "transport": "步行", "minutes": 15, "max_rent": 3900}
    did = imported(site, {"max_rent": 3700, "exception": exception}, prompt="p2", ms=None)
    commit(site, preview(site, did, exception={**exception, "minutes": 10}))
    request(site, "/sessions", {"user_id": "manager"})
    live = request(site, REPORT)["live"]
    assert live["timed"] == 3 and live["drafts"] == live["reviewed"] == 4
    assert live["p50_ms"] == 200 and live["p95_ms"] == 900
    a, b = live["versions"]
    assert a["prompt"] == "p1" and a["p50_ms"] == 200 and a["p95_ms"] == 900 and a["edit_rate"] == 0
    assert b["prompt"] == "p2" and b["p50_ms"] is b["p95_ms"] is None and b["timed"] == 0
    assert b["modified"] == 1 and b["applied"] == 5 and b["edit_rate"] == 0.2
    assert [f["path"] for f in live["fields"] if f["modified"]] == ["exception.minutes"]
    assert live["edit_rate"] == 1 / 8
