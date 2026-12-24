"""Move a verified answer into an editable tenant draft only at its author's request."""

import json
from datetime import datetime, timedelta
from typing import ClassVar

from cryptography.fernet import InvalidToken
from fastapi import HTTPException
from sqlalchemy import DateTime, delete, select
from sqlalchemy.orm import Mapped, mapped_column

from app.common import check_scope, clock, customer, iso, now, repeat, require, token_hash, utc
from app.domain import validate_profile
from app.models import Draft
from app.saas import RegistryBase

from . import connections
from .center_ledger import Attempt, Catalog, Fiction, Invitation, serialize


class PendingReview(RegistryBase):
    """Short-lived encrypted handoff, separate from the aggregate cost ledger."""

    __tablename__ = "ai_pending_reviews"
    __table_args__: ClassVar = {"schema": "public"}
    attempt_id: Mapped[str] = mapped_column(primary_key=True)
    workspace: Mapped[str] = mapped_column(index=True)
    username: Mapped[str]
    account_id: Mapped[str]
    generation: Mapped[int]
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ciphertext: Mapped[str]


def sweep(db):
    db.execute(delete(PendingReview).where(PendingReview.expires <= now()))


def stage(db, attempt, grant, source, candidate):
    if attempt.task != "requirements" or not connections.storage_ready():
        return
    info = db.info
    data = {
        "purpose": "estatepilot.requirement-review.v1",
        "attempt": attempt.id,
        "workspace": attempt.workspace,
        "username": attempt.username,
        "account": info["account_id"],
        "grant": grant.generation,
        "source_hash": token_hash(source),
        "candidate": candidate,
    }
    db.add(
        PendingReview(
            attempt_id=attempt.id,
            workspace=attempt.workspace,
            username=attempt.username,
            account_id=info["account_id"],
            generation=grant.generation,
            expires=min(now() + timedelta(hours=24), utc(grant.expires)),
            ciphertext=connections.vault().encrypt(json.dumps(data, ensure_ascii=False).encode()).decode(),
        )
    )


def available(db, policy):
    info = db.info
    if info["platform"] or not policy or not connections.storage_ready():
        return []
    key = policy.routes.get("requirements")
    grant = db.get(Invitation, (info["tenant"], info["principal"]))
    if (
        not grant
        or grant.revoked
        or utc(grant.expires) <= now()
        or "requirements" not in grant.tasks
        or not key
        or key not in policy.available
    ):
        return []
    # Fetch metadata only. No unreviewed text or model output in the overview.
    rows = db.execute(
        select(
            Attempt.id,
            Attempt.case_id,
            Attempt.revision,
            Attempt.model_key,
            Attempt.started,
            Attempt.task,
            PendingReview.expires,
        )
        .join(PendingReview, PendingReview.attempt_id == Attempt.id)
        .join(Catalog, Attempt.model_key == Catalog.key)
        .outerjoin(Fiction, Attempt.case_id == Fiction.key)
        .where(
            PendingReview.workspace == info["tenant"],
            PendingReview.username == info["principal"],
            PendingReview.account_id == info["account_id"],
            PendingReview.generation == grant.generation,
            PendingReview.expires > now(),
            Attempt.status == "candidate",
            Attempt.task == "requirements",
            Attempt.model_key == key,
            Attempt.workspace == info["tenant"],
            Attempt.username == info["principal"],
            Catalog.enabled.is_(True),
            Catalog.revised == Attempt.price_at,
            (Fiction.key.is_(None))
            | ((Fiction.state == "approved") & (Fiction.revision == Attempt.revision)),
        )
        .order_by(Attempt.started.desc())
        .limit(50)
    )
    return [
        {
            "attempt_id": row.id,
            "case_id": row.case_id,
            "revision": row.revision,
            "task": row.task,
            "model": row.model_key,
            "started": iso(row.started),
            "expires": iso(row.expires),
        }
        for row in rows
    ]


def _read(row, source):
    try:
        raw = json.loads(connections.vault().decrypt(row.ciphertext.encode()))
        candidate = raw.pop("candidate")
    except (InvalidToken, ValueError, KeyError, AttributeError, TypeError):
        raise HTTPException(409, "无法恢复本次结果，请核对服务端密钥配置。") from None
    require(
        raw
        == {
            "purpose": "estatepilot.requirement-review.v1",
            "attempt": row.attempt_id,
            "workspace": row.workspace,
            "username": row.username,
            "account": row.account_id,
            "grant": row.generation,
            "source_hash": token_hash(source),
        },
        "原始案例或授权已变化，不能转入。",
        409,
    )
    return candidate


