"""Read projections. History follows the customer. Closed handoffs expose no client records."""

import re
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta

from fastapi import APIRouter
from sqlalchemy import and_, func, or_, select

from app import sharing
from app.ai import guard_text
from app.common import (
    DB,
    LOCAL,
    Agent,
    User,
    as_customer,
    check_scope,
    clock,
    customer,
    iso,
    listing,
    parse,
    require,
    title_of,
    utc,
)
from app.contracts import Suggestion
from app.core import homes, needs_review
from app.domain import Profile
from app.domain.profile import BudgetException
from app.models import (
    Account,
    Appointment,
    Customer,
    Draft,
    Event,
    Handoff,
    Message,
    Operation,
    Task,
    Visit,
)

router = APIRouter()


def encode(db, row):
    out = {
        "id": row.id,
        "customer_id": row.customer_id,
        "customer_name": db.get(Customer, row.customer_id).name,
        "owner_id": row.owner_id,
        "owner_name": title_of(db, row.owner_id),
    }
    if isinstance(row, Task):
        out.update(
            title=row.title,
            due_at=iso(row.due_at),
            requested_by_at=iso(row.requested_by_at),
            promised_by_at=iso(row.promised_by_at),
            status=row.status,
            revision=row.revision,
        )
    elif isinstance(row, Appointment):
        out.update(
            listing_id=row.listing_id,
            listing_name=listing(db, row.listing_id).data["name"],
            start_at=iso(row.start_at),
            end_at=iso(row.end_at),
            agreement=row.agreement,
            status=row.status,
            revision=row.revision,
        )
    elif isinstance(row, Visit):
        out.update(visited_at=iso(row.visited_at), items=row.items)
    elif isinstance(row, Message):
        out.update(text=row.text, sent_at=iso(row.sent_at))
    return out


def owned(db, user, model, order):
    stmt = (
        select(model)
        .join(Customer, Customer.id == model.customer_id)
        .where(Customer.owner_id == user.id, Customer.store == user.store)
        .order_by(order, model.id)
    )
    return [encode(db, row) for row in db.scalars(stmt)]


def view_one(db, user, model, rid):
    obj = db.get(model, rid)
    check_scope(obj)
    customer(db, user, obj.customer_id)
    return encode(db, obj)


@router.get("/tasks")
def tasks(db: DB, user: Agent):
    return owned(db, user, Task, Task.due_at)


@router.get("/tasks/{rid}")
def task(rid: str, db: DB, user: Agent):
    return view_one(db, user, Task, rid)


@router.get("/appointments")
@router.get("/calendar")
def appointments(db: DB, user: Agent):
    rows = owned(db, user, Appointment, Appointment.start_at)
    waiting = {cid: needs_review(db, db.get(Customer, cid)) for cid in {r["customer_id"] for r in rows}}
    for row in rows:
        row["requires_review"] = row["status"] == "scheduled" and waiting[row["customer_id"]]
    return rows


@router.get("/appointments/{rid}")
def appointment(rid: str, db: DB, user: Agent):
    row = view_one(db, user, Appointment, rid)
    row["requires_review"] = row["status"] == "scheduled" and needs_review(
        db, db.get(Customer, row["customer_id"])
    )
    return row


@router.get("/outbox")
def messages(db: DB, user: Agent):
    return owned(db, user, Message, Message.sent_at.desc())


@router.get("/visits")
def visits(db: DB, user: Agent):
    return owned(db, user, Visit, Visit.visited_at.desc())


@router.get("/visits/{rid}")
def visit(rid: str, db: DB, user: Agent):
    return view_one(db, user, Visit, rid)


def outstanding(db, c):
    jobs = list(
        db.scalars(select(Task).where(Task.customer_id == c.id, Task.status == "pending").order_by(Task.id))
    )
    future = list(
        db.scalars(
            select(Appointment)
            .where(
                Appointment.customer_id == c.id,
                Appointment.status == "scheduled",
                Appointment.start_at > clock(db),
            )
            .order_by(Appointment.id)
        )
    )
    return jobs, future


def snapshot(db, c):
    jobs, future = outstanding(db, c)
    return {"tasks": [encode(db, t) for t in jobs], "appointments": [encode(db, a) for a in future]}


