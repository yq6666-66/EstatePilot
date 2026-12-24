"""Version-bound business reviews. Request retries and closing are serialized against confirmation."""

import hmac
from datetime import timedelta

from fastapi import APIRouter, Request
from sqlalchemy import select

from app import business, sharing
from app.common import (
    COOKIE,
    DB,
    Agent,
    Auth,
    RetryKey,
    check_scope,
    clock,
    iso,
    now,
    repeat,
    require,
    uid,
    utc,
)
from app.contracts import Confirm, Preview
from app.core import draft_for, protect
from app.models import Customer, Operation

router = APIRouter()


def proof(request, op):
    secret = request.cookies[COOKIE].encode()
    return hmac.digest(secret, op.id.encode(), "sha256").hex()


def preview_view(request, op):
    return {
        "action_id": op.id,
        "confirmation_token": proof(request, op),
        "summary": op.summary,
        "expires_at": iso(op.expires_at),
    }


def access(db, user, op):
    check_scope(op and op.user_id == user.id)
    if op.customer_id:
        c = db.get(Customer, op.customer_id)
        check_scope(c)
        if c.owner_id != user.id:
            if op.action.startswith("handoff."):
                return False
            sharing.delegated(db, c, user, op.action, op)
        else:
            check_scope(c.store == user.store)
    return True


def receipt(db, user, op):
    visible = access(db, user, op)
    result = op.result or {}
    if not visible:
        result = {k: v for k, v in result.items() if k in {"handoff_id", "status"}}
    return {
        "action_id": op.id,
        "action": op.action,
        "state": op.state,
        "customer_id": op.customer_id if visible else "",
        "result": result,
        "committed_at": iso(op.committed_at),
        "trace_id": op.trace_id,
        "summary": op.summary if visible else "",
    }


def assert_open(db, login, op):
    require(op.state == "prepared" and op.session_id == login.id, "旧审核已关闭或会话已变化，请重新核对", 409)
    require(
        utc(op.real_expires_at) > now() and utc(op.expires_at) > clock(db),
        "预览已过期，请先结束未决操作再重新核对",
        409,
    )


@router.post("/actions/preview")
def preview(body: Preview, request: Request, retry_key: RetryKey, db: DB, user: Agent, login: Auth):
    p = body.payload.model_dump()
    protect(p)
    c = business.target(db, user, body.action, body.customer_id, p, body.version)
    oid = uid("OP")
    repeated = repeat(db, retry_key, user, "preview", body.model_dump(), oid)
    if repeated:
        op = db.get(Operation, repeated)
        access(db, user, op)
        assert_open(db, login, op)
        return preview_view(request, op)
    summary = business.validate(db, user, c, body.action, p)
    if body.action == "message.send":
        # The composer has a single active recipient in this session. Re-previewing
        # a different body or recipient must not leave the old token executable.
        for old in db.scalars(
            select(Operation).where(
                Operation.session_id == login.id,
                Operation.action == "message.send",
                Operation.state == "prepared",
            )
        ):
            old.state = "not_applied"
    draft = draft_for(db, user, p["draft_id"]) if p.get("draft_id") else None
    if draft:
        previous = db.scalar(
            select(Operation).where(
                Operation.draft_id == draft.id,
                Operation.draft_revision == draft.revision,
                Operation.state == "prepared",
            )
        )
        if previous:
            if (
                previous.session_id == login.id
                and previous.payload == p
                and utc(previous.real_expires_at) > now()
                and utc(previous.expires_at) > clock(db)
            ):
                from app.models import RequestKey

                key = db.get(RequestKey, (user.id, "preview", retry_key))
                key.record_id = previous.id
                return preview_view(request, previous)
            previous.state = "not_applied"
            db.flush()
    op = Operation(
        id=oid,
        user_id=user.id,
        session_id=login.id,
        customer_id=c.id if c else None,
        business_version=c.business_version if c else 0,
        profile_version=c.version if c else 0,
        action=body.action,
        payload=p,
        summary=summary,
        trace_id=db.info["trace_id"],
        expires_at=clock(db) + timedelta(minutes=10),
        real_expires_at=now() + timedelta(minutes=10),
        draft_id=draft.id if draft else None,
        draft_revision=draft.revision if draft else None,
    )
    db.add(op)
    sharing.bind(db, c, user, op)
    return preview_view(request, op)


@router.post("/actions/{oid}/confirm")
def confirm(oid: str, body: Confirm, request: Request, retry_key: RetryKey, db: DB, user: Agent, login: Auth):
    op = db.get(Operation, oid)
    access(db, user, op)
    require(
        op.session_id == login.id
        and hmac.compare_digest(proof(request, op).encode(), body.confirmation_token.encode()),
        "确认凭据无效，请重新核对",
        403,
    )
    repeated = repeat(db, retry_key, user, "confirm", {"action_id": oid}, oid)
    if op.state == "succeeded":
        require(repeated == oid, "操作已执行，请查询原回执", 409)
        return receipt(db, user, op)
    assert_open(db, login, op)
    c = business.target(db, user, op.action, op.customer_id, op.payload, op.profile_version, op)
    if c:
        require(c.business_version == op.business_version, "客户状态已变化，请重新核对", 409)
    if op.draft_id:
        require(draft_for(db, user, op.draft_id).revision == op.draft_revision, "草稿已变化，请重新核对", 409)
    business.validate(db, user, c, op.action, op.payload)
    if c and c.owner_id != user.id and not op.action.startswith("handoff."):
        sharing.log(db, "代办确认", f"{c.id} / {op.id} / {op.action}")
    op.result = business.apply(db, user, c, op)
    op.state = "succeeded"
    op.committed_at = clock(db)
    op.trace_id = db.info["trace_id"]
    db.flush()
    return receipt(db, user, op)


@router.get("/actions/{oid}")
def read_action(oid: str, db: DB, user: Agent):
    return receipt(db, user, db.get(Operation, oid))


@router.get("/actions")
def list_actions(db: DB, user: Agent, customer_id: str | None = None):
    stmt = select(Operation).where(
        Operation.user_id == user.id,
        (Operation.customer_id.is_(None))
        | (
            Operation.customer_id.in_(
                select(Customer.id).where(Customer.owner_id == user.id, Customer.store == user.store)
            )
        ),
    )
    if customer_id:
        stmt = stmt.where(Operation.customer_id == customer_id)
    return [
        receipt(db, user, o) for o in db.scalars(stmt.order_by(Operation.real_expires_at.desc()).limit(100))
    ]


@router.post("/actions/{oid}/resolve")
def resolve(oid: str, db: DB, user: Agent):
    op = db.get(Operation, oid)
    access(db, user, op)
    if op.state == "prepared":
        op.state = "not_applied"
    return receipt(db, user, op)
