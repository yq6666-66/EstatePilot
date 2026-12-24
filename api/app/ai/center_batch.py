"""Server-only bridge from an isolated evaluation worker to the platform ledger.

The worker supplies a service-side Engine and opaque batch reference. Never pass
an answer, source, participant ID, API key or text fragment to the ledger.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

from fastapi import HTTPException
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.common import token_hash

from .center_ledger import (
    DEADLINE,
    INPUT_LIMIT,
    OUTPUT_LIMIT,
    POOLS,
    UNIT,
    VENDORS,
    Attempt,
    Catalog,
    reserve,
    serialize,
    settle,
)

if TYPE_CHECKING:
    from .provider import ProviderConfig


@dataclass(frozen=True)
class ReviewedEndpoint:
    """Exact deployment and verified worst-case CNY rates, including billed reasoning.

    input_bound receives the full serialized request and must count provider
    framing, tool schemas, history, and any hidden overhead. Return None if
    the deployment cannot guarantee a hard upper bound on the billed input.
    """

    vendor: str
    model: str
    version: str
    endpoint: str
    input_rate: int
    output_rate: int
    input_bound: Callable[[bytes], int | None] = field(repr=False)
    output_field: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"


# There is deliberately no approved network target in this release. Only a
# trusted deployment can register an audited endpoint and its token counter.
REVIEWED_ENDPOINTS: tuple[ReviewedEndpoint, ...] = ()


@dataclass(frozen=True)
class SharedBatchLedger:
    engine: Engine = field(repr=False)
    batch_id: str = field(repr=False)
    vendor: str
    version: str
    pool: Literal["evaluation", "integration"] = "evaluation"

    @property
    def workspace(self) -> str:
        return self.pool + "_" + token_hash(self.batch_id)

    def verified(self, cfg: "ProviderConfig") -> ReviewedEndpoint:
        if (
            self.engine.dialect.name != "postgresql"
            or self.pool not in ("evaluation", "integration")
            or self.vendor not in VENDORS
            or not self.batch_id.strip()
            or cfg.currency != "CNY"
            or cfg.batch_cost_limit * UNIT > POOLS[self.pool]
        ):
            raise ValueError("评估账本、用途或人民币预算未核定。")
        for profile in REVIEWED_ENDPOINTS:
            if (
                profile.vendor == self.vendor
                and profile.version == self.version
                and profile.model == cfg.model
                and profile.endpoint == cfg.endpoint
                and profile.output_field in ("max_tokens", "max_completion_tokens")
                and type(profile.input_rate) is int
                and profile.input_rate > 0
                and type(profile.output_rate) is int
                and profile.output_rate > 0
                and callable(profile.input_bound)
            ):
                upper = INPUT_LIMIT * profile.input_rate + OUTPUT_LIMIT * profile.output_rate
                if upper > cfg.per_call_ceiling * UNIT:
                    raise ValueError("单次最高费用超过批次核准上限。")
                return profile
        raise ValueError("服务地址、模型版本、计价或用量上界尚未核准。")

    def claim(
        self, cfg: "ProviderConfig", payload: dict, turn: str, ordinal: int, prompt_version: str
    ) -> tuple[str, Decimal]:
        target = self.verified(cfg)
        payload[target.output_field] = OUTPUT_LIMIT
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
        try:
            size = target.input_bound(raw)
        except (TypeError, ValueError, ArithmeticError, OSError, RuntimeError):
            raise ValueError("本次完整请求的计费上界无法核实。") from None
        if type(size) is not int or not 0 < size <= INPUT_LIMIT:
            raise ValueError("本次完整请求的计费上界无法核实。")
        model_key = f"{self.vendor}/{cfg.model}"
        case = token_hash(json.dumps([self.workspace, turn]))
        request_id = token_hash(json.dumps([case, model_key, self.version, ordinal]))
        with Session(self.engine) as db, db.begin():
            serialize(db)
            model = db.get(Catalog, model_key)
            if not (
                model
                and model.enabled
                and model.version == self.version
                and model.vendor == self.vendor
                and model.model == cfg.model
                and model.input_rate == target.input_rate
                and model.output_rate == target.output_rate
            ):
                raise ValueError("平台模型已停用或价卡与已审核版本不符。")
            if db.scalar(
                select(Attempt.id).where(
                    Attempt.workspace == self.workspace, Attempt.request_id == request_id
                )
            ):
                raise ValueError("该批次的题目已启动，请核查原回执。")
            entry = Attempt(
                workspace=self.workspace,
                username="evaluation-worker",
                request_id=request_id,
                pool=self.pool,
                task="requirements",
                case_id=case,
                revision=1,
                model_key=model_key,
                version=model.version,
                prompt=prompt_version,
                price_at=model.revised,
                input_rate=model.input_rate,
                output_rate=model.output_rate,
            )
            try:
                reserve(
                    db,
                    pool=self.pool,
                    entry=entry,
                    limit=int(cfg.batch_cost_limit * UNIT),
                    max_attempts=cfg.batch_limit,
                )
            except HTTPException as exc:
                raise ValueError(exc.detail) from None
            return entry.id, Decimal(entry.held) / UNIT

    def finish(self, event: dict) -> Decimal | None:
        """Settle the frozen price once. Never overwrite a late invoice's timeout."""
        with Session(self.engine) as db, db.begin():
            serialize(db)
            entry = db.get(Attempt, event["receipt_id"])
            if not entry or entry.workspace != self.workspace or entry.status != "reserved":
                raise ValueError("请求已处理或不属于本批次，请核对账单。")
            state = event["state"]
            if state == "started":
                state = "failed"
            entry.elapsed_ms = event["elapsed_ms"]
            entry.status = state
            try:
                settle(entry, event.get("prompt_tokens"), event.get("completion_tokens"))
            except HTTPException:
                if state in ("candidate", "tool_call", "invalid"):
                    entry.status = event["state"] = "unknown_usage"
                return None
            model = db.get(Catalog, entry.model_key)
            if (
                not model
                or not model.enabled
                or model.version != entry.version
                or model.revised != entry.price_at
            ):
                entry.status = event["state"] = "withheld"
            return Decimal(entry.charged) / UNIT

    @property
    def timeout(self):
        return DEADLINE
