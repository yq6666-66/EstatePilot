"""Public entry points for synthetic trials and enterprise membership."""

import os
import secrets
from datetime import timedelta
from threading import BoundedSemaphore

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from app.ai import guard_text
from app.common import COOKIE, check_scope, iso, now, require, token_hash, uid
from app.models import Account, Listing, Login
from app.saas import (
    Application,
    Attempt,
    Audit,
    Identity,
    Invitation,
    Membership,
    PortalDB,
    PortalSession,
    Store,
    Workspace,
    matches_password,
    password_digest,
    portal_auth,
    provision,
    schema_name,
    select_schema,
)

router = APIRouter(prefix="/portal")
password_slots = BoundedSemaphore(3)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Input):
    username: str = Field(pattern=r"^[a-zA-Z0-9_]{3,32}$")
    password: str = Field(min_length=10, max_length=100)


class Register(Credentials):
    name: str = Field(min_length=1, max_length=30)


class Target(Input):
    id: str = Field(min_length=1, max_length=100)


class Switch(Target):
    account_id: str | None = None


class Named(Input):
    name: str = Field(min_length=1, max_length=48)


class Region(Named):
    region: str = Field(min_length=1, max_length=30)


class Review(Target):
    approve: bool


class Onboard(Named):
    username: str


class Accept(Input):
    token: str = Field(min_length=1, max_length=128)


class Invite(Input):
    username: str
    role: str = Field(pattern="^(agent|manager)$")
    store: str
    admin: bool = False


class Edit(Input):
    username: str
    enabled: bool
    admin: bool
    successor: str | None = None


def label(value):
    guard_text(value)
    require(value.strip() and value.isprintable(), "名称不能为空或包含控制字符")
    return value.strip()


def log(db, actor, action, subject, wid=""):
    db.add(Audit(actor=actor.username, action=action, subject=subject, workspace_id=wid))


def throttle(request, db, bucket, maximum):
    # Count attempts outside the business transaction, including failed logins.
    ip = request.client.host if request.client else "local"
    key = token_hash(bucket + ":" + ip)
    with Session(db.get_bind()) as gate, gate.begin():
        gate.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": key})
        counter = gate.get(Attempt, key)
        if not counter or counter.until <= now():
            gate.merge(Attempt(key=key, until=now() + timedelta(minutes=10), calls=1))
        else:
            require(counter.calls < maximum, "操作较频繁，请稍后重试", 429)
            counter.calls += 1


def live_spaces(db, username):
    return db.execute(
        select(Workspace, Membership)
        .join(Membership, Membership.workspace_id == Workspace.id)
        .where(
            Membership.username == username,
            Membership.enabled,
            (Workspace.expires_at.is_(None)) | (Workspace.expires_at > now()),
        )
        .order_by(Workspace.created.desc())
    ).all()


def cleanup(db):
    """Repeatable, bounded reclamation. Access expiry also applies before the sweep."""
    from app.ai.center import purge_workspace
    from app.ai.transfer import sweep

    sweep(db)
    db.execute(delete(PortalSession).where(PortalSession.expires_at <= now()))
    db.execute(delete(Attempt).where(Attempt.until <= now()))
    for link in db.scalars(
        select(Invitation)
        .where(Invitation.status == "pending", Invitation.expires_at <= now())
        .with_for_update(skip_locked=True)
        .limit(100)
    ):
        link.status = "expired"
        if link.application_id:
            db.get(Application, link.application_id).status = "expired"
    for w in db.scalars(
        select(Workspace)
        .where(Workspace.kind == "trial", Workspace.expires_at <= now())
        .limit(10)
        .with_for_update(skip_locked=True)
    ):
        purge_workspace(db, w.id)
        usernames = list(db.scalars(select(Membership.username).where(Membership.workspace_id == w.id)))
        db.execute(
            update(PortalSession)
            .where(PortalSession.workspace_id == w.id)
            .values(workspace_id="", account_id="", context=secrets.token_urlsafe(18))
        )
        db.execute(delete(Store).where(Store.workspace_id == w.id))
        db.execute(delete(Membership).where(Membership.workspace_id == w.id))
        db.execute(text(f'DROP SCHEMA "{schema_name(w.id)}" CASCADE'))
        db.execute(
            delete(PortalSession).where(
                PortalSession.username.in_(
                    select(Identity.username).where(Identity.username.in_(usernames), Identity.guest)
                )
            )
        )
        db.execute(delete(Identity).where(Identity.username.in_(usernames), Identity.guest))
        db.delete(w)
    db.flush()


