"""SaaS model center. Only verified connections may process approved fictional cases."""

import re
from datetime import timedelta
from decimal import Decimal
from time import monotonic
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, delete, func, select

from app.common import RetryKey, check_scope, iso, now, require, token_hash, uid, utc
from app.saas import CenterDB, Identity, Membership, PortalSession, Workspace

from . import connections, transfer
from .center_ledger import (
    DEADLINE,
    POOLS,
    TASKS,
    TOTAL,
    UNIT,
    VENDORS,
    Adapter,
    Attempt,
    Audit,
    Catalog,
    Fiction,
    Invitation,
    ModelConnection,
    Policy,
    RequestSpec,
    amount,
    receipt,
    reserve,
    serialize,
    settle,
    usage,
)
from .evidence import review_candidate
from .privacy import guard_text
from .replay import EXAMPLES
from .suggestion_review import review_hints

router = APIRouter(prefix="/models", tags=["模型中心"])
router.include_router(connections.router)
# Test-only in-process adapters. Ordinary deployments use model-scoped connections.
ADAPTERS: dict[str, Adapter] = {}

Money = Annotated[Decimal, Field(ge=0, le=3, decimal_places=4)]
Rate = Annotated[Decimal, Field(gt=0, le=1000, decimal_places=3)]
Identifier = Annotated[str, Field(min_length=1, max_length=144)]
Label = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")]
Task = Literal["requirements", "advisor", "viewing", "follow_up", "handover"]
BASE_CASES = {
    **{
        k: {"title": title, "source": source, "task": "requirements"}
        for k, (title, source) in EXAMPLES.items()
    },
    "viewing": {"title": "带看反馈", "source": "甲房临街太吵，乙房采光好，想再问押金。", "task": "viewing"},
    "advisor": {
        "title": "推荐理由",
        "source": "规则筛选结果为甲房符合条件，月租 3000 元，步行至地铁 8 分钟。",
        "task": "advisor",
    },
    "follow_up": {
        "title": "确认时间",
        "source": "周末可能有空，周五再确定时间。暂未预约。",
        "task": "follow_up",
    },
    "handover": {
        "title": "押金交接",
        "source": "需向房东确认押金，内部期限 11:30，客户希望 12:00 前回复，尚未承诺。",
        "task": "handover",
    },
}


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ModelSpec(Input):
    vendor: Literal["bailian", "deepseek", "openai", "compatible"]
    model: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,119}$")
    version: Label
    enabled: bool
    input_price: Rate
    output_price: Rate


class Allocation(Input):
    workspace: Identifier
    available: list[Identifier] = Field(max_length=32)
    ceiling: Money


class Routing(Input):
    routes: dict[Task, Identifier]
    budget: Money


class Invite(Input):
    workspace: Identifier
    username: Identifier
    tasks: list[Task] = Field(min_length=1, max_length=5)
    attempts: int = Field(ge=1, le=1000)
    hours: int = Field(ge=1, le=720)


class Revoke(Input):
    workspace: Identifier
    username: Identifier


class Submission(Input):
    task: Task = "requirements"
    source: str = Field(min_length=4, max_length=2000)
    fictional: Literal[True]
    case_id: Identifier | None = None
    revision: int = Field(default=0, ge=0)


class CaseVersion(Input):
    case_id: Identifier
    revision: int = Field(ge=1)


class Review(CaseVersion):
    decision: Literal["approved", "rejected"]


class Run(CaseVersion):
    task: Task


class Reconciliation(Input):
    attempt_id: Identifier
    input_tokens: int = Field(strict=True)
    output_tokens: int = Field(strict=True)
    confirmed: Literal[True]


class Suggestion(Input):
    suggestion: str = Field(min_length=1, max_length=1800)
    evidence: list[str] = Field(min_length=1, max_length=8)


def audit(db, workspace, action, target):
    db.add(Audit(workspace=workspace, actor=db.info["principal"], action=action, target=target))


def purge_workspace(db, tenant_id):
    """Discard case bodies and capability grants. Never roll back a reservation."""
    serialize(db)
    for table in (transfer.PendingReview, Fiction, Invitation, Policy, Audit):
        db.execute(delete(table).where(table.workspace == tenant_id))
    # Keep the aggregate ledger without an account name or plaintext case.
    for row in db.scalars(select(Attempt).where(Attempt.workspace == tenant_id)):
        row.username = row.id
        row.case_id = "expired"


def active(space):
    return space and (space.expires_at is None or utc(space.expires_at) > now())


def workspace(db, key):
    space = db.get(Workspace, key)
    require(active(space), "空间不存在或已过期", 409)
    return space


