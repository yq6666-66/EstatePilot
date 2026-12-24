"""Platform-managed, verified Chat Completions connections for fictional cases."""

import base64
import json
import os
import re
from time import monotonic
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select

from app.common import RetryKey, check_scope, now, require, token_hash, uid, utc
from app.saas import CenterDB, Identity, PortalSession

from . import compatible
from .center_ledger import (
    DEADLINE,
    POOLS,
    Attempt,
    Audit,
    Catalog,
    ModelConnection,
    RequestSpec,
    receipt,
    reserve,
    serialize,
    settle,
)
from .privacy import guard_text

router = APIRouter()
PROBE_SPACE = "platform-connection-check"


class Disconnect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_key: str = Field(min_length=1, max_length=144)
    confirmed: Literal[True]


class Connect(Disconnect):
    base_url: str = Field(min_length=1, max_length=512)
    api_key: SecretStr | None = Field(default=None, max_length=4096)


def storage_ready():
    return len(os.environ.get("EP_MODEL_MASTER_KEY", "")) >= 32


def vault():
    require(storage_ready(), "服务端尚未配置密钥存储，请联系部署管理员", 503)
    # Deployments supply a random secret independent of the operator's login password.
    key = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=b"estatepilot/model-connections/v1"
    ).derive(os.environ["EP_MODEL_MASTER_KEY"].encode())
    return Fernet(base64.urlsafe_b64encode(key))


def protect(model_key, url, revision, secret):
    payload = json.dumps([model_key, url, revision, secret]).encode()
    return vault().encrypt(payload).decode("ascii")


def recover(connection):
    try:
        key, url, revision, secret = json.loads(vault().decrypt(connection.ciphertext.encode()))
        if (key, url, revision) == (connection.model_key, connection.base_url, connection.revision):
            return secret
    except (InvalidToken, ValueError, TypeError):
        pass
    raise HTTPException(409, "无法读取保存的凭据，请由平台管理员重新配置连接")


def usable(connection):
    if connection is None or not storage_ready():
        return False
    try:
        recover(connection)
        return True
    except HTTPException:
        return False


def prepare(url, secret, spec):
    try:
        return compatible.prepare(url, secret, spec)
    except ValueError as exc:
        # The transport only raises fixed, provider-independent messages here.
        raise HTTPException(422, str(exc)) from None
    except (OSError, RuntimeError):
        raise HTTPException(422, "无法解析模型地址，请核对域名和网络") from None


def platform_guard(db, context=None):
    check_scope(db.info["platform"])
    session = db.get(PortalSession, db.info["session_id"])
    person = db.get(Identity, db.info["principal"])
    check_scope(
        session
        and person
        and person.platform
        and session.username == person.username
        and utc(session.expires_at) > now()
        and (context is None or context == session.context)
    )
    return session.context


def previous(db, fingerprint, model_key):
    row = db.scalar(
        select(Attempt).where(
            Attempt.workspace == PROBE_SPACE,
            Attempt.username == db.info["principal"],
            Attempt.request_id == fingerprint,
        )
    )
    if not row:
        return None
    require(row.model_key == model_key, "操作编号已被使用", 409)
    return {
        "connected": row.status == "verified",
        "message": "已返回原测试回执，未重复发送。当前连接请以模型目录为准。",
        "receipt": receipt(row),
    }


def catalog(db, model_key, expected=None):
    model = db.get(Catalog, model_key)
    require(model, "模型尚未登记", 404)
    require(expected is None or model.revised == expected, "模型或连接已变更，请刷新后重试", 409)
    return model


def log(db, action, key):
    db.add(Audit(workspace="", actor=db.info["principal"], action=action, target=key))