def trials_full(db):
    limit = int(os.getenv("EP_TRIAL_LIMIT", "60"))
    active = (
        select(func.count())
        .select_from(Workspace)
        .where(Workspace.kind == "trial", Workspace.expires_at > now())
    )
    return db.scalar(active) >= limit


def make_trial(db, person, *, optional=False):
    db.execute(text("SELECT pg_advisory_xact_lock(8077352)"))
    cleanup(db)
    require(
        not any(w.kind == "trial" for w, _ in live_spaces(db, person.username)), "已有可使用的试用空间", 409
    )
    if trials_full(db):
        # Only registration can continue without a workspace. Other errors still roll back.
        require(optional, "当前试用名额已满，请稍后再试", 503)
        return None
    w = provision(db, "访客体验" if person.guest else "个人试用", trial=True, guest=person.guest)
    db.add(Membership(username=person.username, workspace_id=w.id, account_id="zhou"))
    db.flush()
    return w


def activate(db, s, person, wid, account=None):
    w = db.scalar(select(Workspace).where(Workspace.id == wid).with_for_update())
    member = db.get(Membership, (person.username, wid))
    check_scope(w and member and member.enabled and (not w.expires_at or w.expires_at > now()))
    target = account or member.account_id
    check_scope(target == member.account_id or (w.kind == "trial" and target in {"zhou", "xu", "manager"}))
    if w.kind == "trial" and not person.guest:
        w.expires_at = now() + timedelta(days=7)
    select_schema(db, w.id)
    s.workspace_id = w.id
    s.account_id = target
    s.context = secrets.token_urlsafe(18)
    db.execute(delete(Login).where((Login.id == s.id) | (Login.expires_at <= now())))
    db.add(Login(id=s.id, user_id=target, expires_at=s.expires_at, mode="replay"))
    db.flush()


def start(db, request, response, person, wid=""):
    raw = secrets.token_urlsafe(32)
    db.execute(delete(PortalSession).where(PortalSession.id == token_hash(request.cookies.get(COOKIE, ""))))
    s = PortalSession(
        id=token_hash(raw),
        username=person.username,
        expires_at=now() + timedelta(hours=2 if person.guest else 8),
    )
    db.add(s)
    db.flush()
    if wid:
        activate(db, s, person, wid)
    response.set_cookie(
        COOKIE,
        raw,
        max_age=7200 if person.guest else 28800,
        httponly=True,
        secure=request.url.scheme == "https" or os.getenv("EP_PUBLIC") == "1",
        samesite="strict",
        path="/api/v1",
    )
    return {"ok": True}


@router.post("/register")
def register(body: Register, request: Request, response: Response, db: PortalDB):
    throttle(request, db, "signup", 10)
    username = body.username.lower()
    require(not db.get(Identity, username) and not username.startswith("guest_"), "账号不可用", 409)
    require(password_slots.acquire(blocking=False), "请稍后再试", 429)
    try:
        person = Identity(username=username, name=label(body.name), password=password_digest(body.password))
    finally:
        password_slots.release()
    db.add(person)
    db.flush()
    w = make_trial(db, person, optional=True)
    return start(db, request, response, person, w.id if w else "")


@router.post("/guest")
def guest(request: Request, response: Response, db: PortalDB):
    throttle(request, db, "guest", 12)
    person = Identity(username="guest_" + secrets.token_hex(10), name="访客", password="", guest=True)
    db.add(person)
    db.flush()
    w = make_trial(db, person)
    return start(db, request, response, person, w.id)


@router.post("/login")
def login(body: Credentials, request: Request, response: Response, db: PortalDB):
    throttle(request, db, "login", 30)
    person = db.get(Identity, body.username.lower())
    require(password_slots.acquire(blocking=False), "请稍后重试", 429)
    try:
        valid = matches_password(body.password, person.password if person else "")
    finally:
        password_slots.release()
    require(valid and person and not person.guest, "账号或密码不正确", 401)
    spaces = live_spaces(db, person.username)
    return start(db, request, response, person, spaces[0][0].id if spaces else "")


@router.post("/logout")
def logout(request: Request, response: Response, db: PortalDB):
    session, _ = portal_auth(db, request)
    db.delete(session)
    response.delete_cookie(COOKIE, path="/api/v1")
    return {"ok": True}