def valid_grant(invite):
    return bool(invite and not invite.revoked and utc(invite.expires) > now())


def privilege(db):
    check_scope(not db.info["platform"])
    tid, principal = db.info["tenant"], db.info["principal"]
    workspace(db, tid)
    grant = db.get(Invitation, (tid, principal))
    require(valid_grant(grant), "需要有效的特邀资格", 403)
    return grant


def fiction_source(db, version):
    row = db.get(Fiction, version.case_id)
    check_scope(row and row.workspace == db.info["tenant"] and row.username == db.info["principal"])
    require(row.revision == version.revision, "案例已修改，请重新核对版本", 409)
    return row


def confirm_case(db, body):
    if body.case_id in BASE_CASES:
        item = BASE_CASES[body.case_id]
        require(item["task"] == body.task and body.revision == 1, "预置案例与任务或版本不匹配", 409)
        return item["source"]
    row = fiction_source(db, body)
    require(row.state == "approved" and body.task == row.task, "当前版本尚未经审核或用途不符", 409)
    return row.source


def safe_text(source):
    guard_text(source)
    require(
        not re.search(r"(?<![a-zA-Z0-9])(?:C|SRC|OP|MSG|APT|USER|T)-[A-Za-z0-9-]{3,}", source),
        "请去除内部编号",
    )


def model_view(row, connection, platform):
    return {
        "key": row.key,
        "vendor": row.vendor,
        "model": row.model,
        "version": row.version,
        "enabled": row.enabled,
        "connected": row.vendor in ADAPTERS or connections.usable(connection),
        **(
            {"has_key": connection is not None, "connection_url": connection.base_url if connection else None}
            if platform
            else {}
        ),
        "input_price": row.input_rate / 1000,
        "output_price": row.output_rate / 1000,
        "revised": iso(row.revised),
    }


def policy_view(policy):
    if not policy:
        return {"available": [], "routes": {}, "ceiling": "0", "budget": "0"}
    return {
        "available": policy.available,
        "routes": policy.routes,
        "ceiling": amount(policy.ceiling),
        "budget": amount(policy.budget),
    }


def invite_view(row):
    return {
        "workspace": row.workspace,
        "username": row.username,
        "expires": iso(row.expires),
        "valid": valid_grant(row),
        "revoked": row.revoked,
        "attempts": row.attempts,
        "tasks": row.tasks,
    }


def comparison(db, filters):
    # Operational data only; accuracy requires a separately scored, frozen batch.
    summary = (
        select(
            Attempt.model_key,
            Attempt.version,
            func.count(Attempt.id),
            func.sum(case((Attempt.status == "candidate", 1), else_=0)),
            func.sum(case((Attempt.status == "timeout", 1), else_=0)),
            func.avg(Attempt.elapsed_ms),
            func.sum(Attempt.held),
            func.sum(Attempt.charged),
        )
        .where(*filters)
        .group_by(Attempt.model_key, Attempt.version)
        .order_by(Attempt.model_key, Attempt.version)
    )
    return [
        {
            "model": model,
            "version": version,
            "count": count,
            "candidates": ok,
            "timeouts": timeout,
            "latency": round(ms) if ms is not None else None,
            "held": amount(held),
            "spent": amount(spent or 0),
        }
        for model, version, count, ok, timeout, ms, held, spent in db.execute(summary)
    ]