@router.post("/connection")
def connect(body: Connect, db: CenterDB, key: RetryKey):
    context = platform_guard(db)
    fingerprint = token_hash(key)
    existing = previous(db, fingerprint, body.model_key)
    if existing:
        return existing
    model = catalog(db, body.model_key)
    guard_text(body.base_url)
    url = compatible.normalize_url(body.base_url.strip())
    secret = body.api_key.get_secret_value() if body.api_key else ""
    if not secret:
        old = db.get(ModelConnection, model.key)
        require(old and old.base_url == url, "首次接入或更换地址时请重新填写 API Key")
        secret = recover(old)
    require(re.fullmatch(r"[!-~]{8,4096}", secret), "API Key 格式不正确，请检查空格和长度")
    require(secret not in url, "服务地址不能包含 API Key")
    revision, revised = uid("MC"), model.revised
    encrypted = protect(model.key, url, revision, secret)
    spec = RequestSpec(model.model, model.version, "probe", "仅用于测试连接，请回复 OK。")
    db.commit()
    # Resolve and validate the destination outside the shared ledger lock.
    send = prepare(url, secret, spec)
    serialize(db)
    platform_guard(db, context)
    existing = previous(db, fingerprint, body.model_key)
    if existing:
        return existing
    model = catalog(db, body.model_key, revised)
    attempt = Attempt(
        workspace=PROBE_SPACE,
        username=db.info["principal"],
        request_id=fingerprint,
        pool="integration",
        task="probe",
        case_id="connection",
        revision=1,
        model_key=model.key,
        version=model.version,
        price_at=model.revised,
        input_rate=model.input_rate,
        output_rate=model.output_rate,
    )
    reserve(db, pool="integration", entry=attempt, limit=POOLS["integration"], max_attempts=1000)
    attempt_id = attempt.id
    db.commit()
    started = monotonic()
    reply = None
    status, message = "failed", "服务未返回有效回复，请核对地址和模型名称"
    try:
        reply = send()
        if monotonic() - started > DEADLINE:
            raise TimeoutError()
        if isinstance(reply.content, str) and reply.content.strip():
            status, message = "verified", "连接测试通过，已保存"
    except TimeoutError:
        status, message = "timeout", "连接超时，未保存新配置"
    except compatible.ProviderError as exc:
        message = str(exc)
    except (RuntimeError, OSError, TypeError, AttributeError, ValueError):
        message = "未能验证连接，请核对地址、密钥与模型标识"
    elapsed = int((monotonic() - started) * 1000)
    serialize(db)
    attempt = db.get(Attempt, attempt_id)
    if attempt.status != "reserved":
        return previous(db, fingerprint, body.model_key)
    if reply is not None:
        try:
            settle(attempt, reply.input_tokens, reply.output_tokens)
        except HTTPException:
            status, message = "unknown_usage", "服务未返回有效的 Token 用量，无法核对费用"
    attempt.status, attempt.elapsed_ms = status, elapsed
    try:
        platform_guard(db, context)
        model = catalog(db, body.model_key, revised)
    except HTTPException:
        attempt.status = "withheld"
        db.commit()
        raise HTTPException(409, "权限、模型或连接已变化，未保存测试结果") from None
    if status == "verified":
        db.merge(
            ModelConnection(
                model_key=model.key, base_url=url, ciphertext=encrypted, revision=revision, verified_at=now()
            )
        )
        # All in-flight requests bind to this revision, including a key-only rotation.
        model.revised = now()
        log(db, "验证并保存连接", model.key)
    else:
        log(db, "连接测试未通过", model.key)
        if attempt.held:
            message += "。费用待核，已保留预留金额"
    return {"connected": status == "verified", "message": message, "receipt": receipt(attempt)}


@router.post("/disconnect")
def disconnect(body: Disconnect, db: CenterDB):
    platform_guard(db)
    serialize(db)
    platform_guard(db)
    model = catalog(db, body.model_key)
    old = db.get(ModelConnection, model.key)
    if old:
        db.delete(old)
    model.revised = now()
    log(db, "断开模型连接", model.key)
    return {"connected": False}
