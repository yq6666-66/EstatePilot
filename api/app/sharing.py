"""Tenant-local sharing rules, scoped grants and audited support tickets.

No grant broadens the ordinary ownership endpoints. Field-filtered shared records
are a separate projection. A delegated write uses the same preview and confirm
flow as an owner but is pinned to a specific, still-effective grant.
"""

from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ForeignKey, String, or_, select
from sqlalchemy.orm import Mapped, mapped_column

from app.ai import guard_text
from app.common import DB, Agent, User, as_customer, check_scope, iso, now, require, uid, utc
from app.models import Account, Base, Customer, Handoff, Keyed, Operation
from app.saas import Identity, SupportDB

router = APIRouter(prefix="/sharing", tags=["企业共享"])
Scope = Literal["isolated", "direct", "region", "company"]
ShareField = Literal["name", "profile", "budget", "rooms", "commute", "history", "stage"]
Permission = Literal["profile.save", "appointment.create", "message.send"]
Ident = Annotated[str, Field(min_length=1, max_length=96)]
Minutes = Annotated[int, Field(ge=1, le=10080, strict=True)]


class Rules(Base):
    __tablename__ = "sharing_policy"
    id: Mapped[int] = mapped_column(primary_key=True)
    mode: Mapped[str] = mapped_column(String(24))
    support_enabled: Mapped[bool]


class Grant(Keyed, Base):
    __tablename__ = "sharing_grants"
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), index=True)
    member_id: Mapped[str | None] = mapped_column(ForeignKey("accounts.id"))
    role: Mapped[str | None]
    store: Mapped[str | None]
    fields: Mapped[list]
    actions: Mapped[list]
    expires_at: Mapped[datetime]
    revoked: Mapped[bool] = mapped_column(default=False)


class Delegation(Base):
    __tablename__ = "sharing_delegations"
    action_id: Mapped[str] = mapped_column(ForeignKey("operations.id"), primary_key=True)
    grant_id: Mapped[str] = mapped_column(ForeignKey("sharing_grants.id"), index=True)


class SupportTicket(Keyed, Base):
    __tablename__ = "sharing_tickets"
    ticket: Mapped[str] = mapped_column(String(96), unique=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"))
    staff: Mapped[str]
    fields: Mapped[list]
    expires_at: Mapped[datetime]
    revoked: Mapped[bool] = mapped_column(default=False)


class Takeover(Keyed, Base):
    __tablename__ = "sharing_requests"
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), index=True)
    requester_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    created_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(default="pending")


class SharingLog(Keyed, Base):
    __tablename__ = "sharing_log"
    actor: Mapped[str]
    event: Mapped[str]
    subject: Mapped[str]
    at: Mapped[datetime] = mapped_column(index=True)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SettingsBody(Input):
    mode: Scope
    support_enabled: bool


class RequestBody(Input):
    customer_id: Ident


class GrantBody(RequestBody):
    member_id: Ident | None = None
    store: Ident | None = None
    role: Literal["agent", "manager"] | None = None
    fields: list[ShareField] = Field(default_factory=list, max_length=7)
    actions: list[Permission] = Field(default_factory=list, max_length=3)
    minutes: Minutes


class TicketBody(RequestBody):
    ticket: Ident
    staff: Ident
    fields: list[ShareField] = Field(min_length=1, max_length=7)
    minutes: Minutes


class ReadTicket(Input):
    ticket: Ident


def log(db, event, subject):
    db.add(SharingLog(id=uid("AUD"), actor=db.info["principal"], event=event, subject=subject, at=now()))


def status(row):
    if row.revoked:
        return "revoked"
    return "active" if utc(row.expires_at) > now() else "expired"


def config(db):
    return db.get(Rules, 1) or Rules(id=1, mode="direct", support_enabled=False)


def enterprise(db, admin=False):
    check_scope(db.info.get("tenant") and not db.info.get("platform"))
    if admin:
        check_scope(db.info.get("admin"))