def handoff_view(db, user, h):
    check_scope(h and user.id in (h.from_id, h.to_id))
    c = db.get(Customer, h.customer_id)
    check_scope(c)
    shared = h.status == "pending" and h.from_id == c.owner_id and h.snapshot_version == c.business_version
    if shared:
        shared = sharing.eligible_agent(db, c.store, db.get(Account, h.to_id))
    owner = user.id == c.owner_id and user.store == c.store
    visible = (shared and (owner or user.id == h.to_id)) or (owner and h.status == "accepted")
    preview = visible and not owner and db.info.get("tenant")
    name = f"客户 · {c.id[-4:]}" if preview else c.name
    data = h.snapshot if visible else {"tasks": [], "appointments": []}
    if preview:
        # The designated recipient can review commitments and reserved slots only.
        data = {
            "tasks": [{**row, "customer_name": name} for row in data["tasks"]],
            "appointments": [{**row, "customer_name": name, "agreement": ""} for row in data["appointments"]],
        }
    return dict(
        id=h.id,
        from_id=h.from_id,
        to_id=h.to_id,
        from_name=title_of(db, h.from_id),
        to_name=title_of(db, h.to_id),
        status=h.status,
        created_at=iso(h.created_at),
        customer_id=c.id if visible else "",
        customer_name=name if visible or owner else "",
        # Returning an offer revokes the preview, but its author keeps their own explanation.
        reason=h.reason if h.status == "returned" and (owner or user.id == h.to_id) else "",
        summary=h.summary if visible else "",
        **data,
    )


@router.get("/handoffs")
def handoffs(db: DB, user: Agent):
    items = db.scalars(
        select(Handoff)
        .where(or_(Handoff.from_id == user.id, Handoff.to_id == user.id))
        .order_by(Handoff.created_at.desc(), Handoff.id)
    )
    return [handoff_view(db, user, h) for h in items]


@router.get("/handoffs/{hid}")
def handoff(hid: str, db: DB, user: Agent):
    return handoff_view(db, user, db.get(Handoff, hid))


@router.post("/suggestions")
def suggest_draft(body: Suggestion, db: DB, user: Agent):
    from app.ai.workflow import suggest
    from app.core import match_ready

    c = customer(db, user, body.customer_id)
    guard_text(body.text)
    catalogue = []
    if body.kind in {"advisor", "viewing", "handover"}:
        catalogue = homes(db, user)
        if body.kind == "advisor":
            match_ready(db, c)
    previous = [
        encode(db, v)
        for v in db.scalars(select(Visit).where(Visit.customer_id == c.id).order_by(Visit.visited_at.desc()))
    ]
    pending = snapshot(db, c)
    return suggest(
        body.kind,
        c.profile,
        text=body.text,
        homes=catalogue,
        history=as_customer(db, c)["history"],
        tasks=pending["tasks"],
        visits=previous,
        schedule=pending["appointments"],
    )