@router.get("")
def overview(db: CenterDB):
    info = db.info
    platform, admin = info["platform"], info["admin"]
    tenant, principal = info["tenant"], info["principal"]
    policy = db.get(Policy, tenant) if tenant else None
    catalog = (
        select(Catalog, ModelConnection)
        .outerjoin(ModelConnection, ModelConnection.model_key == Catalog.key)
        .order_by(Catalog.key)
    )
    cases = select(Fiction).order_by(Fiction.submitted.desc())
    invites = select(Invitation).order_by(Invitation.expires.desc())
    history = select(Audit).order_by(Audit.at.desc())
    filters = []
    spaces = []
    if platform:
        policies = {row.workspace: row for row in db.scalars(select(Policy))}
        eligible = (
            select(Membership.workspace_id)
            .join(Identity)
            .where(Membership.enabled, Identity.guest.is_(False), Identity.platform.is_(False))
        )
        spaces = [
            {"id": row.id, "name": row.name, "kind": row.kind, **policy_view(policies.get(row.id))}
            for row in db.scalars(
                select(Workspace).where(Workspace.id.in_(eligible)).order_by(Workspace.name, Workspace.id)
            )
            if active(row)
        ]
        cases = cases.join(Workspace, Fiction.workspace == Workspace.id).where(
            (Workspace.expires_at.is_(None)) | (Workspace.expires_at > now()),
            Fiction.state == "pending",
        )
    else:
        catalog = catalog.where(Catalog.key.in_(policy.available if policy else []))
        cases = cases.where(Fiction.workspace == tenant, Fiction.username == principal)
        invites = invites.where(Invitation.workspace == tenant, Invitation.username == principal)
        history = history.where(Audit.workspace == tenant, Audit.action.in_(["企业分配", "任务路由"]))
        filters = [Attempt.workspace == tenant, Attempt.pool == "trial"]
        if not admin:
            filters.append(Attempt.username == principal)
    last = select(Attempt).where(*filters).order_by(Attempt.started.desc()).limit(30)
    account_usage = usage(db, TOTAL if platform else policy.budget if policy else 0, *filters)
    if not platform and not admin:
        # A member's own spend is not the remaining balance shared by the whole workspace.
        account_usage.pop("budget")
        account_usage.pop("available")
    return {
        "platform": platform,
        "admin": admin,
        "tenant": tenant,
        "vendors": VENDORS,
        "tasks": TASKS,
        "spaces": spaces,
        "catalog": [model_view(row, connection, platform) for row, connection in db.execute(catalog)],
        **({"credential_storage": connections.storage_ready()} if platform else {}),
        "policy": policy_view(policy),
        "recoverable": transfer.available(db, policy),
        "invites": [invite_view(row) for row in db.scalars(invites.limit(100))],
        "presets": [{"id": key, **entry, "revision": 1} for key, entry in BASE_CASES.items()],
        "cases": [
            {
                "id": row.key,
                "task": row.task,
                "source": row.source,
                "revision": row.revision,
                "state": row.state,
                "submitted": iso(row.submitted),
            }
            for row in db.scalars(cases.limit(50))
        ],
        "budget": account_usage,
        "pools": {k: usage(db, value, Attempt.pool == k) for k, value in POOLS.items()} if platform else {},
        "runs": [receipt(row) for row in db.scalars(last)],
        "comparison": comparison(db, filters),
        "audit": [
            {"id": row.id, "action": row.action, "target": row.target, "at": iso(row.at), "actor": row.actor}
            for row in db.scalars(history.limit(25))
        ]
        if platform or admin
        else [],
    }


@router.post("/catalog")
def configure(body: ModelSpec, db: CenterDB):
    check_scope(db.info["platform"])
    guard_text(body.model + " " + body.version)
    require(".." not in body.model and "//" not in body.model, "模型标识格式无效")
    serialize(db)
    key = f"{body.vendor}/{body.model}"
    row = db.get(Catalog, key)
    if not row:
        row = Catalog(key=key, vendor=body.vendor, model=body.model)
        db.add(row)
    row.version, row.enabled = body.version, body.enabled
    row.input_rate, row.output_rate = int(body.input_price * 1000), int(body.output_price * 1000)
    audit(db, "", "启用模型" if row.enabled else "停用模型", f"{key} · {row.version}")
    db.flush()
    return model_view(row, db.get(ModelConnection, key), True)


@router.post("/allocation")
def allocate(body: Allocation, db: CenterDB):
    check_scope(db.info["platform"])
    serialize(db)
    space = workspace(db, body.workspace)
    keys = list(dict.fromkeys(body.available))
    for key in keys:
        require(db.get(Catalog, key), "模型未登记")
    policy = db.get(Policy, space.id)
    cap = int(body.ceiling * UNIT)
    if not policy:
        policy = Policy(workspace=space.id, routes={}, budget=cap)
        db.add(policy)
    policy.ceiling, policy.available = cap, keys
    policy.routes = {k: v for k, v in policy.routes.items() if v in keys}
    policy.budget = min(policy.budget, cap)
    if space.kind == "trial":
        policy.budget = cap
        policy.routes = {task: keys[0] for task in TASKS} if keys else {}
    audit(db, space.id, "企业分配", f"{space.name} · {len(keys)} 个模型 · {amount(cap)} 元")
    return policy_view(policy)