def within(db, source, target, mode):
    if source == target:
        return True
    if mode == "isolated":
        return False
    if mode == "region":
        regions = {s["id"]: s["region"] for s in db.info["stores"]}
        return bool(regions.get(source) and regions.get(source) == regions.get(target))
    return mode in {"company", "direct"}


def eligible_agent(db, source, other):
    if not other or other.role != "agent":
        return False
    if not db.info.get("tenant"):
        return source == other.store
    return other.id in db.info["active_ids"] and within(db, source, other.store, config(db).mode)


def available_members(db, user):
    mode = config(db).mode
    names = {s["id"]: s["name"] for s in db.info["stores"]}
    rows = db.scalars(select(Account).where(Account.id.in_(db.info["active_ids"])).order_by(Account.name))
    return [
        {
            "id": a.id,
            "name": a.name,
            "role": a.role,
            "store": a.store,
            "store_name": names.get(a.store, a.store),
        }
        for a in rows
        if db.info.get("admin")
        or user.store == a.store
        or (user.role == "agent" and a.role == "agent" and within(db, user.store, a.store, mode))
    ]


def matches(db, grant, c, user, mode):
    return (
        grant.customer_id == c.id
        and status(grant) == "active"
        and (not grant.member_id or grant.member_id == user.id)
        and (not grant.role or grant.role == user.role)
        and (not grant.store or grant.store == user.store)
        and within(db, c.store, user.store, mode)
    )


def delegated(db, c, user, action, op=None):
    check_scope(c and db.info.get("tenant") and not db.info.get("platform") and user.role == "agent")
    mode = config(db).mode
    if op is not None:
        binding = db.get(Delegation, op.id)
        check_scope(binding)
        rows = [db.get(Grant, binding.grant_id)]
    else:
        rows = db.scalars(select(Grant).where(Grant.customer_id == c.id).order_by(Grant.expires_at.desc()))
    for grant in rows:
        if grant and matches(db, grant, c, user, mode) and action in grant.actions:
            return grant
    check_scope(False)


def bind(db, c, user, op):
    if not c or c.owner_id == user.id or op.action.startswith("handoff."):
        return
    grant = delegated(db, c, user, op.action)
    db.flush()
    db.add(Delegation(action_id=op.id, grant_id=grant.id))
    log(db, "代办预览", f"{grant.id} / {op.id} / {op.action}")


def close_requests(db, cid, status="offered"):
    if not db.info.get("tenant"):
        return
    for r in db.scalars(select(Takeover).where(Takeover.customer_id == cid, Takeover.status == "pending")):
        r.status = status


def retire_access(db, cid):
    if not db.info.get("tenant"):
        return
    close_requests(db, cid, "closed")
    for model in (Grant, SupportTicket):
        for row in db.scalars(select(model).where(model.customer_id == cid, model.revoked.is_(False))):
            row.revoked = True
            log(db, "客户转交后停止授权", row.id)


def disable_access(db, member_id):
    for row in db.scalars(select(Grant).where(Grant.member_id == member_id, Grant.revoked.is_(False))):
        row.revoked = True
        log(db, "成员停用后停止授权", row.id)
    for item in db.scalars(
        select(Takeover).where(Takeover.requester_id == member_id, Takeover.status == "pending")
    ):
        item.status = "closed"


def project(db, c, fields):
    result = {"id": c.id}
    if "name" in fields:
        result["name"] = c.name
    if "stage" in fields:
        result["stage"] = c.stage
    if "history" in fields:
        # Scope a shared transcript to its content. Receipt identifiers belong
        # to the original actor and must not appear on the support desk.
        result["history"] = [
            {"at": item["at"], "text": item["text"]} for item in as_customer(db, c)["history"]
        ]
    if "profile" in fields:
        result["profile"] = c.profile
    else:
        keys = {"budget": ["target", "max_rent"], "rooms": ["rooms"], "commute": ["commute"]}
        values = {k: c.profile.get(k) for field, group in keys.items() if field in fields for k in group}
        if values:
            result["profile"] = values
    return result


