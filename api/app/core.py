"""Session, customer review, matching and explicit recommendation lists."""

from datetime import timedelta
from secrets import token_urlsafe
from time import perf_counter
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select

from app.ai import analyze, examples, guard_text
from app.common import (
    COOKIE,
    DB,
    INSTANCE,
    Agent,
    Auth,
    RetryKey,
    User,
    as_customer,
    check_scope,
    clock,
    customer,
    iso,
    listing,
    now,
    parse,
    repeat,
    require,
    token_hash,
    uid,
)
from app.domain import COMMUTE_VERSION, INVENTORY_VERSION, RULE_VERSION, Profile, match, validate_profile
from app.models import (
    Account,
    Customer,
    Draft,
    Environment,
    Listing,
    Login,
    MatchResult,
    Operation,
    PreviousDraft,
    Recommendation,
    Source,
    VisitDraft,
)

router = APIRouter()


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SignIn(Input):
    user_id: str


class Mode(Input):
    mode: Literal["replay", "manual"]


class Clock(Input):
    now: str


class DraftBody(Mode):
    text: str = Field(max_length=5000)
    customer_id: str | None = None


class TransferRequest(Input):
    attempt_id: str = Field(min_length=1, max_length=96)
    customer_id: str | None = Field(default=None, min_length=1, max_length=96)


class DraftPatch(Input):
    revision: int
    profile: Profile
    name: str | None = Field(default=None, max_length=40)
    selected: list[str] | None = Field(default=None, max_length=32)


class Compare(Input):
    customer_id: str
    version: int
    profile: Profile | None = None


class Selection(Input):
    listing_ids: list[str] = Field(max_length=300)


class Recommend(Selection):
    match_id: str
    version: int | None = None


def protect(value):
    if isinstance(value, str):
        guard_text(value)
    elif isinstance(value, dict):
        for v in value.values():
            protect(v)
    elif isinstance(value, list):
        for v in value:
            protect(v)


def as_user(user):
    return {"id": user.id, "name": user.name, "role": user.role}


def session_view(db, user, login):
    return {
        "user": as_user(user),
        "mode": login.mode,
        "env": db.info["cfg"].env,
        "now": iso(clock(db)),
        "instance": INSTANCE,
    }


@router.get("/health")
def health(db: DB):
    return {
        "status": "ok",
        "instance": INSTANCE,
        "env": db.info["cfg"].env,
        "database": db.get_bind().dialect.name,
        "listings": db.scalar(select(func.count(Listing.id))),
    }


@router.get("/accounts")
def accounts(db: DB):
    if db.info["cfg"].env == "saas":
        from app.sharing import available_members

        user = db.get(Account, db.info["account_id"])
        check_scope(user and user.id in db.info["active_ids"])
        return available_members(db, user)
    order = {"zhou": 0, "xu": 1, "manager": 2, "evaluator": 3}
    users = db.scalars(select(Account).where(Account.store == "store01", Account.id.in_(order.keys())))
    return sorted([as_user(user) for user in users], key=lambda row: order[row["id"]])


@router.post("/sessions")
def signin(body: SignIn, response: Response, request: Request, db: DB):
    check_scope(db.info["cfg"].env != "saas")
    user = db.get(Account, body.user_id)
    check_scope(user and user.store == "store01" and user.id in {"zhou", "xu", "manager", "evaluator"})
    old = token_hash(request.cookies.get(COOKIE, ""))
    db.execute(delete(Login).where((Login.id == old) | (Login.expires_at <= now())))
    secret = token_urlsafe(32)
    login = Login(
        id=token_hash(secret), user_id=user.id, expires_at=now() + timedelta(hours=8), mode="replay"
    )
    db.add(login)
    response.set_cookie(
        COOKIE,
        secret,
        max_age=28800,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        path="/api/v1",
    )
    return session_view(db, user, login)


@router.get("/session")
def session(db: DB, user: User, login: Auth):
    return session_view(db, user, login)