def merge_candidate(base, candidate):
    # Model defaults have no authority over an existing record. Apply only quoted changes.
    evidence = dict(candidate["evidence"])
    changes = {field: candidate["profile"][field] for field in evidence}
    uncertain = list(candidate["unverified"])
    questions = list(candidate["questions"])
    # The model did not see this customer's confirmed prices. A new price can
    # conflict with the other, unchanged price even if its own quote is correct.
    target = changes.get("target", base.get("target"))
    cap = changes.get("max_rent", base.get("max_rent"))
    if (
        target
        and cap
        and target > cap
        and any(key in changes and changes[key] != base.get(key) for key in ("target", "max_rent"))
    ):
        uncertain.extend(("target", "max_rent"))
        if "max_rent" in changes and "exception" in changes:
            uncertain.append("exception")
            del changes["exception"]
            del evidence["exception"]
        for key in ("target", "max_rent"):
            changes.pop(key, None)
            evidence.pop(key, None)
        questions.append("新建议与原档案合并后，目标租金高于通常上限。已保留原价，请重新确认两项金额。")
    if (
        "rooms" in changes
        and "rooms_required" not in changes
        and base.get("rooms_required")
        and changes["rooms"] != base.get("rooms")
    ):
        uncertain.append("rooms_required")
        questions.append("新户型与原来的硬性要求不同，请确认是否仍然只接受该户型。")
    if (
        "max_rent" in changes
        and base.get("exception")
        and "exception" not in changes
        and changes["max_rent"] != base.get("max_rent")
    ):
        uncertain.append("exception")
        questions.append("通常预算发生变化，请重新确认原来的步行加价条件。")
    try:
        profile = validate_profile({**base, **changes})
    except ValueError:
        # An incompatible existing condition requires an explicit human decision.
        raise HTTPException(409, "建议与原档案的预算例外或宠物要求冲突，请先核对原档案。") from None
    return {
        **candidate,
        "profile": profile,
        "evidence": evidence,
        "questions": questions,
        "unverified": list(dict.fromkeys(uncertain)),
    }


def import_review(db, user, body, retry_key):
    from app.saas import PortalSession

    from .center import Run, request_policy, session_guard

    info = db.info
    require(info["cfg"].env == "saas", "仅企业试点提供模型草稿。", 404)
    # The business transaction already holds the workspace write lock.
    context = db.get(PortalSession, info["session_id"]).context
    serialize(db)
    session_guard(db, context)
    check_scope(user.id == info["account_id"] and user.role == "agent")
    aid = body.attempt_id
    attempt = db.get(Attempt, aid)
    check_scope(attempt and attempt.workspace == info["tenant"] and attempt.username == info["principal"])
    require(
        attempt.task == "requirements" and attempt.pool == "trial" and attempt.status == "candidate",
        "这条回执没有可转入的需求草稿。",
        409,
    )
    # One receipt can create at most one draft, even with two different browser retry keys.
    did = "DL-" + token_hash(aid)[:24]
    repeat(db, retry_key, user, "model-draft", body.model_dump(), did)
    existing = db.get(Draft, did)
    if existing:
        check_scope(existing.user_id == user.id)
        require(
            existing.status == "open" and existing.customer_id == body.customer_id,
            "该结果已经处理或绑定其他客户，请查看原草稿或回执。",
            409,
        )
        if existing.customer_id:
            customer(db, user, existing.customer_id)
        return existing

    row = db.get(PendingReview, aid, with_for_update=True)
    require(row and utc(row.expires) > now(), "结果已过期或未保留，请重新核对。", 409)
    check_scope(
        row.account_id == user.id and row.workspace == info["tenant"] and row.username == info["principal"]
    )
    spec = Run(case_id=attempt.case_id, revision=attempt.revision, task=attempt.task)
    grant, source, policy, model = request_policy(db, spec)
    check_scope(grant.generation == row.generation and model.key in policy.available)
    require(
        model.key == attempt.model_key
        and model.version == attempt.version
        and model.revised == attempt.price_at,
        "模型配置已变化，不能转入旧结果。",
        409,
    )
    c = customer(db, user, body.customer_id) if body.customer_id else None
    base = validate_profile(c.profile if c else {})
    content = merge_candidate(base, _read(row, source))
    origin = {
        "attempt_id": aid,
        "model": attempt.model_key,
        "version": attempt.version,
        "prompt": attempt.prompt,
        "case_id": attempt.case_id,
        "revision": attempt.revision,
        "elapsed_ms": attempt.elapsed_ms,
    }
    content["origin"] = origin
    draft = Draft(
        id=did,
        user_id=user.id,
        mode="live",
        customer_id=c.id if c else None,
        version=c.version if c else 0,
        source=source,
        initial={**content, "base_profile": base},
        current=content,
        duration_ms=attempt.elapsed_ms or 0,
        created_at=clock(db),
    )
    db.add(draft)
    db.delete(row)
    db.flush()
    return draft