def shareable(db, c, user, mode):
    return (
        mode in {"region", "company"}
        and user.role == "agent"
        and c.owner_id != user.id
        and within(db, c.store, user.store, mode)
    )


def shared_rows(db, user, mode, grants, pending):
    rows = []
    requested = {r.customer_id for r in pending if r.requester_id == user.id}
    by_customer = {}
    for grant in grants:
        by_customer.setdefault(grant.customer_id, []).append(grant)
    stmt = select(Customer, Account.name).join(Account, Customer.owner_id == Account.id)
    if not db.info["admin"]:
        stores = [
            s["id"]
            for s in db.info["stores"]
            if mode in {"region", "company"}
            and user.role == "agent"
            and within(db, s["id"], user.store, mode)
        ]
        stmt = stmt.where(
            Customer.owner_id != user.id,
            or_(Customer.store.in_(stores), Customer.id.in_(by_customer.keys())),
        )
    offered = set(db.scalars(select(Handoff.customer_id).where(Handoff.status == "pending")))
    for c, owner_name in db.execute(stmt.order_by(Customer.created_at.desc(), Customer.id)):
        open_scope = shareable(db, c, user, mode)
        visible = [g for g in by_customer.get(c.id, []) if matches(db, g, c, user, mode)]
        if not (db.info["admin"] or open_scope or (visible and c.owner_id != user.id)):
            continue
        fields = {f for g in visible for f in g.fields}
        actions = (
            {a for g in visible for a in g.actions}
            if user.role == "agent" and c.owner_id != user.id
            else set()
        )
        summary = {"budget", "rooms", "stage"} if open_scope or c.owner_id == user.id else set()
        filtered = project(db, c, fields | summary)
        rows.append(
            {
                "name": f"客户 · {c.id[-4:]}",
                "profile": {},
                "stage": "",
                **filtered,
                "version": c.version,
                "owner_id": c.owner_id,
                "owner_name": owner_name,
                "store": c.store,
                "fields": sorted(fields),
                "actions": sorted(actions),
                "can_request": open_scope and c.id not in offered,
                "requested": c.id in requested,
            }
        )
    return rows


def expose(row):
    data = {
        "id": row.id,
        "customer_id": row.customer_id,
        "fields": row.fields,
        "expires_at": iso(row.expires_at),
        "status": status(row),
    }
    if isinstance(row, Grant):
        return {
            **data,
            "member_id": row.member_id,
            "role": row.role,
            "store": row.store,
            "actions": row.actions,
        }
    return {**data, "ticket": row.ticket, "staff": row.staff}


@router.get("")
def overview(db: DB, user: User):
    enterprise(db)
    rule = config(db)
    admin = db.info["admin"]
    grants_query = select(Grant).order_by(Grant.expires_at.desc())
    if not admin:
        grants_query = grants_query.where(
            Grant.revoked.is_(False),
            Grant.expires_at > now(),
            or_(Grant.member_id.is_(None), Grant.member_id == user.id),
            or_(Grant.role.is_(None), Grant.role == user.role),
            or_(Grant.store.is_(None), Grant.store == user.store),
        )
    grants = list(db.scalars(grants_query))
    pending = list(
        db.scalars(
            select(Takeover)
            .join(Customer)
            .where(
                Takeover.status == "pending",
                or_(Customer.owner_id == user.id, Takeover.requester_id == user.id),
            )
        )
    )
    requests = []
    for item in pending:
        c = db.get(Customer, item.customer_id)
        if c.owner_id == user.id and item.requester_id in db.info["active_ids"]:
            requester = db.get(Account, item.requester_id)
            if shareable(db, c, requester, rule.mode):
                requests.append(
                    {
                        "id": item.id,
                        "customer_id": c.id,
                        "requester_id": item.requester_id,
                        "requester_name": requester.name,
                        "created_at": iso(item.created_at),
                    }
                )
    result = {
        "mode": rule.mode,
        "admin": admin,
        "support_enabled": rule.support_enabled,
        "support_available": not db.info.get("trial"),
        "members": available_members(db, user),
        "stores": db.info["stores"],
        "customers": shared_rows(db, user, rule.mode, grants, pending),
        "requests": requests,
    }
    if admin:
        result["grants"] = [expose(g) for g in grants]
        result["tickets"] = [
            expose(t) for t in db.scalars(select(SupportTicket).order_by(SupportTicket.expires_at.desc()))
        ]
        result["audit"] = [
            {"id": r.id, "actor": r.actor, "event": r.event, "subject": r.subject, "at": iso(r.at)}
            for r in db.scalars(select(SharingLog).order_by(SharingLog.at.desc()).limit(100))
        ]
    return result


