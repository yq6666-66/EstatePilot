"""Offline projection of reviewed customer turns. Never opens labels or a database."""

import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import center, compatible
from .center_ledger import INPUT_LIMIT, OUTPUT_LIMIT, POOLS, PROMPT_VERSION, RequestSpec, amount

MODEL = "deepseek-flash"
VERSION = "DeepSeek-V4.1-Flash-1214"
MODEL_KEY = "deepseek/" + MODEL
BASE_URL = "https://api.deepseek.com"
INPUT_RATE, OUTPUT_RATE = 2000, 8000  # frozen platform units, not a quote of current prices
UPPER = INPUT_RATE * INPUT_LIMIT + OUTPUT_RATE * OUTPUT_LIMIT
TASK = "requirements"
GROUPS = {"完整明确", "信息缺失", "模糊偏好", "多轮更正", "否定或冲突"}
ID = r"^[A-Za-z0-9_-]{1,64}$"
DIGEST = r"^[a-f0-9]{64}$"
PRIVATE = Path(__file__).resolve().parents[3] / ".private"


def _body(source: str) -> bytes:
    spec = RequestSpec(MODEL, VERSION, TASK, source)
    return compatible._payload(urlsplit(BASE_URL).hostname, spec)


def contract() -> dict:
    return {
        "protocol": "requirements-customer-v1",
        "model_key": MODEL_KEY,
        "version": VERSION,
        "base_url": BASE_URL,
        "prompt": PROMPT_VERSION,
        "template_sha256": sha256(_body("")).hexdigest(),
        "input_rate": INPUT_RATE,
        "output_rate": OUTPUT_RATE,
    }