@router.patch("/session/mode")
def set_mode(body: Mode, db: DB, user: User, login: Auth):
    login.mode = body.mode
    return session_view(db, user, login)


@router.delete("/session", status_code=204)
def signout(response: Response, request: Request, db: DB):
    key = token_hash(request.cookies.get(COOKIE, ""))
    db.execute(delete(Login).where(Login.id == key))
    response.delete_cookie(COOKIE, path="/api/v1")


@router.post("/demo/clock")
def advance(body: Clock, db: DB, user: User, login: Auth):
    check_scope(
        (db.info["cfg"].env in {"demo", "test"} or db.info.get("trial")) and user.role in {"agent", "manager"}
    )
    target = parse(body.now)
    require(clock(db) <= target, "演示时间不能倒退。请选择当前时间之后的时刻。")
    db.get(Environment, 1).clock = target
    return session_view(db, user, login)


@router.get("/customers")
def customers(db: DB, user: Agent):
    records = db.scalars(
        select(Customer)
        .where(Customer.owner_id == user.id, Customer.store == user.store)
        .order_by(Customer.created_at.desc(), Customer.id)
    )
    return [as_customer(db, c) for c in records]


@router.get("/customers/{cid}")
def detail(cid: str, db: DB, user: Agent):
    return as_customer(db, customer(db, user, cid))


@router.get("/customers/{cid}/history")
def history(cid: str, db: DB, user: Agent):
    return detail(cid, db, user)["history"]


@router.get("/customers/{cid}/sources")
def sources(cid: str, db: DB, user: Agent):
    customer(db, user, cid)
    return [
        {"id": s.id, "text": s.text, "pending": s.pending, "occurred_at": iso(s.occurred_at)}
        for s in db.scalars(
            select(Source).where(Source.customer_id == cid).order_by(Source.occurred_at.desc())
        )
    ]


@router.get("/examples")
def samples(user: Agent):
    return examples()


def draft_for(db, user, did):
    d = db.get(Draft, did)
    check_scope(d and d.user_id == user.id)
    if d.customer_id:
        customer(db, user, d.customer_id)
    return d


def as_draft(d):
    return {
        **d.current,
        "id": d.id,
        "mode": d.mode,
        "customer_id": d.customer_id,
        "text": d.source,
        "version": d.version,
        "status": d.status,
        "revision": d.revision,
        "created_at": iso(d.created_at),
    }


@router.post("/drafts")
def create_draft(body: DraftBody, retry_key: RetryKey, db: DB, user: Agent):
    c = customer(db, user, body.customer_id) if body.customer_id else None
    did = uid("D")
    existing = repeat(db, retry_key, user, "draft", body.model_dump(), did)
    if existing:
        return as_draft(draft_for(db, user, existing))
    start = perf_counter()
    draft = analyze(body.text, c.profile if c else {}, body.mode)
    d = Draft(
        id=did,
        user_id=user.id,
        mode=body.mode,
        customer_id=body.customer_id,
        version=c.version if c else 0,
        source=body.text,
        initial=draft,
        current=draft,
        duration_ms=round((perf_counter() - start) * 1000),
        created_at=clock(db),
    )
    db.add(d)
    db.flush()
    return as_draft(d)


@router.post("/drafts/from-model")
def transfer_draft(body: TransferRequest, retry_key: RetryKey, db: DB, user: Agent):
    from app.ai.transfer import import_review

    return as_draft(import_review(db, user, body, retry_key))


@router.get("/drafts")
def drafts(db: DB, user: Agent):
    rows = db.scalars(
        select(Draft)
        .where(
            Draft.user_id == user.id,
            Draft.status == "open",
            (Draft.customer_id.is_(None))
            | (
                Draft.customer_id.in_(
                    select(Customer.id).where(Customer.store == user.store, Customer.owner_id == user.id)
                )
            ),
        )
        .order_by(Draft.created_at.desc())
    )
    return [as_draft(d) for d in rows]