@router.post("/switch")
def switch(body: Switch, request: Request, db: PortalDB):
    session, person = portal_auth(db, request)
    activate(db, session, person, body.id, body.account_id)
    return {"ok": True}


@router.post("/trial")
def trial(request: Request, db: PortalDB):
    session, person = portal_auth(db, request)
    check_scope(not person.guest and not person.platform)
    w = make_trial(db, person)
    activate(db, session, person, w.id)
    return {"ok": True}


@router.post("/apply")
def apply(body: Named, request: Request, db: PortalDB):
    _, p = portal_auth(db, request)
    check_scope(not p.guest and not p.platform)
    db.execute(select(Identity).where(Identity.username == p.username).with_for_update())
    require(
        not db.scalar(
            select(Application).where(Application.username == p.username, Application.status == "pending")
        ),
        "已有待审核申请",
        409,
    )
    db.add(Application(id=uid("A"), name=label(body.name), username=p.username))
    log(db, p, "提交企业申请", label(body.name))
    return {"ok": True}


def issue(db, person, username, name, wid="", store="store01", role="agent", admin=True, application_id=None):
    username = username.lower()
    recipient = db.get(Identity, username)
    require(recipient and not recipient.guest and not recipient.platform, "请指定已注册的普通账号")
    invitation = Invitation(
        id=secrets.token_urlsafe(28),
        username=username,
        issued_by=person.username,
        workspace_id=wid,
        name=name,
        store=store,
        role=role,
        admin=admin,
        application_id=application_id,
        expires_at=now() + timedelta(hours=48),
    )
    db.add(invitation)
    log(db, person, "签发邀请", username, wid)
    return {"ok": True, "token": invitation.id}


@router.post("/onboard")
def onboard(body: Onboard, request: Request, db: PortalDB):
    _, p = portal_auth(db, request)
    check_scope(p.platform)
    return issue(db, p, body.username, label(body.name))


@router.post("/review")
def review(body: Review, request: Request, db: PortalDB):
    _, p = portal_auth(db, request)
    check_scope(p.platform)
    a = db.get(Application, body.id, with_for_update=True)
    require(a and a.status == "pending", "申请已处理或不存在", 409)
    a.status = "approved" if body.approve else "rejected"
    log(db, p, "批准申请" if body.approve else "驳回申请", a.name)
    if body.approve:
        return issue(db, p, a.username, a.name, application_id=a.id)
    return {"ok": True}


def managed(db, request):
    s, p = portal_auth(db, request)
    w = db.get(Workspace, s.workspace_id, with_for_update=True)
    m = db.get(Membership, (p.username, s.workspace_id))
    check_scope(w and w.kind == "enterprise" and m and m.enabled and m.admin)
    select_schema(db, w.id)
    return w, p


@router.post("/stores")
def add_store(body: Region, request: Request, db: PortalDB):
    w, p = managed(db, request)
    db.add(Store(workspace_id=w.id, id=uid("ST"), name=label(body.name), region=label(body.region)))
    log(db, p, "新增门店", body.name, w.id)
    return {"ok": True}


def check_no_other_invite(db, wid, username, accepting=None):
    # Both issuance and acceptance hold the workspace row lock. Legacy duplicates
    # must be resolved explicitly by an administrator before either can be used.
    pending = select(Invitation.id).where(
        Invitation.workspace_id == wid,
        Invitation.username == username,
        Invitation.status == "pending",
        Invitation.expires_at > now(),
    )
    if accepting:
        pending = pending.where(Invitation.id != accepting)
    require(
        not db.scalar(pending.limit(1)),
        "该账号已有其他有效邀请，请联系企业管理员先撤销多余邀请"
        if accepting
        else "已有有效邀请，请先撤销原邀请",
        409,
    )


@router.post("/invite")
def invite(body: Invite, request: Request, db: PortalDB):
    w, p = managed(db, request)
    require(db.get(Store, (w.id, body.store)), "门店不存在")
    require(not db.get(Membership, (body.username.lower(), w.id)), "该账号已加入企业", 409)
    check_no_other_invite(db, w.id, body.username.lower())
    return issue(db, p, body.username, w.name, w.id, body.store, body.role, body.admin)