@router.patch("")
def change_policy(body: SettingsBody, db: DB, user: User):
    enterprise(db, True)
    check_scope(not body.support_enabled or not db.info.get("trial"))
    rule = config(db)
    if rule.mode != body.mode:
        for h in db.scalars(select(Handoff).where(Handoff.status == "pending")):
            if not within(
                db, db.get(Customer, h.customer_id).store, db.get(Account, h.to_id).store, body.mode
            ):
                h.status = "expired"
        for item in db.scalars(select(Takeover).where(Takeover.status == "pending")):
            if not shareable(
                db, db.get(Customer, item.customer_id), db.get(Account, item.requester_id), body.mode
            ):
                item.status = "closed"
        # Removing a store from scope must not leave a dormant grant that can
        # become active again after a subsequent policy change.
        for grant in db.scalars(select(Grant).where(Grant.revoked.is_(False), Grant.expires_at > now())):
            target = db.get(Account, grant.member_id).store if grant.member_id else grant.store
            source = db.get(Customer, grant.customer_id).store
            if target and not within(db, source, target, body.mode):
                grant.revoked = True
                log(db, "缩小共享范围后撤销权限", grant.id)
        for op in db.scalars(
            select(Operation).where(
                Operation.state == "prepared",
                or_(Operation.action.like("handoff.%"), Operation.id.in_(select(Delegation.action_id))),
            )
        ):
            op.state = "not_applied"
    rule.mode = body.mode
    if not body.support_enabled:
        for item in db.scalars(select(SupportTicket).where(SupportTicket.revoked.is_(False))):
            item.revoked = True
            log(db, "关闭支持授权", item.id)
    rule.support_enabled = body.support_enabled
    db.add(rule)
    log(db, "设置共享规则", f"{rule.mode} / 支持{'开启' if rule.support_enabled else '关闭'}")
    return body.model_dump()


@router.post("/requests")
def request_access(body: RequestBody, db: DB, user: Agent):
    enterprise(db)
    c = db.get(Customer, body.customer_id)
    check_scope(c and shareable(db, c, user, config(db).mode))
    require(
        not db.scalar(select(Handoff.id).where(Handoff.customer_id == c.id, Handoff.status == "pending")),
        "交接已发起",
        409,
    )
    found = db.scalar(
        select(Takeover).where(
            Takeover.customer_id == c.id, Takeover.requester_id == user.id, Takeover.status == "pending"
        )
    )
    if not found:
        found = Takeover(
            id=uid("REQ"), customer_id=c.id, requester_id=user.id, status="pending", created_at=now()
        )
        db.add(found)
        log(db, "申请接手", f"{found.id} / {c.id}")
    return {"id": found.id, "status": found.status}


@router.post("/requests/{rid}/decline")
def decline(rid: str, db: DB, user: Agent):
    enterprise(db)
    item = db.get(Takeover, rid)
    check_scope(item and db.get(Customer, item.customer_id).owner_id == user.id)
    require(item.status == "pending", "申请已处理", 409)
    item.status = "declined"
    log(db, "拒绝接手申请", item.id)
    return {"status": item.status}


