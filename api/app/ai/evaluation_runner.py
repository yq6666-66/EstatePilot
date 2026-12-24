"""Serial, server-only Flash evaluation. No HTTP route, test adapter or implicit retry."""

import json
import os
from collections import Counter
from decimal import Decimal
from pathlib import Path
from time import monotonic

from fastapi import HTTPException
from sqlalchemy import create_engine, or_, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.common import token_hash

from . import center, compatible, connections
from .center_ledger import (
    DEADLINE,
    PROMPT_VERSION,
    UNIT,
    Attempt,
    Catalog,
    ModelConnection,
    RequestSpec,
    receipt,
    reserve,
    serialize,
    settle,
)
from .evaluation_inputs import (
    BASE_URL,
    INPUT_RATE,
    MODEL,
    MODEL_KEY,
    OUTPUT_RATE,
    TASK,
    UPPER,
    VERSION,
    check_freeze,
    inspect_cases,
    private_directory,
)

POOL = "evaluation"
WORKER = "evaluation-worker"


class Blocked(Exception):
    """No dispatch or reservation for this question."""


def _authorized(digest: str):
    if (
        os.getenv("APP_ENV") != "evaluation"
        or os.getenv("AI_MODE") != "live"
        or os.getenv("EP_APPROVED_EVALUATION_SHA256") != digest
    ):
        raise Blocked("缺少独立评测环境或本次冻结摘要的收费授权。")


def _target(db, expected=None):
    model = db.get(Catalog, MODEL_KEY)
    connection = db.get(ModelConnection, MODEL_KEY)
    if not (
        model
        and model.enabled
        and model.vendor == "deepseek"
        and model.model == MODEL
        and model.version == VERSION
        and model.input_rate == INPUT_RATE
        and model.output_rate == OUTPUT_RATE
        and connection
        and connection.base_url == BASE_URL
        and connection.verified_at
        and connection.revision
    ):
        raise Blocked("模型、已验证连接或价卡不符合冻结要求。")
    revision = (model.revised, connection.revision)
    if expected and revision != expected:
        raise Blocked("模型或连接已变化。")
    return revision, connection


def _dispatch(send, source):
    start = monotonic()
    reply = candidate = None
    try:
        reply = send()
        if monotonic() - start > DEADLINE:
            raise TimeoutError()
        candidate = center.validate_candidate(TASK, reply.content, source)
        status = "candidate"
    except TimeoutError:
        status = "timeout"
    except ValueError:
        status = "invalid"
    except (RuntimeError, OSError, TypeError, AttributeError, HTTPException):
        status = "failed"
    return reply, candidate, status, int((monotonic() - start) * 1000)


def _one(engine, manifest, digest, revision, item):
    _authorized(digest)
    workspace = "evaluation_" + token_hash(manifest.batch)
    request = token_hash(json.dumps([workspace, item.id, MODEL_KEY, VERSION, 1]))
    spec = RequestSpec(MODEL, VERSION, TASK, item.source)
    try:
        with Session(engine) as db:
            _, connection = _target(db, revision)
            secret = connections.recover(connection)
        send = compatible.prepare(BASE_URL, secret, spec)
    except (ValueError, RuntimeError, HTTPException, OSError):
        raise Blocked("本次连接不可用。") from None

    with Session(engine) as db, db.begin():
        serialize(db)
        _authorized(digest)
        _target(db, revision)
        # Block the same approved turn and normalized text under another batch name.
        if db.scalar(
            select(Attempt.id).where(
                Attempt.pool == POOL,
                or_(Attempt.case_id == item.fingerprint, Attempt.request_id == request),
            )
        ):
            raise Blocked("已有评测回执，禁止重复启动。")
        entry = Attempt(
            workspace=workspace,
            username=WORKER,
            request_id=request,
            pool=POOL,
            task=TASK,
            case_id=item.fingerprint,
            revision=1,
            model_key=MODEL_KEY,
            version=VERSION,
            prompt=PROMPT_VERSION,
            price_at=revision[0],
            input_rate=INPUT_RATE,
            output_rate=OUTPUT_RATE,
        )
        batch_limit = manifest.planned * UPPER
        if manifest.max_cost_fen is not None:
            batch_limit = min(batch_limit, manifest.max_cost_fen * (UNIT // 100))
        try:
            reserve(
                db,
                pool=POOL,
                entry=entry,
                limit=batch_limit,
                max_attempts=manifest.planned,
            )
        except HTTPException:
            raise Blocked("共享额度或次数不足。") from None
        attempt_id = entry.id

    reply, candidate, status, elapsed = _dispatch(send, item.source)
    with Session(engine) as db, db.begin():
        serialize(db)
        entry = db.get(Attempt, attempt_id)
        if entry.status == "reserved":
            entry.elapsed_ms = elapsed
            if reply is not None:
                try:
                    settle(entry, reply.input_tokens, reply.output_tokens)
                except (HTTPException, AttributeError):
                    status = "unknown_usage"
            try:
                _authorized(digest)
                _target(db, revision)
            except Blocked:
                if status == "candidate":
                    status = "withheld"
            entry.status = status
        # A late response cannot replace a timeout already reconciled by the platform.
        result = {"state": "failed", "receipt": receipt(entry)}
        if entry.status == "candidate" and candidate is not None:
            result.update(state="first", candidate=candidate)
        elif entry.status == "timeout":
            result.update(state="timeout")
        return result


def run_frozen(directory: Path) -> dict:
    """Execute only a separately approved immutable batch. Never initialize the SaaS database."""
    directory = private_directory(directory)
    summary, questions = inspect_cases(directory)
    manifest, digest = check_freeze(directory, summary)
    _authorized(digest)
    url = make_url(os.environ["EP_EVALUATION_LEDGER_URL"])
    if url.drivername not in {"postgresql", "postgresql+psycopg"}:
        raise Blocked("评测只接受平台 PostgreSQL 费用账本。")
    engine = create_engine(
        url.set(drivername="postgresql+psycopg"),
        hide_parameters=True,
        connect_args={"connect_timeout": 8},
    )
    try:
        with Session(engine) as db:
            revision, _ = _target(db)
        counts = Counter()
        held, charged = Decimal(0), Decimal(0)
        settled = 0
        reason = None
        with (directory / "results.jsonl").open("x", encoding="utf-8") as stream:
            for item in questions:
                result = {"state": "not_started"}
                if not reason:
                    try:
                        result = _one(engine, manifest, digest, revision, item)
                    except Blocked as exc:
                        reason = str(exc)
                    else:
                        bill = result["receipt"]
                        held += Decimal(bill["held"])
                        if bill["charged"] is not None:
                            charged += Decimal(bill["charged"])
                            settled += 1
                        if bill["status"] not in {"candidate", "invalid"}:
                            reason = "请求失败、超时、未核用量或版本已变化。"
                counts[result["state"]] += 1
                row = {"id": item.id, "manifest_sha256": digest, **result}
                stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        return {
            "planned": manifest.planned,
            "states": dict(counts),
            "settled": settled,
            "settled_cny": format(charged, "f") if settled else None,
            "held_cny": format(held, "f"),
            "stop_reason": reason,
        }
    finally:
        engine.dispose()
