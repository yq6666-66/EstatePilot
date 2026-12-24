"""Platform model ledger. Amounts use integer billionths of a yuan.

Only the caller's server-side case snapshot reaches an adapter. No registered
adapter means no network request, no reservation and no synthetic usage.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import ClassVar, Protocol

from sqlalchemy import JSON, BigInteger, DateTime, UniqueConstraint, func, select, text, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.common import iso, now, require, uid
from app.saas import RegistryBase

UNIT = 1_000_000_000
TOTAL = 10 * UNIT
POOLS = {"trial": 3 * UNIT, "evaluation": 6 * UNIT, "integration": UNIT}
TASKS = {
    "requirements": "客户需求提取",
    "advisor": "房源推荐说明",
    "viewing": "带看记录",
    "follow_up": "跟进草稿",
    "handover": "交接摘要",
}
VENDORS = {
    "bailian": "阿里云百炼",
    "deepseek": "DeepSeek",
    "openai": "OpenAI",
    "compatible": "其他兼容服务",
}
INPUT_LIMIT = 8192
OUTPUT_LIMIT = 1024
DEADLINE = 25
PROMPT_VERSION = "case-review-5"


class Catalog(RegistryBase):
    __tablename__ = "ai_catalog"
    __table_args__: ClassVar = {"schema": "public"}
    key: Mapped[str] = mapped_column(primary_key=True)
    vendor: Mapped[str]
    model: Mapped[str]
    version: Mapped[str]
    enabled: Mapped[bool]
    input_rate: Mapped[int]  # yuan per million × 1000 = billionths per token
    output_rate: Mapped[int]
    revised: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class ModelConnection(RegistryBase):
    """Only verified endpoints. Keep secrets out of the catalogue and all receipts."""

    __tablename__ = "ai_model_connections"
    __table_args__: ClassVar = {"schema": "public"}
    model_key: Mapped[str] = mapped_column(primary_key=True)
    base_url: Mapped[str]
    ciphertext: Mapped[str]
    revision: Mapped[str]
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Policy(RegistryBase):
    __tablename__ = "ai_policies"
    __table_args__: ClassVar = {"schema": "public"}
    workspace: Mapped[str] = mapped_column(primary_key=True)
    available: Mapped[list] = mapped_column(JSON)
    routes: Mapped[dict] = mapped_column(JSON)
    ceiling: Mapped[int] = mapped_column(BigInteger)
    budget: Mapped[int] = mapped_column(BigInteger)


class Invitation(RegistryBase):
    __tablename__ = "ai_invitations"
    __table_args__: ClassVar = {"schema": "public"}
    workspace: Mapped[str] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(primary_key=True)
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(default=False)
    generation: Mapped[int] = mapped_column(default=1)
    attempts: Mapped[int]
    tasks: Mapped[list] = mapped_column(JSON)


class Fiction(RegistryBase):
    __tablename__ = "ai_fiction"
    __table_args__: ClassVar = {"schema": "public"}
    key: Mapped[str] = mapped_column(primary_key=True)
    workspace: Mapped[str] = mapped_column(index=True)
    username: Mapped[str]
    task: Mapped[str] = mapped_column(default="requirements", server_default="requirements")
    revision: Mapped[int]
    state: Mapped[str]
    source: Mapped[str]
    submitted: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Audit(RegistryBase):
    """Only configuration identifiers and review decisions. No case bodies or secrets."""

    __tablename__ = "ai_config_audit"
    __table_args__: ClassVar = {"schema": "public"}
    id: Mapped[str] = mapped_column(primary_key=True, default=lambda: uid("MA"))
    workspace: Mapped[str] = mapped_column(index=True)
    actor: Mapped[str]
    action: Mapped[str]
    target: Mapped[str]
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Attempt(RegistryBase):
    __tablename__ = "ai_attempts"
    __table_args__ = (
        UniqueConstraint("workspace", "username", "request_id"),
        {"schema": "public"},
    )
    id: Mapped[str] = mapped_column(primary_key=True, default=lambda: uid("MR"))
    workspace: Mapped[str] = mapped_column(index=True)
    username: Mapped[str]
    request_id: Mapped[str]
    pool: Mapped[str]
    task: Mapped[str]
    case_id: Mapped[str]
    revision: Mapped[int]
    model_key: Mapped[str]
    version: Mapped[str]
    prompt: Mapped[str] = mapped_column(default=PROMPT_VERSION)
    price_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    input_rate: Mapped[int]
    output_rate: Mapped[int]
    started: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    status: Mapped[str] = mapped_column(default="reserved")
    held: Mapped[int] = mapped_column(BigInteger)
    charged: Mapped[int | None] = mapped_column(BigInteger)
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    elapsed_ms: Mapped[int | None]


@dataclass(frozen=True)
class RequestSpec:
    model: str
    version: str
    task: str
    source: str
    input_limit: int = INPUT_LIMIT
    output_limit: int = OUTPUT_LIMIT
    timeout_seconds: int = DEADLINE


@dataclass(frozen=True)
class Reply:
    content: str
    input_tokens: int
    output_tokens: int


class Adapter(Protocol):
    """One billed attempt, no retries. Reject unverifiable token caps before dispatch."""

    def __call__(self, spec: RequestSpec) -> Reply: ...


def serialize(db: Session):
    """Serialize policy mutations, reservations and settlements across processes.

    The PostgreSQL transaction lock is database-wide by design, not per tenant.
    The transaction must end before invoking a provider.
    """
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(28052419)"))
    else:
        # A no-row update obtains a write lock on the SQLite integration fixture.
        db.execute(update(Attempt).where(Attempt.id.is_(None)).values(held=0))
    db.expire_all()


def amount(value: int) -> str:
    return format(Decimal(value) / UNIT, "f")


def totals(db, *conditions):
    return db.execute(
        select(
            func.count(Attempt.id),
            func.coalesce(func.sum(Attempt.held), 0),
            func.coalesce(func.sum(Attempt.charged), 0),
        ).where(*conditions)
    ).one()


def usage(db, maximum, *conditions):
    count, held, spent = totals(db, *conditions)
    return {
        "attempts": count,
        "held": amount(held),
        "spent": amount(spent),
        "budget": amount(maximum),
        "available": amount(max(0, maximum - held - spent)),
    }


def reserve(db, *, pool: str, entry: Attempt, limit: int, max_attempts: int):
    """Under serialize(), reserve the upper bound in all scopes in one transaction."""
    require(pool in POOLS and entry.pool == pool, "费用用途无效")
    require(entry.input_rate > 0 and entry.output_rate > 0, "未核定费用上限", 409)
    upper = INPUT_LIMIT * entry.input_rate + OUTPUT_LIMIT * entry.output_rate
    mine = (Attempt.workspace == entry.workspace, Attempt.pool == pool)
    checks = [
        (TOTAL, ()),
        (POOLS[pool], (Attempt.pool == pool,)),
        (limit, mine),
    ]
    for maximum, filters in checks:
        _, held, spent = totals(db, *filters)
        require(held + spent + upper <= maximum, "额度不足，未发起调用", 409)
    count, _, _ = totals(db, *mine, Attempt.username == entry.username)
    require(count < max_attempts, "可用调用次数不足", 409)
    entry.held = upper
    db.add(entry)
    db.flush()


def settle(entry: Attempt, incoming: int, outgoing: int):
    """Reconcile once at the frozen tariff. An unknown charge never frees budget."""
    require(
        type(incoming) is int
        and 0 <= incoming <= INPUT_LIMIT
        and type(outgoing) is int
        and 0 <= outgoing <= OUTPUT_LIMIT,
        "用量数据异常，保留预留金额",
        409,
    )
    if entry.charged is not None:
        require(
            (incoming, outgoing) == (entry.input_tokens, entry.output_tokens),
            "本次费用已结算",
            409,
        )
        return
    entry.input_tokens = incoming
    entry.output_tokens = outgoing
    entry.charged = incoming * entry.input_rate + outgoing * entry.output_rate
    entry.held = 0


def receipt(entry):
    return {
        "id": entry.id,
        "task": entry.task,
        "model": entry.model_key,
        "version": entry.version,
        "case_id": entry.case_id,
        "revision": entry.revision,
        "status": entry.status,
        "started": iso(entry.started),
        "elapsed_ms": entry.elapsed_ms,
        "charged": amount(entry.charged) if entry.charged is not None else None,
        "held": amount(entry.held),
        "input_tokens": entry.input_tokens,
        "output_tokens": entry.output_tokens,
    }