@router.post("/grants")
def permit(body: GrantBody, db: DB, user: User):
    enterprise(db, True)
    c = db.get(Customer, body.customer_id)
    check_scope(c)
    require(body.fields or body.actions, "请指定字段或操作")
    require(body.member_id or body.store, "请选择成员或指定门店")
    if body.member_id:
        a = db.get(Account, body.member_id)
        check_scope(
            a and a.id in db.info["active_ids"] and a.id != c.owner_id and a.role in {"agent", "manager"}
        )
        require(
            (not body.role or a.role == body.role) and (not body.store or body.store == a.store),
            "成员与角色或门店不符",
        )
        check_scope(within(db, c.store, a.store, config(db).mode))
        role = a.role
    else:
        role = body.role
    if body.store:
        check_scope(
            body.store in {s["id"] for s in db.info["stores"]}
            and within(db, c.store, body.store, config(db).mode)
        )
    if body.actions:
        require(role == "agent", "仅经纪人可代办")
    if "profile.save" in body.actions:
        require({"name", "profile"} <= set(body.fields), "代改档案前须授权客户称呼和完整需求")
    row = Grant(
        id=uid("G"),
        customer_id=c.id,
        member_id=body.member_id,
        role=role,
        store=body.store,
        fields=sorted(set(body.fields)),
        actions=sorted(set(body.actions)),
        expires_at=now() + timedelta(minutes=body.minutes),
    )
    db.add(row)
    db.flush()
    log(db, "授予临时权限", f"{row.id} / {c.id}")
    return expose(row)


@router.post("/tickets")
def permit_support(body: TicketBody, db: DB, user: User):
    enterprise(db, True)
    check_scope(not db.info.get("trial") and config(db).support_enabled)
    guard_text(body.ticket)
    staff = db.get(Identity, body.staff)
    check_scope(staff and staff.platform and db.get(Customer, body.customer_id))
    require(
        not db.scalar(select(SupportTicket.id).where(SupportTicket.ticket == body.ticket)),
        "请使用新的工单编号",
        409,
    )
    row = SupportTicket(
        id=uid("SUP"),
        customer_id=body.customer_id,
        staff=body.staff,
        ticket=body.ticket,
        fields=sorted(set(body.fields)),
        expires_at=now() + timedelta(minutes=body.minutes),
    )
    db.add(row)
    db.flush()
    log(db, "授予支持只读权限", f"{row.id} / {body.ticket}")
    return expose(row)


def revoke(db, row):
    enterprise(db, True)
    check_scope(row)
    if not row.revoked:
        row.revoked = True
        log(db, "撤销临时权限", row.id)
    return expose(row)


@router.post("/tickets/{rid}/revoke")
def revoke_support(rid: str, db: DB, user: User):
    enterprise(db, True)
    return revoke(db, db.get(SupportTicket, rid))


@router.post("/grants/{rid}/revoke")
def revoke_member(rid: str, db: DB, user: User):
    enterprise(db, True)
    return revoke(db, db.get(Grant, rid))


@router.post("/support/read")
def support_read(body: ReadTicket, db: SupportDB):
    check_scope(db.info.get("platform") and not db.info.get("trial") and config(db).support_enabled)
    row = db.scalar(
        select(SupportTicket).where(
            SupportTicket.ticket == body.ticket, SupportTicket.staff == db.info["principal"]
        )
    )
    check_scope(row and status(row) == "active")
    c = db.get(Customer, row.customer_id)
    check_scope(c)
    data = project(db, c, row.fields)
    log(db, "支持只读访问", f"{row.id} / {row.ticket} / {','.join(row.fields)}")
    return {"ticket": row.ticket, "customer": data, "expires_at": iso(row.expires_at)}
