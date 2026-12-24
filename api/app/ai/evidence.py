"""Conservative post-processing for externally produced requirement candidates."""

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.domain import validate_profile
from app.domain.profile import BudgetException

from .privacy import guard_text

_AMOUNT = r"[0-9零一二三四五六七八九十百千万两]+"


class Candidate(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    changes: dict
    evidence: dict[str, str]
    questions: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(max_length=2)


def _has_number(source: str, amount: int, unit: str = "") -> bool:
    """Match a whole numeral in its unit, never a digit inside another amount."""
    forms = {str(amount)}
    if 0 <= amount <= 9999:
        word = ""
        for index, digit in enumerate(f"{amount:04d}"):
            if digit == "0":
                if word and not word.endswith("零"):
                    word += "零"
                continue
            word += "零一二三四五六七八九"[int(digit)] + ("千", "百", "十", "")[index]
        word = word.rstrip("零")
        if word.startswith("一十"):
            word = word[1:]
        forms.add(word or "零")
    numeral = r"[0-9零一二三四五六七八九十百千万]+"
    for token in re.finditer(numeral, source.replace("两", "二")):
        if token[0] in forms and re.match(unit, source[token.end() :].lstrip()):
            return True
    return False


def _explicit_rent_ceiling(source: str, quote: str, value: int) -> bool:
    """A short quote may have dropped the subject, a condition or a negation."""
    cap = re.search(rf"不(?:能|要)超过\s*({_AMOUNT})\s*(?:元|块)", quote)
    if not cap or not _has_number(cap[1], value) or source.count(quote) != 1:
        return False
    offset = source.index(quote)
    before = re.split(r"[。！？；;\n]", source[: offset + cap.start()])[-1]
    after = source[offset + cap.end() :]
    if re.search(r"如果|若|只要|除非|的话|仅当|前提|条件|步行|例外|并非|不是|没说", before):
        return False
    # Bind the ceiling to rent or to the immediately preceding monthly target.
    subject = rf"(?:月租金?|房租|租金|租房预算|目标每月\s*{_AMOUNT}\s*元\s*[,，])"
    return bool(
        re.search(rf"(?:^|[,，])\s*{subject}\s*$", before) and re.match(r"\s*(?:[,，。！；;]|$)", after)
    )


def _supported(field: str, value, quote: str, source: str) -> bool:
    if field in {"target", "max_rent"} and re.search(r"押金|补贴|服务费|车位|[0-9][.，,][0-9]", quote):
        return False
    if field == "target":
        return _has_number(quote, value) and any(word in quote for word in ("左右", "目标", "约"))
    if field == "max_rent":
        if "左右" in quote or any(word in quote for word in ("如果", "步行", "例外")):
            return False
        if "不能超过" in quote or "不要超过" in quote:
            return _explicit_rent_ceiling(source, quote, value)
        return _has_number(quote, value) and any(word in quote for word in ("最多", "上限", "不超", "最高"))
    if field == "rooms":
        return _has_number(quote, value, r"(?:居|室|房)")
    if field == "rooms_required":
        return value is True and any(word in quote for word in ("只要", "只看", "必须", "只接受"))
    if field == "commute":
        return _has_number(quote, value, "分钟") and "通勤" in quote
    if field == "cat":
        if "猫" not in quote:
            return False
        if value is False:
            return any(word in quote for word in ("不带猫", "猫不来", "猫不随住"))
        return "不" not in quote and any(word in quote for word in ("随住", "跟我住", "一起住", "带猫入住"))
    if field == "cat_count":
        return "猫" in quote and _has_number(quote, value, "只")
    if field == "metro":
        return (
            value is True
            and "地铁" in quote
            and "不" not in quote
            and any(word in quote for word in ("近", "旁", "附近", "沿线"))
        )
    if field == "exception":
        return (
            value["destination"] in quote
            and "步行" in quote
            and _has_number(quote, value["minutes"], "分钟")
            and _has_number(quote, value["max_rent"], r"(?:元|块|$)")
            and any(word in quote for word in ("不超过", "以内", "以下"))
        )
    if field == "viewing" and any(word in quote for word in ("待定", "可能", "再定", "再确认")):
        return "待定" in value and not re.search(r"[0-9]+[:点时]", value)
    return isinstance(value, str) and bool(value) and value in quote


def _budget_gaps(source: str, profile: dict) -> list[str]:
    """Flag possible omissions for review. Never create a value or a quote."""
    gaps = []
    if (
        profile["max_rent"]
        and not profile["target"]
        and re.search(rf"(?:月租|租金|预算)[约为是\s]*{_AMOUNT}\s*元?\s*左右", source)
    ):
        gaps.append("target")
    if not profile["exception"] and re.search(
        rf"步行[^。！？\n]{{0,40}}{_AMOUNT}\s*分钟[^。！？\n]{{0,24}}{_AMOUNT}\s*(?:元|块)", source
    ):
        gaps.append("exception")
    return gaps


def review_candidate(raw: str, source: str, current: dict) -> dict:
    try:
        candidate = Candidate.model_validate_json(raw)
    except ValidationError:
        raise ValueError("候选格式无效。") from None
    # Validate decoded strings too, including escaped Unicode and digits.
    guard_text(candidate.model_dump_json())
    if set(candidate.changes) != set(candidate.evidence):
        raise ValueError("候选项与引用未一一对应。")
    proposed = {**current, **candidate.changes}
    # Check the exception's schema even when its missing base rent prevents adoption.
    if proposed.get("max_rent") is None and candidate.changes.get("exception") is not None:
        try:
            BudgetException.model_validate(proposed.pop("exception"))
        except ValidationError:
            raise ValueError("候选格式无效。") from None
    validated = validate_profile(proposed)
    changes, evidence, uncertain = {}, {}, []
    for key in candidate.changes:
        value = validated[key]
        quote = candidate.evidence[key]
        if (
            value is None
            or not quote.strip()
            or quote not in source
            or not _supported(key, value, quote, source)
        ):
            uncertain.append(key)
            continue
        changes[key] = value
        evidence[key] = quote
    if "rooms_required" in changes and (
        "rooms" not in changes
        or not _supported("rooms", changes["rooms"], evidence["rooms_required"], source)
    ):
        uncertain.append("rooms_required")
        del changes["rooms_required"]
        del evidence["rooms_required"]
    if "exception" in changes and "max_rent" in uncertain:
        uncertain.append("exception")
        del changes["exception"]
        del evidence["exception"]
    profile = validate_profile({**current, **changes})
    uncertain.extend(key for key in _budget_gaps(source, profile) if key not in uncertain)
    return {
        "profile": profile,
        "evidence": evidence,
        "unverified": uncertain,
        "questions": candidate.questions,
        "mode": "live",
    }
