"""SaaS registry and transaction boundaries. Only the server selects a PostgreSQL schema."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, ClassVar

from fastapi import Depends, Request
from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, inspect, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from app.common import COOKIE, now, require, token_hash, uid
from app.models import Account, Base, Environment, Listing, Login


class RegistryBase(DeclarativeBase):
    type_annotation_map: ClassVar = {datetime: DateTime(timezone=True)}


class Public:
    __table_args__: ClassVar = {"schema": "public"}


class Identity(Public, RegistryBase):
    __tablename__ = "ep_identities"
    username: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str]
    password: Mapped[str]
    platform: Mapped[bool] = mapped_column(default=False)
    guest: Mapped[bool] = mapped_column(default=False)


class Workspace(Public, RegistryBase):
    __tablename__ = "ep_workspaces"
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    kind: Mapped[str]
    expires_at: Mapped[datetime | None]
    created: Mapped[datetime] = mapped_column(default=now)
    version: Mapped[int] = mapped_column(default=1)


class Membership(Public, RegistryBase):
    __tablename__ = "ep_memberships"
    username: Mapped[str] = mapped_column(ForeignKey("public.ep_identities.username"), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("public.ep_workspaces.id"), primary_key=True)
    account_id: Mapped[str]
    admin: Mapped[bool] = mapped_column(default=False)
    enabled: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (UniqueConstraint("workspace_id", "account_id"), {"schema": "public"})


class Store(Public, RegistryBase):
    __tablename__ = "ep_stores"
    workspace_id: Mapped[str] = mapped_column(ForeignKey("public.ep_workspaces.id"), primary_key=True)
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    region: Mapped[str]
    __table_args__ = (UniqueConstraint("workspace_id", "name"), {"schema": "public"})


class PortalSession(Public, RegistryBase):
    __tablename__ = "ep_sessions"
    id: Mapped[str] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(ForeignKey("public.ep_identities.username"), index=True)
    expires_at: Mapped[datetime]
    workspace_id: Mapped[str] = mapped_column(default="")
    account_id: Mapped[str] = mapped_column(default="")
    context: Mapped[str] = mapped_column(default=lambda: secrets.token_urlsafe(18))


class Application(Public, RegistryBase):
    __tablename__ = "ep_applications"
    id: Mapped[str] = mapped_column(primary_key=True)
    username: Mapped[str]
    name: Mapped[str]
    status: Mapped[str] = mapped_column(default="pending")
    created: Mapped[datetime] = mapped_column(default=now)


class Invitation(Public, RegistryBase):
    __tablename__ = "ep_invitations"
    id: Mapped[str] = mapped_column(primary_key=True)
    username: Mapped[str]
    issued_by: Mapped[str]
    workspace_id: Mapped[str]
    name: Mapped[str]
    role: Mapped[str]
    store: Mapped[str]
    admin: Mapped[bool]
    application_id: Mapped[str | None]
    expires_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(default="pending")


class Audit(Public, RegistryBase):
    __tablename__ = "ep_audit"
    id: Mapped[str] = mapped_column(primary_key=True, default=lambda: uid("LOG"))
    at: Mapped[datetime] = mapped_column(default=now)
    actor: Mapped[str]
    workspace_id: Mapped[str] = mapped_column(index=True)
    action: Mapped[str]
    subject: Mapped[str]


class Attempt(Public, RegistryBase):
    __tablename__ = "ep_attempts"
    key: Mapped[str] = mapped_column(primary_key=True)
    until: Mapped[datetime]
    calls: Mapped[int]


def password_digest(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=3, maxmem=64 * 1024**2
    )
    return salt + "." + digest.hex()


def matches_password(password, encoded):
    value = password_digest(password, encoded.partition(".")[0] if encoded else "00" * 16)
    return hmac.compare_digest(value, encoded)


def schema_name(wid):
    if not re.fullmatch(r"ep_[0-9a-f]{24}", wid):
        raise RuntimeError("空间标识无效")
    return wid


def select_schema(db, wid):
    # SET LOCAL is discarded on commit/rollback, including pooled connections.
    db.execute(text(f'SET LOCAL search_path TO "{schema_name(wid)}", public'))
    require(db.scalar(text("SELECT current_schema()")) == wid, "空间数据暂不可用", 503)


def registry_init(engine):
    from app.domain import listings

    with engine.begin() as conn:
        if os.getenv("EP_PUBLIC") == "1" or os.getenv("EP_INSTANCE") == "public":
            # Check the database selected by PostgreSQL before any schema or account changes.
            database = conn.scalar(text("SELECT current_database()")).lower()
            if database == "test" or database.endswith("_test"):
                raise RuntimeError("公开体验站禁止连接测试数据库，请配置独立的 DATABASE_URL")
        conn.execute(text("SELECT pg_advisory_xact_lock(8077351)"))
        current = set(inspect(conn).get_table_names(schema="public"))
        if current and ("ep_workspaces" not in current or "environment" in current):
            raise RuntimeError("企业版必须使用独立空库或已标记的企业库，拒绝使用其他环境")
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public"))
        RegistryBase.metadata.create_all(conn)
        if "ai_fiction" in current:
            conn.execute(
                text(
                    "ALTER TABLE public.ai_fiction ADD COLUMN IF NOT EXISTS task VARCHAR NOT NULL DEFAULT 'requirements'"
                )
            )
        # Shared synthetic, read-only catalogue. Enterprise workspaces shadow it with a private table.
        if "listings" not in current:
            Listing.__table__.create(conn)
            conn.execute(
                Listing.__table__.insert(),
                [{"id": h["id"], "store": "store01", "data": h} for h in listings()],
            )
        with Session(conn) as db:
            password = os.getenv("EP_PLATFORM_PASSWORD", "")
            name = os.getenv("EP_PLATFORM_USERNAME", "operator").lower()
            if password and not db.get(Identity, name):
                if len(password) < 14 or not re.fullmatch(r"[a-z0-9_]{3,32}", name):
                    raise RuntimeError("平台初始账号格式有误或口令过短")
                db.add(
                    Identity(
                        username=name, name="平台运营", password=password_digest(password), platform=True
                    )
                )
            elif password and not db.get(Identity, name).platform:
                raise RuntimeError("平台账号名冲突")
            if not password and not db.scalar(select(Identity).where(Identity.platform)):
                raise RuntimeError("首次启动需要配置 EP_PLATFORM_PASSWORD")
            db.commit()


def provision(db, name, trial=False, guest=False):
    from app.seed import seed

    wid = "ep_" + secrets.token_hex(12)
    w = Workspace(
        id=wid,
        name=name,
        kind="trial" if trial else "enterprise",
        expires_at=now() + timedelta(hours=2 if guest else 168) if trial else None,
    )
    db.add(w)
    db.flush()
    db.add(Store(workspace_id=wid, id="store01", name="松石路店" if trial else "总店", region="总部"))
    db.execute(text(f'CREATE SCHEMA "{schema_name(wid)}"'))
    select_schema(db, wid)
    tables = [t for t in Base.metadata.sorted_tables if not trial or t.name != "listings"]
    Base.metadata.create_all(db.connection(), tables=tables, checkfirst=False)
    for resource in ("owner_id", "customer_id", "listing_id"):
        db.execute(
            text(f"""ALTER TABLE appointments ADD CONSTRAINT no_overlapping_{resource}
               EXCLUDE USING gist ({resource} WITH =, tstzrange(start_at,end_at,'[)') WITH &&)
               WHERE (status='scheduled')""")
        )
    db.add(Environment(id=1, name="saas", clock=datetime(2026, 12, 25, 1, 20, tzinfo=UTC)))
    db.flush()
    if trial:
        seed(db)
    return w


def portal_auth(db, request, *, check_context=True):
    sid = token_hash(request.cookies.get(COOKIE, ""))
    query = select(PortalSession).where(PortalSession.id == sid, PortalSession.expires_at > now())
    session = db.scalar(query)
    require(session, "会话已失效，请重新登录", 401)
    person = db.get(Identity, session.username)
    require(person, "账号不可用", 401)
    if check_context:
        require(
            request.headers.get("X-EP-Context") == session.context, "当前窗口身份已切换，请刷新后继续", 409
        )
    db.info.update(
        principal=person.username,
        platform=person.platform,
        session_id=sid,
        account_id=session.account_id,
        tenant=session.workspace_id,
        admin=False,
        trial=False,
    )
    return session, person


def prepare(db, request, *, support=False, center=False):
    session, person = portal_auth(db, request)
    if support:
        require(person.platform, "无权访问支持入口", 403)
        wid = request.headers.get("X-Support-Tenant", "")
    elif person.platform and center:
        return
    else:
        require(not person.platform, "平台账号不能办理业务", 403)
        wid = session.workspace_id
    write = request.method not in ("GET", "HEAD", "OPTIONS")
    query = select(Workspace).where(Workspace.id == wid)
    if write and not center:
        query = query.with_for_update()
    w = db.scalar(query)
    require(w and (not w.expires_at or w.expires_at > now()), "空间已到期，请重新进入", 403)
    db.info.update(tenant=w.id, trial=w.kind == "trial")
    if support:
        require(w.kind == "enterprise", "试用空间不开放支持", 403)
    else:
        member = db.get(Membership, (person.username, wid))
        require(member and member.enabled, "成员已停用", 403)
        require(
            (w.kind == "trial" and session.account_id in {"zhou", "xu", "manager"})
            or session.account_id == member.account_id,
            "账号不匹配",
            403,
        )
        db.info["admin"] = member.admin
        if center:
            return
        if w.kind == "trial" and write and not person.guest and request.url.path != "/api/v1/demo/clock":
            w.expires_at = now() + timedelta(days=7)
    select_schema(db, wid)
    # If a tab switched while waiting on a lock, never reuse its old login.
    require(
        db.scalar(select(PortalSession.context).where(PortalSession.id == session.id)) == session.context,
        "当前窗口身份已切换，请刷新后继续",
        409,
    )
    db.info["stores"] = [
        {"id": s.id, "name": s.name, "region": s.region}
        for s in db.scalars(select(Store).where(Store.workspace_id == wid))
    ]
    db.info["active_ids"] = (
        set(
            db.scalars(
                select(Membership.account_id).where(Membership.workspace_id == wid, Membership.enabled)
            )
        )
        if w.kind == "enterprise"
        else {"zhou", "xu", "manager"}
    )
    require(db.get(Environment, 1).name == "saas", "数据库标记无效", 503)
    if not support:
        login = db.get(Login, session.id)
        require(login and login.user_id == session.account_id, "身份不一致，请重新进入", 401)
        require(db.get(Account, session.account_id), "成员不可用", 403)


def connection(request, area):
    require(request.app.state.config.env == "saas", "当前环境未开启企业服务", 404)
    with Session(request.app.state.engine, expire_on_commit=False) as db:
        db.info.update(cfg=request.app.state.config, trace_id=request.state.trace_id)
        if area != "portal":
            prepare(db, request, support=area == "support", center=area == "center")
        yield db
        db.commit()


def _center(request: Request):
    yield from connection(request, "center")


def _support(request: Request):
    yield from connection(request, "support")


def _portal(request: Request):
    yield from connection(request, "portal")


SupportDB = Annotated[Session, Depends(_support, scope="function")]
CenterDB = Annotated[Session, Depends(_center, scope="function")]
PortalDB = Annotated[Session, Depends(_portal, scope="function")]