@router.post("/accept")
def accept(body: Accept, request: Request, db: PortalDB):
    s, p = portal_auth(db, request)
    # Use the same lock order as administrator revocation, then recheck the token.
    target = db.scalar(
        select(Invitation.workspace_id).where(Invitation.id == body.token, Invitation.username == p.username)
    )
    if target:
        db.get(Workspace, target, with_for_update=True)
    i = db.get(Invitation, body.token, with_for_update=True)
    check_scope(i and i.username == p.username and i.status == "pending" and i.expires_at > now())
    if i.workspace_id:
        w = db.get(Workspace, i.workspace_id, with_for_update=True)
        issuer = db.get(Membership, (i.issued_by, i.workspace_id))
        check_scope(w and issuer and issuer.enabled and issuer.admin)
        require(not db.get(Membership, (p.username, w.id)), "已加入该企业", 409)
        check_no_other_invite(db, w.id, p.username, i.id)
        select_schema(db, w.id)
    else:
        w = provision(db, i.name)
    account_id = uid("U")
    db.add(Account(id=account_id, name=p.name, role=i.role, store=i.store))
    db.add(Membership(username=p.username, workspace_id=w.id, account_id=account_id, admin=i.admin))
    i.status = "accepted"
    if i.application_id:
        db.get(Application, i.application_id).status = "accepted"
    db.flush()
    activate(db, s, p, w.id, account_id)
    log(db, p, "接受邀请", i.name, w.id)
    return {"ok": True}


@router.post("/revoke")
def revoke(body: Target, request: Request, db: PortalDB):
    _s, p = portal_auth(db, request)
    wid = "" if p.platform else managed(db, request)[0].id
    i = db.get(Invitation, body.id, with_for_update=True)
    check_scope(i and i.status == "pending" and i.workspace_id == wid)
    i.status = "revoked"
    if i.application_id:
        db.get(Application, i.application_id).status = "revoked"
    log(db, p, "撤销邀请", i.username, i.workspace_id)
    return {"ok": True}


@router.post("/member")
def member(body: Edit, request: Request, db: PortalDB):
    from app.business import reassign_inactive

    w, p = managed(db, request)
    m = db.get(Membership, (body.username, w.id))
    check_scope(m)
    others = list(
        db.scalars(
            select(Membership).where(
                Membership.workspace_id == w.id,
                Membership.username != m.username,
                Membership.enabled,
                Membership.admin,
            )
        )
    )
    require((body.enabled and body.admin) or others, "至少保留一名已接受邀请的管理员", 409)
    if not body.enabled and m.enabled:
        if body.successor:
            target = db.scalar(
                select(Membership).where(
                    Membership.workspace_id == w.id,
                    Membership.account_id == body.successor,
                    Membership.enabled,
                )
            )
            require(target and target.username != m.username, "请选择有效的接管人")
        db.info.update(
            tenant=w.id,
            account_id=db.get(Membership, (p.username, w.id)).account_id,
            active_ids=set(
                db.scalars(
                    select(Membership.account_id).where(Membership.workspace_id == w.id, Membership.enabled)
                )
            ),
        )
        reassign_inactive(
            db, db.get(Account, m.account_id), db.get(Account, body.successor) if body.successor else None
        )
        db.execute(delete(Login).where(Login.user_id == m.account_id))
        db.execute(
            update(PortalSession)
            .where(PortalSession.username == m.username, PortalSession.workspace_id == w.id)
            .values(workspace_id="", account_id="", context=secrets.token_urlsafe(18))
        )
    if (not body.enabled or not body.admin) and m.admin:
        db.execute(
            update(Invitation)
            .where(
                Invitation.issued_by == m.username,
                Invitation.workspace_id == w.id,
                Invitation.status == "pending",
            )
            .values(status="revoked")
        )
    m.enabled = body.enabled
    m.admin = body.admin and body.enabled
    log(db, p, "停用成员" if not m.enabled else ("任命管理员" if m.admin else "更新成员"), m.username, w.id)
    return {"ok": True}


@router.post("/seed")
def load_listings(request: Request, db: PortalDB):
    w, p = managed(db, request)
    require(not db.scalar(select(func.count()).select_from(Listing)), "已加载房源", 409)
    db.execute(text("INSERT INTO listings SELECT * FROM public.listings"))
    log(db, p, "载入虚构房源", "300", w.id)
    return {"ok": True}