@router.post("/routes")
def routing(body: Routing, db: CenterDB):
    check_scope(db.info["admin"] and not db.info["trial"] and not db.info["platform"])
    serialize(db)
    member = db.get(Membership, (db.info["principal"], db.info["tenant"]))
    check_scope(member and member.enabled and member.admin)
    policy = db.get(Policy, db.info["tenant"])
    require(policy and int(body.budget * UNIT) <= policy.ceiling, "不能超过平台授予的额度", 409)
    for key in body.routes.values():
        check_scope(key in policy.available)
        require(db.get(Catalog, key).enabled, "模型已停用，请改选其他模型", 409)
    policy.routes, policy.budget = body.routes, int(body.budget * UNIT)
    audit(db, policy.workspace, "任务路由", f"{len(body.routes)} 项 · {body.budget} 元")
    return policy_view(policy)


@router.post("/invite")
def invite(body: Invite, db: CenterDB):
    check_scope(db.info["platform"])
    serialize(db)
    space = workspace(db, body.workspace)
    person = db.get(Identity, body.username)
    check_scope(person and not person.guest and not person.platform)
    check_scope(
        db.scalar(
            select(Membership).where(
                Membership.workspace_id == space.id,
                Membership.username == body.username,
                Membership.enabled.is_(True),
            )
        )
    )
    grant = db.get(Invitation, (space.id, body.username))
    if grant:
        grant.generation += 1
    else:
        grant = Invitation(workspace=space.id, username=body.username)
        db.add(grant)
    grant.revoked, grant.attempts = False, body.attempts
    grant.expires = now() + timedelta(hours=body.hours)
    grant.tasks = list(dict.fromkeys(body.tasks))
    audit(db, space.id, "授予特邀", f"{space.name} · {body.username} · {body.hours} 小时")
    return invite_view(grant)


@router.post("/revoke")
def revoke(body: Revoke, db: CenterDB):
    check_scope(db.info["platform"])
    serialize(db)
    grant = db.get(Invitation, (body.workspace, body.username))
    check_scope(grant)
    grant.revoked = True
    grant.generation += 1
    db.execute(
        delete(transfer.PendingReview).where(
            transfer.PendingReview.workspace == grant.workspace,
            transfer.PendingReview.username == grant.username,
        )
    )
    audit(db, grant.workspace, "撤销特邀", body.username)
    return invite_view(grant)


@router.post("/cases")
def submit(body: Submission, db: CenterDB):
    serialize(db)
    grant = privilege(db)
    check_scope(body.task in grant.tasks)
    safe_text(body.source)
    if body.case_id:
        row = fiction_source(db, body)
        require(row.task == body.task, "修改时不能更换案例用途，请另建案例。", 409)
        row.revision += 1
    else:
        row = Fiction(
            key=uid("FC"), workspace=grant.workspace, username=grant.username, task=body.task, revision=1
        )
        db.add(row)
    row.submitted, row.source, row.state = now(), body.source, "pending"
    audit(db, grant.workspace, "提交虚构案例", f"{row.key} · v{row.revision}")
    return {"id": row.key, "revision": row.revision}


@router.post("/review")
def review(body: Review, db: CenterDB):
    check_scope(db.info["platform"])
    serialize(db)
    row = db.get(Fiction, body.case_id)
    check_scope(row)
    workspace(db, row.workspace)
    require(row.state == "pending" and row.revision == body.revision, "待审版本已失效", 409)
    row.state = body.decision
    audit(
        db, row.workspace, "审核通过" if row.state == "approved" else "退回", f"{row.key} · v{row.revision}"
    )
    return {"state": row.state}


def session_guard(db, context):
    info = db.info
    session = db.get(PortalSession, info["session_id"])
    check_scope(
        session
        and session.context == context
        and session.username == info["principal"]
        and session.workspace_id == info["tenant"]
        and session.account_id == info["account_id"]
        and utc(session.expires_at) > now()
    )
    membership = db.get(Membership, (session.username, session.workspace_id))
    check_scope(membership and membership.enabled)


def request_policy(db, body):
    grant = privilege(db)
    check_scope(body.task in grant.tasks)
    source = confirm_case(db, body)
    safe_text(source)
    policy = db.get(Policy, grant.workspace)
    key = policy and policy.routes.get(body.task)
    require(key and key in policy.available, "本任务尚未分配模型", 409)
    model = db.get(Catalog, key)
    require(model and model.enabled, "当前模型已停用，请由管理员重新选择", 409)
    return grant, source, policy, model


def validate_candidate(task, raw, source):
    if task == "requirements":
        return review_candidate(raw, source, {})
    candidate = Suggestion.model_validate_json(raw)
    guard_text(candidate.model_dump_json())
    if not all(quote.strip() and quote in source for quote in candidate.evidence):
        raise ValueError("候选草稿缺少原文依据")
    data = candidate.model_dump()
    hints = review_hints(task, candidate.suggestion, source)
    if hints:
        data["review_hints"] = hints
    return data