@router.get("/drafts/{did}")
def draft_detail(did: str, db: DB, user: Agent):
    return as_draft(draft_for(db, user, did))


@router.get("/drafts/{did}/revisions")
def draft_versions(did: str, db: DB, user: Agent):
    draft = draft_for(db, user, did)
    snapshots = {1: draft.initial, draft.revision: draft.current}
    for row in db.scalars(select(PreviousDraft).where(PreviousDraft.draft_id == did)):
        snapshots[row.revision] = row.snapshot
    return [
        {"revision": n, **{k: v for k, v in snapshots[n].items() if k != "base_profile"}}
        for n in sorted(snapshots)
    ]


def open_draft(db, user, did, revision):
    d = draft_for(db, user, did)
    require(d.status == "open" and d.revision == revision, "草稿已变化或已处理，请刷新后再试", 409)
    for op in db.scalars(select(Operation).where(Operation.draft_id == did, Operation.state == "prepared")):
        op.state = "not_applied"
    return d


@router.patch("/drafts/{did}")
def edit_draft(did: str, body: DraftPatch, db: DB, user: Agent):
    protect(body.model_dump())
    d = open_draft(db, user, did, body.revision)
    db.add(PreviousDraft(draft_id=did, revision=d.revision, snapshot=d.current))
    d.current = {**d.current, "profile": body.profile.model_dump()}
    if body.name is not None:
        d.current = {**d.current, "name": body.name}
    if body.selected is not None:
        d.current = {**d.current, "selected": body.selected}
    d.revision += 1
    return as_draft(d)


class Reject(Input):
    revision: int = 1


@router.post("/drafts/{did}/reject")
def reject_draft(did: str, db: DB, user: Agent, body: Reject | None = None):
    d = open_draft(db, user, did, body.revision if body else 1)
    d.status = "rejected"
    return as_draft(d)


class FeedbackDraft(Input):
    listing_id: str = Field(min_length=1, max_length=96)
    feedback: str = Field(default="", max_length=2000)
    attitude: str = Field(default="", max_length=64)


class ViewingNotes(Input):
    items: list[FeedbackDraft] = Field(max_length=20)
    raw: str = Field(default="", max_length=5000)
    visited: str = Field(default="", max_length=80)
    revision: int = Field(ge=0)


def notes_version(row):
    return row.revision if row and row.content else 0


def check_notes(db, cid, user_id, revision):
    row = db.get(VisitDraft, (cid, user_id))
    require(notes_version(row) == revision, "带看草稿已更新，请重新载入再核对", 409)
    return row


@router.get("/visit-drafts/{cid}")
def viewing_notes(cid: str, db: DB, user: Agent):
    customer(db, user, cid)
    row = db.get(VisitDraft, (cid, user.id))
    if row and row.content:
        return {**row.content, "revision": row.revision}
    return {"items": [], "raw": "", "visited": "", "revision": 0}


@router.put("/visit-drafts/{cid}")
def save_viewing_notes(cid: str, body: ViewingNotes, db: DB, user: Agent):
    customer(db, user, cid)
    row = check_notes(db, cid, user.id, body.revision)
    content = body.model_dump(exclude={"revision"})
    protect(content)
    if body.visited:
        parse(body.visited)
    ids = [item.listing_id for item in body.items]
    require(len(ids) == len(set(ids)), "请合并同一房源的反馈")
    for lid in ids:
        listing(db, lid)
    if not row:
        row = VisitDraft(customer_id=cid, user_id=user.id, revision=0)
        db.add(row)
    row.revision += 1
    row.content = content
    for op in db.scalars(
        select(Operation).where(
            Operation.customer_id == cid,
            Operation.user_id == user.id,
            Operation.action == "visit.create",
            Operation.state == "prepared",
        )
    ):
        op.state = "not_applied"
    return {**content, "revision": row.revision}


def versions(c):
    return {
        "profile": c.version,
        "inventory": INVENTORY_VERSION,
        "commute": COMMUTE_VERSION,
        "rule": RULE_VERSION,
    }