@router.get("")
def portal(request: Request):
    if request.app.state.config.env != "saas":
        return {"enabled": False}
    with Session(request.app.state.engine) as db:
        sid = token_hash(request.cookies.get(COOKIE, ""))
        s = db.get(PortalSession, sid)
        if not s or s.expires_at <= now():
            return {
                "enabled": True,
                "principal": None,
                "active": None,
                "platform": False,
                "trial_full": False,
                "spaces": [],
                "guest": False,
                "stores": [],
                "members": [],
                "logs": [],
                "applications": [],
                "issued": [],
                "invitations": [],
                "enterprises": [],
                "context": "",
            }
        p = db.get(Identity, s.username)
        rows = live_spaces(db, p.username)
        active = next((w for w, m in rows if w.id == s.workspace_id), None)
        admin = any(m.admin and w == active for w, m in rows)
        spaces = []
        for w, m in rows:
            if w == active and w.kind == "trial":
                store = "store01"
            else:
                store = db.scalar(
                    text(f'SELECT store FROM "{schema_name(w.id)}".accounts WHERE id=:id'),
                    {"id": m.account_id},
                )
            branch = db.get(Store, (w.id, store))
            spaces.append(
                {
                    "id": w.id,
                    "name": w.name,
                    "kind": w.kind,
                    "admin": m.admin,
                    "store": store,
                    "store_name": branch.name,
                    "account_id": s.account_id if active == w else m.account_id,
                    "expires_at": iso(w.expires_at),
                    "sample": w.kind == "trial",
                }
            )
        issued_scope = "" if p.platform else active.id if admin else "-"
        links = db.execute(
            select(Invitation, Store.name)
            .outerjoin(
                Store,
                (Store.workspace_id == Invitation.workspace_id) & (Store.id == Invitation.store),
            )
            .where(
                Invitation.status == "pending",
                Invitation.expires_at > now(),
                (Invitation.username == p.username) | (Invitation.workspace_id == issued_scope),
            )
        ).all()
        inbox, issued = [], []
        for i, store_name in links:
            details = {
                "name": i.name,
                "expires_at": iso(i.expires_at),
                "store": i.store,
                "store_name": (store_name or i.store) if i.workspace_id else "总店",
                "role": i.role,
                "admin": i.admin,
            }
            if i.username == p.username:
                inbox.append({"token": i.id, **details})
            if i.workspace_id == issued_scope:
                issued.append({"id": i.id, "username": i.username, **details})
        apps = db.scalars(
            select(Application)
            .where(True if p.platform else Application.username == p.username)
            .order_by(Application.created.desc())
            .limit(100)
        )
        applications = [
            {
                "id": a.id,
                "name": a.name,
                "username": a.username,
                "status": a.status,
                "token": next(
                    (i.id for i, _ in links if i.application_id == a.id and i.username == p.username), None
                ),
            }
            for a in apps
        ]
        enterprises = (
            [
                {"id": w.id, "name": w.name, "kind": w.kind, "expires_at": iso(w.expires_at)}
                for w in db.scalars(select(Workspace).where(Workspace.kind == "enterprise"))
            ]
            if p.platform
            else []
        )
        stores, members, logs = [], [], []
        if active:
            stores = [
                {"id": t.id, "name": t.name, "region": t.region}
                for t in db.scalars(select(Store).where(Store.workspace_id == active.id))
            ]
        if admin:
            select_schema(db, active.id)
            members = [
                {
                    "username": m.username,
                    "name": a.name,
                    "store": a.store,
                    "role": a.role,
                    "account_id": a.id,
                    "admin": m.admin,
                    "enabled": m.enabled,
                }
                for m, a in db.execute(
                    select(Membership, Account)
                    .join(Account, Account.id == Membership.account_id)
                    .where(Membership.workspace_id == active.id)
                )
            ]
        if p.platform or admin:
            logs = [
                {"at": iso(a.at), "actor": a.actor, "action": a.action, "subject": a.subject}
                for a in db.scalars(
                    select(Audit)
                    .where(Audit.workspace_id == ("" if p.platform else active.id))
                    .order_by(Audit.at.desc())
                    .limit(80)
                )
            ]
        return {
            "enabled": True,
            "principal": p.username,
            "platform": p.platform,
            "guest": p.guest,
            "trial_full": not p.platform
            and not p.guest
            and not any(w.kind == "trial" for w, _ in rows)
            and trials_full(db),
            "spaces": spaces,
            "active": active.id if active else None,
            "context": s.context,
            "applications": applications,
            "invitations": inbox,
            "issued": issued,
            "enterprises": enterprises,
            "stores": stores,
            "members": members,
            "logs": logs,
        }