@router.get("/reports/store")
def store_report(db: DB, user: User, as_of: str | None = None, owner_id: str | None = None):
    check_scope(user.role == "manager")
    agents = {
        a.id: a.name
        for a in db.scalars(select(Account).where(Account.store == user.store, Account.role == "agent"))
    }
    check_scope(not owner_id or owner_id in agents)
    cutoff = parse(as_of) if as_of else clock(db)
    require(cutoff <= clock(db), "统计时点不能晚于当前演示时间")
    local = cutoff.astimezone(LOCAL)
    day0 = local.date() - timedelta(days=local.weekday())
    start = datetime.combine(day0, time(), tzinfo=LOCAL)
    trend = [
        {"date": (day0 + timedelta(days=i)).isoformat(), "new_customers": 0, "visits": 0} for i in range(7)
    ]
    jobs, stages, owners = {}, {}, {}
    followed = set()
    # Materialize owner changes as of cutoff before filtering. A join to the
    # customer's current store would move history on every cross-store handoff.
    rows = db.scalars(select(Event).where(Event.at <= cutoff).order_by(Event.at, Event.recorded_at))
    for e in rows:
        snap = e.snapshot
        if "task" in snap:
            jobs[snap["task"]["id"]] = snap["task"]
        for t in snap.get("transferred_tasks", []):
            jobs[t["id"]] = t
        if snap.get("stage"):
            stages[e.customer_id] = snap["stage"]
        if snap.get("owner_id"):
            owners[e.customer_id] = snap["owner_id"]
        if (
            snap.get("actor_store", "store01") != user.store
            or utc(e.at) < start
            or (owner_id and e.actor_id != owner_id)
        ):
            continue
        i = (utc(e.at).astimezone(LOCAL).date() - day0).days
        if e.kind in {"seed", "profile.new"}:
            trend[i]["new_customers"] += 1
        if e.kind == "communication.create":
            followed.add(e.customer_id)
        if e.kind == "visit.create":
            visited_at = parse(snap["visited_at"]) if "visited_at" in snap else utc(e.at)
            if start <= visited_at <= cutoff:
                i = (visited_at.astimezone(LOCAL).date() - day0).days
                trend[i]["visits"] += 1
                followed.add(e.customer_id)
    overdue = []
    for task in jobs.values():
        if (
            task["owner_id"] not in agents
            or task["status"] != "pending"
            or owner_id
            and task["owner_id"] != owner_id
        ):
            continue
        due = parse(task["due_at"])
        if due < cutoff:
            overdue.append(
                {
                    "id": task["id"],
                    "owner_name": agents[task["owner_id"]],
                    "category": "跟进提醒",
                    "due_at": iso(due),
                    "minutes": int((cutoff - due).total_seconds() // 60),
                    "status": "pending",
                }
            )
    return {
        "as_of": iso(cutoff),
        "new_customers": sum(t["new_customers"] for t in trend),
        "followed": len(followed),
        "visits": sum(t["visits"] for t in trend),
        "overdue": len(overdue),
        "overdue_tasks": sorted(overdue, key=lambda t: -t["minutes"]),
        "trend": trend,
        "stages": Counter(
            v
            for k, v in stages.items()
            if owners.get(k) in agents and (not owner_id or owners[k] == owner_id)
        ),
    }


@router.get("/reports/store/tasks")
def store_tasks(db: DB, user: User, as_of: str | None = None, owner_id: str | None = None):
    return store_report(db, user, as_of, owner_id)["overdue_tasks"]


REVIEW_PATHS = (Profile.model_fields.keys() - {"exception"}) | {
    f"exception.{key}" for key in BudgetException.model_fields
}
REVIEW_OUTCOMES = ("accepted", "modified", "not_adopted", "unchanged", "manual")


def review_fields(initial, source, previous, final):
    """Record outcomes only. A saved profile includes inherited values and unchecked suggestions."""
    evidence = {
        key
        for key, quote in initial.get("evidence", {}).items()
        if isinstance(quote, str)
        and quote.strip()
        and quote in source
        and key not in initial.get("unverified", [])
    }

    def flatten(profile):
        values = {key: profile.get(key, field.default) for key, field in Profile.model_fields.items()}
        exception = values.pop("exception") or {}
        for key in BudgetException.model_fields:
            values[f"exception.{key}"] = exception.get(key)
        return values

    before, proposed = flatten(previous), flatten(initial["profile"])
    outcomes = {}
    for path, value in flatten(final).items():
        candidate = proposed[path]
        if path.partition(".")[0] not in evidence or candidate in (None, ""):
            if value != before[path]:
                outcomes[path] = "manual"
        elif value == before[path] == candidate:
            outcomes[path] = "unchanged"
        elif value == before[path] or value in (None, ""):
            outcomes[path] = "not_adopted"
        elif value == candidate:
            outcomes[path] = "accepted"
        else:
            outcomes[path] = "modified"
    return outcomes


def version_label(value):
    if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,131}", value):
        try:
            guard_text(value)
            return value
        except ValueError:
            pass
    return "未知"


def field_counts(counts):
    applied = counts["accepted"] + counts["modified"]
    return {
        **{outcome: counts[outcome] for outcome in REVIEW_OUTCOMES},
        "applied": applied,
        "edit_rate": counts["modified"] / applied if applied else None,
    }