def needs_review(db, c):
    pending = db.scalars(select(Source).where(Source.customer_id == c.id))
    return any(set(s.pending) - {"deadline"} for s in pending)


def match_ready(db, c):
    require(not needs_review(db, c), "新回复尚待核对，请先审核需求", 409)


def eligible(db, c, lid):
    match_ready(db, c)
    home = listing(db, lid)
    require(match(c.profile, [home.data])[0]["group"] == "fit", "房源不符合当前条件或仍缺必要依据", 409)
    return home.data


@router.get("/listings")
def homes(db: DB, user: Agent):
    stmt = select(Listing.data).order_by(Listing.id)
    if not db.info.get("tenant"):
        stmt = stmt.where(Listing.store == user.store)
    return list(db.scalars(stmt))


@router.get("/listings/{lid}")
def home_detail(lid: str, db: DB, user: Agent):
    return listing(db, lid).data


@router.post("/matches/preview")
def compare(body: Compare, db: DB, user: Agent):
    c = customer(db, user, body.customer_id, body.version)
    match_ready(db, c)
    profile = validate_profile(body.profile.model_dump()) if body.profile else c.profile
    protect(profile)
    ranked = match(profile, homes(db, user))
    mr = MatchResult(
        id=uid("M"),
        customer_id=c.id,
        owner_id=user.id,
        trial=bool(body.profile),
        versions=versions(c),
        items=ranked,
    )
    db.add(mr)
    return {"items": ranked, "match_id": mr.id, "versions": mr.versions, "trial": mr.trial}


def get_match(db, user, mid):
    row = db.get(MatchResult, mid)
    check_scope(row and row.owner_id == user.id)
    c = customer(db, user, row.customer_id)
    return row, c


@router.get("/matches/{mid}")
def show_match(mid: str, db: DB, user: Agent):
    row, c = get_match(db, user, mid)
    return {
        "items": row.items,
        "match_id": mid,
        "versions": row.versions,
        "trial": row.trial,
        "stale": row.versions != versions(c) or needs_review(db, c),
    }


def validate_choice(db, c, row, ids):
    match_ready(db, c)
    require(not row.trial and row.versions == versions(c), "须基于最新正式匹配结果操作", 409)
    require(
        len(set(ids)) == len(ids) and set(ids) <= {i["id"] for i in row.items if i["group"] == "fit"},
        "仅可选择符合的房源，不可重复选入",
    )
    for lid in ids:
        eligible(db, c, lid)


@router.post("/matches/{mid}/impressions")
def impressions(mid: str, body: Selection, db: DB, user: Agent):
    row, c = get_match(db, user, mid)
    validate_choice(db, c, row, body.listing_ids)
    row.shown = sorted(set(row.shown + body.listing_ids))
    return {"listing_ids": row.shown}


@router.get("/recommendation-lists/{cid}")
def read_list(cid: str, db: DB, user: Agent):
    c = customer(db, user, cid)
    rec = db.get(Recommendation, cid)
    if rec is None:
        return {"listing_ids": [], "version": 0}
    m = db.get(MatchResult, rec.match_id)
    valid = m.versions == versions(c) and m.owner_id == user.id and not needs_review(db, c)
    return {"listing_ids": rec.listing_ids if valid else [], "version": rec.version, "stale": not valid}


@router.put("/recommendation-lists/{cid}/items")
def save_list(cid: str, body: Recommend, db: DB, user: Agent):
    m, c = get_match(db, user, body.match_id)
    check_scope(c.id == cid)
    validate_choice(db, c, m, body.listing_ids)
    old = db.get(Recommendation, cid)
    if body.version is not None:
        require(body.version == (old.version if old else 0), "推荐清单已更新，请刷新", 409)
    if old:
        old.match_id = m.id
        old.listing_ids = body.listing_ids
        old.version += 1
    else:
        db.add(Recommendation(customer_id=cid, match_id=m.id, listing_ids=body.listing_ids))
    return read_list(cid, db, user)