def prior_run(db, grant, body, fingerprint):
    previous = db.scalar(
        select(Attempt).where(
            Attempt.workspace == grant.workspace,
            Attempt.username == grant.username,
            Attempt.request_id == fingerprint,
        )
    )
    if previous:
        require(
            (previous.task, previous.case_id, previous.revision) == (body.task, body.case_id, body.revision),
            "操作编号已被使用",
            409,
        )
        return {"receipt": receipt(previous), "candidate": None}
    return None


@router.post("/run")
def run(body: Run, db: CenterDB, key: RetryKey):
    """Execute one approved fictional case. The adapter cannot write any business data."""
    session = db.get(PortalSession, db.info["session_id"])
    check_scope(session)
    context = session.context
    serialize(db)
    session_guard(db, context)
    grant, source, policy, model = request_policy(db, body)
    fingerprint = token_hash(key)
    if previous := prior_run(db, grant, body, fingerprint):
        return previous
    spec = RequestSpec(model.model, model.version, body.task, source)
    adapter = ADAPTERS.get(model.vendor)
    if adapter is None:
        connection = db.get(ModelConnection, model.key)
        require(connection, "未接入真实模型，请使用固定回放或手工录入", 409)
        url, secret = connection.base_url, connections.recover(connection)
        expected = grant.generation, model.key, model.revised, source
        db.commit()
        send = connections.prepare(url, secret, spec)
        # DNS checks can take time. Revalidate the entire grant before reserving or dispatching.
        serialize(db)
        session_guard(db, context)
        grant, source, policy, model = request_policy(db, body)
        check_scope(expected == (grant.generation, model.key, model.revised, source))
        if previous := prior_run(db, grant, body, fingerprint):
            return previous
    attempt = Attempt(
        workspace=grant.workspace,
        username=grant.username,
        request_id=fingerprint,
        task=body.task,
        case_id=body.case_id,
        revision=body.revision,
        pool="trial",
        model_key=model.key,
        version=model.version,
        price_at=model.revised,
        input_rate=model.input_rate,
        output_rate=model.output_rate,
    )
    reserve(
        db, pool="trial", entry=attempt, limit=min(policy.ceiling, policy.budget), max_attempts=grant.attempts
    )
    generation, attempt_id = grant.generation, attempt.id
    db.commit()
    started = monotonic()
    candidate = reply = None
    try:
        reply = adapter(spec) if adapter is not None else send()
        if monotonic() - started > DEADLINE:
            raise TimeoutError()
        candidate = validate_candidate(body.task, reply.content, source)
        status = "candidate"
    except TimeoutError:
        status = "timeout"
    except ValueError:
        status = "invalid"
    except (OSError, RuntimeError, TypeError, AttributeError):
        # An upstream error might contain credentials or personal details.
        status = "failed"
    elapsed = int((monotonic() - started) * 1000)
    serialize(db)
    attempt = db.get(Attempt, attempt_id)
    if attempt.status != "reserved":
        # The platform already closed an overdue request against a delayed invoice.
        # Its cost and recorded timeout stand even when the adapter finally returns.
        return {"receipt": receipt(attempt), "candidate": None}
    if reply is not None:
        try:
            settle(attempt, reply.input_tokens, reply.output_tokens)
        except (HTTPException, AttributeError):
            status, candidate = "unknown_usage", None
    attempt.status, attempt.elapsed_ms = status, elapsed
    try:
        session_guard(db, context)
        grant, current_source, _, current = request_policy(db, body)
        check_scope(
            generation == grant.generation
            and current_source == source
            and current.key == attempt.model_key
            and current.version == attempt.version
            and current.revised == attempt.price_at
        )
    except HTTPException:
        if candidate is not None:
            attempt.status = "withheld"
        db.commit()
        raise HTTPException(403, "权限或版本已变化，结果未展示") from None
    if candidate is not None:
        transfer.stage(db, attempt, grant, source, candidate)
    return {"receipt": receipt(attempt), "candidate": candidate}


@router.post("/reconcile")
def reconcile(body: Reconciliation, db: CenterDB):
    """Late billing information may settle a hold but cannot change the outcome."""
    check_scope(db.info["platform"])
    serialize(db)
    row = db.get(Attempt, body.attempt_id)
    check_scope(row)
    if row.status == "reserved":
        require(utc(row.started) + timedelta(seconds=DEADLINE) < now(), "调用仍在进行", 409)
        row.status = "timeout"
    settle(row, body.input_tokens, body.output_tokens)
    audit(db, row.workspace, "核对账单", row.id)
    return receipt(row)