def _object(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("重复键。")
    return result


def parse(raw):
    return json.loads(raw, object_pairs_hook=_object)


def private_directory(directory: Path) -> Path:
    resolved = directory.resolve(strict=True)
    if resolved.parent != PRIVATE or not resolved.is_dir():
        raise ValueError("只允许仓库 .private 下的独立目录。")
    return resolved


def read_private(directory: Path, name: str) -> bytes:
    file = directory / name
    if file.is_symlink() or not file.is_file() or file.stat().st_nlink != 1:
        raise ValueError("需要独立的本机文件。")
    return file.read_bytes()


@dataclass(frozen=True)
class Question:
    id: str
    source: str = field(repr=False)

    @property
    def fingerprint(self) -> str:
        clean = unicodedata.normalize("NFKC", self.source).casefold()
        return sha256(re.sub(r"[\W_]+", "", clean).encode()).hexdigest()


def _project(row: dict) -> Question:
    if (
        not isinstance(row, dict)
        or row.keys() != {"id", "base_date", "timezone", "existing_profile", "turns"}
        or not re.fullmatch(ID, row["id"])
        or not isinstance(row["existing_profile"], dict)
        or not isinstance(row["timezone"], str)
        or not row["timezone"].strip()
        or not isinstance(row["turns"], list)
    ):
        raise ValueError()
    date.fromisoformat(row["base_date"])
    previous = date.min
    seen, lines = set(), []
    for index, turn in enumerate(row["turns"], 1):
        if (
            turn.keys() != {"turn", "date", "speaker", "fragments"}
            or type(turn["turn"]) is not int
            or turn["turn"] != index
            or turn["speaker"] not in {"客户", "经纪人"}
            or not isinstance(turn["fragments"], list)
            or not turn["fragments"]
        ):
            raise ValueError()
        current = date.fromisoformat(turn["date"])
        if current < previous:
            raise ValueError()
        previous = current
        parts = []
        for part in turn["fragments"]:
            if (
                part.keys() != {"id", "text"}
                or not isinstance(part["id"], str)
                or not part["id"].strip()
                or part["id"] in seen
                or not isinstance(part["text"], str)
                or not part["text"].strip()
            ):
                raise ValueError()
            seen.add(part["id"])
            parts.append(part["text"])
        if turn["speaker"] == "客户":
            lines.append("".join(parts))
    source = "\n".join(lines)
    if not 4 <= len(source.strip()) <= 2000 or not re.search(r"[^\W_]", source):
        raise ValueError()
    center.safe_text(source)
    _body(source)  # same full-body input bound as the business adapter, no DNS
    return Question(row["id"], source)


def inspect_cases(directory: Path) -> tuple[dict, tuple[Question, ...]]:
    raw = read_private(directory, "cases.jsonl")
    lines = raw.decode("utf-8-sig").splitlines()
    ids, texts, questions = set(), set(), []
    invalid = duplicate_ids = duplicate_texts = with_profile = with_agent = 0
    projected = sha256()
    for line in lines:
        try:
            row = parse(line)
            item = _project(row)
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
            invalid += 1
            continue
        duplicate_ids += item.id in ids
        duplicate_texts += item.fingerprint in texts
        ids.add(item.id)
        texts.add(item.fingerprint)
        with_profile += bool(row["existing_profile"])
        with_agent += any(t["speaker"] == "经纪人" for t in row["turns"])
        projected.update((json.dumps([item.id, item.source], ensure_ascii=False) + "\n").encode())
        questions.append(item)
    summary = {
        "planned": len(lines),
        "missing_or_invalid": invalid,
        "duplicate_ids": duplicate_ids,
        "duplicate_texts": duplicate_texts,
        "existing_profiles_omitted": with_profile,
        "cases_with_agent_turns_omitted": with_agent,
        "cases_sha256": sha256(raw).hexdigest(),
        "projection_sha256": projected.hexdigest(),
        "per_call_max_cny": amount(UPPER),
        "batch_max_cny": amount(UPPER * len(lines)),
        "structurally_valid": bool(lines) and not (invalid or duplicate_ids or duplicate_texts),
    }
    return summary, tuple(questions)


class Freeze(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", hide_input_in_errors=True)

    batch: str = Field(pattern=ID)
    planned: int = Field(ge=100)
    max_cost_fen: int | None = Field(default=None, ge=1, le=600)
    group_counts: dict[str, int]
    cases_sha256: str = Field(pattern=DIGEST)
    projection_sha256: str = Field(pattern=DIGEST)
    rubric_sha256: str = Field(pattern=DIGEST)
    contract: dict
    annotator: str = Field(pattern=ID)
    reviewer: str = Field(pattern=ID)
    synthetic: bool
    independently_reviewed: bool
    adjudicated: bool
    leakage_checked: bool
    projection_approved: bool
    pricing_verified: bool
    frozen: bool

    @model_validator(mode="after")
    def approved(self):
        if (
            self.annotator.casefold() == self.reviewer.casefold()
            or self.group_counts.keys() != GROUPS
            or min(self.group_counts.values()) < 20
            or sum(self.group_counts.values()) != self.planned
            or not all(
                (
                    self.synthetic,
                    self.independently_reviewed,
                    self.adjudicated,
                    self.leakage_checked,
                    self.projection_approved,
                    self.pricing_verified,
                    self.frozen,
                )
            )
            or self.contract != contract()
            or self.planned * UPPER > POOLS["evaluation"]
        ):
            raise ValueError("双审、冻结、版本或费用条件不满足。")
        return self


def check_freeze(directory: Path, summary: dict) -> tuple[Freeze, str]:
    raw = read_private(directory, "manifest.json")
    try:
        manifest = Freeze.model_validate(parse(raw))
    except (ValidationError, ValueError, RecursionError):
        raise ValueError("冻结清单无效。") from None
    if not summary["structurally_valid"] or any(
        getattr(manifest, key) != summary[key] for key in ("planned", "cases_sha256", "projection_sha256")
    ):
        raise ValueError("冻结题目或投影不符。")
    return manifest, sha256(raw).hexdigest()
