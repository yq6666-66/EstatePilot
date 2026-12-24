"""Authentication, timestamps, read scope, input hygiene and retry keys."""

import json
import os
import re
import secrets
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import transaction
from app.models import Account, Customer, Environment, Event, Listing, Login, RequestKey

DB = Annotated[Session, Depends(transaction, scope="function")]
LOCAL = timezone(timedelta(hours=8))
INSTANCE = os.getenv("EP_INSTANCE", "demo")
if not re.fullmatch(r"[a-z][a-z0-9-]{0,24}", INSTANCE):
    raise ValueError("演示副本名无效")
COOKIE = "estatepilot_session" if INSTANCE == "demo" else f"estatepilot_session_{INSTANCE}"
RetryKey = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=128,
        description="本次操作的幂等编号。仅同一次重试可复用。",
    ),
]


def now():
    return datetime.now(UTC)


def utc(t: datetime):
    return t.astimezone(UTC) if t.tzinfo else t.replace(tzinfo=UTC)


def iso(t):
    return utc(t).astimezone(LOCAL).isoformat(timespec="seconds") if t else None


def clock(db):
    simulated = db.info["cfg"].env in {"demo", "test"} or db.info.get("trial")
    return utc(db.get(Environment, 1).clock) if simulated else now()


def uid(prefix):
    return f"{prefix}-{uuid4().hex[:14].upper()}"


def token_hash(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def require(value, detail="请补全操作所需字段", status=422):
    if not value:
        raise HTTPException(status, detail)


def check_scope(value):
    require(value, "无权访问该记录，请刷新后重试", 403)


def current_login(request: Request, db: DB) -> Login:
    raw = request.cookies.get(COOKIE, "")
    login = db.get(Login, token_hash(raw))
    require(login and utc(login.expires_at) > now(), "会话失效，请重新登录", 401)
    return login


Auth = Annotated[Login, Depends(current_login)]


def current_user(db: DB, login: Auth) -> Account:
    user = db.get(Account, login.user_id)
    if db.info["cfg"].env == "saas":
        check_scope(user and user.id == db.info["account_id"] and user.id in db.info["active_ids"])
    else:
        check_scope(user and user.store == "store01")
    return user


User = Annotated[Account, Depends(current_user)]


def current_agent(user: User) -> Account:
    check_scope(user.role == "agent")
    return user


Agent = Annotated[Account, Depends(current_agent)]


def customer(db, user, cid, version=None) -> Customer:
    c = db.get(Customer, cid) if cid else None
    check_scope(c and c.store == user.store and c.owner_id == user.id)
    if version is not None:
        require(c.version == version, "客户档案已更新，请刷新后重新核对", 409)
    return c


def listing(db, lid) -> Listing:
    item = db.get(Listing, lid)
    # The catalogue is shared by stores inside the isolated tenant schema.
    check_scope(item and (db.info.get("tenant") or item.store == "store01"))
    return item


def title_of(db, owner_id):
    return db.get(Account, owner_id).name


def parse(s):
    try:
        t = datetime.fromisoformat(s)
    except (ValueError, TypeError):
        raise HTTPException(422, "请选择有效的日期和时间") from None
    require(t.tzinfo and 2000 <= t.year <= 2100, "请使用含时区的时间")
    return utc(t)


def capture(db, c, actor, kind, label, snapshot, action_id=None, at=None):
    # Historical actions stay with their original store. Open work moves with the
    # responsible owner, independently of the member who carried out the action.
    data = {**snapshot, "store": c.store, "actor_store": db.get(Account, actor).store}
    db.add(
        Event(
            id=uid("E"),
            customer_id=c.id,
            actor_id=actor,
            kind=kind,
            label=label,
            at=at or clock(db),
            recorded_at=now(),
            action_id=action_id,
            snapshot=data,
        )
    )


def as_customer(db, c):
    records = db.scalars(select(Event).where(Event.customer_id == c.id).order_by(Event.at, Event.recorded_at))
    history = [{"at": iso(e.at), "text": e.label, "kind": e.kind, "action_id": e.action_id} for e in records]
    return {
        "id": c.id,
        "name": c.name,
        "version": c.version,
        "owner_id": c.owner_id,
        "owner_name": title_of(db, c.owner_id),
        "stage": c.stage,
        "profile": c.profile,
        "history": history,
        "business_version": c.business_version,
    }


def repeat(db, key, user, purpose, body, rid):
    digest = token_hash(json.dumps(body, sort_keys=True, ensure_ascii=False))
    found = db.get(RequestKey, (user.id, purpose, key))
    if found:
        require(secrets.compare_digest(found.fingerprint, digest), "相同请求编号不可替换其他内容", 409)
        return found.record_id
    db.add(RequestKey(user_id=user.id, purpose=purpose, key=key, fingerprint=digest, record_id=rid))
    return None