class ReviewSummary:
    def __init__(self):
        self.statuses = Counter()
        self.outcomes = Counter()
        self.elapsed = []

    def add(self, status, outcomes, elapsed):
        self.statuses[status] += 1
        self.outcomes.update(outcomes.values())
        if type(elapsed) is int and elapsed >= 0:
            self.elapsed.append(elapsed)

    def report(self):
        # Nearest rank. No interpolation of a latency that was never observed.
        samples = sorted(self.elapsed)
        n = len(samples)
        return {
            "drafts": self.statuses.total(),
            "reviewed": self.statuses["saved"],
            "pending": self.statuses["open"],
            "rejected": self.statuses["rejected"],
            "unconfirmed": self.statuses["unconfirmed"],
            **field_counts(self.outcomes),
            "timed": n,
            "p50_ms": samples[(n - 1) // 2] if n else None,
            "p95_ms": samples[(95 * n - 1) // 100] if n else None,
        }


def live_reviews(db, store):
    # Attribution follows the acting store at confirmation, even after customer transfers.
    stmt = (
        select(
            Draft.id,
            Draft.status,
            Draft.initial["origin"].label("origin"),
            Event.id.label("event_id"),
            Event.snapshot["live_fields"].label("fields"),
        )
        .select_from(Draft)
        .join(Account, Account.id == Draft.user_id)
        .outerjoin(
            Operation,
            and_(
                Operation.draft_id == Draft.id,
                Operation.user_id == Draft.user_id,
                Operation.customer_id == Draft.customer_id,
                Operation.action == "profile.save",
                Operation.state == "succeeded",
            ),
        )
        .outerjoin(
            Event,
            and_(
                Event.action_id == Operation.id,
                Event.customer_id == Draft.customer_id,
                Event.actor_id == Draft.user_id,
                Event.kind.in_(("profile.save", "profile.new")),
            ),
        )
        .where(
            Draft.mode == "live",
            func.coalesce(Event.snapshot["actor_store"].as_string(), Account.store) == store,
        )
    )
    total = ReviewSummary()
    versions = defaultdict(ReviewSummary)
    fields = defaultdict(Counter)
    seen = set()
    for row in db.execute(stmt):
        if row.id in seen:
            continue
        seen.add(row.id)
        origin = row.origin if isinstance(row.origin, dict) else {}
        version = tuple(version_label(origin.get(key)) for key in ("model", "version", "prompt"))
        status, outcomes = row.status, {}
        if status == "saved" and row.event_id:
            if isinstance(row.fields, dict):
                outcomes = {
                    path: value
                    for path, value in row.fields.items()
                    if path in REVIEW_PATHS and value in REVIEW_OUTCOMES
                }
            else:
                # Rebuild older events from frozen inputs only, never from today's customer profile.
                draft = db.get(Draft, row.id)
                event = db.get(Event, row.event_id)
                previous = draft.initial.get("base_profile", {} if event.kind == "profile.new" else None)
                final = event.snapshot.get("profile")
                if previous is not None and final is not None:
                    outcomes = review_fields(draft.initial, draft.source, previous, final)
        elif status not in {"open", "rejected"}:
            status = "unconfirmed"
        for path, outcome in outcomes.items():
            fields[path][outcome] += 1
        for summary in (total, versions[version]):
            summary.add(status, outcomes, origin.get("elapsed_ms"))
    return {
        **total.report(),
        "fields": [{"path": path, **field_counts(counts)} for path, counts in sorted(fields.items())],
        "versions": [
            {"model": model, "version": version, "prompt": prompt, **summary.report()}
            for (model, version, prompt), summary in sorted(versions.items())
        ],
    }


@router.get("/reports/evaluation")
def evaluation(db: DB, user: User):
    check_scope(user.role in {"manager", "evaluator"})

    def n(mode):
        return db.scalar(
            select(func.count())
            .select_from(Draft)
            .join(Account, Draft.user_id == Account.id)
            .where(Account.store == user.store, Draft.mode == mode)
        )

    # Keep existing local/manual counts separate from confirmed model imports.
    reviews = db.scalars(
        select(Event.snapshot["edited_paths"])
        .outerjoin(Operation, Operation.id == Event.action_id)
        .outerjoin(Draft, Draft.id == Operation.draft_id)
        .where(
            Event.kind.in_(["profile.save", "profile.new"]),
            func.coalesce(Event.snapshot["actor_store"].as_string(), "store01") == user.store,
            or_(Draft.mode.is_(None), Draft.mode != "live"),
        )
    ).all()
    live = live_reviews(db, user.store)

    def unapproved(model, action):
        check = (
            select(Event.action_id)
            .join(Operation, Operation.id == Event.action_id)
            .where(
                Event.kind == action,
                Event.customer_id == model.customer_id,
                Operation.state == "succeeded",
                Operation.action == action,
                Event.action_id == model.action_id,
            )
            .exists()
        )
        return db.scalar(
            select(func.count())
            .select_from(model)
            .join(Account, Account.id == model.owner_id)
            .where(Account.store == user.store, ~check)
        )

    return {
        "replay_drafts": n("replay"),
        "manual_drafts": n("manual"),
        "reviewed": len(reviews),
        "edited": sum(bool(paths) for paths in reviews),
        "live_samples": live["reviewed"],
        "live": live,
        "accuracy": None,
        "edit_rate": live["edit_rate"],
        "time_saved": None,
        "unauthorized_appointments": unapproved(Appointment, "appointment.create"),
        "unauthorized_messages": unapproved(Message, "message.send"),
    }
