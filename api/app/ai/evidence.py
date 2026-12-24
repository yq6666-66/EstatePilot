"""Conservative post-processing for externally produced requirement candidates."""

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.domain import validate_profile
from app.domain.profile import BudgetException

from .privacy import guard_text
from .rent_evidence import supported_price

_AMOUNT = r"[0-9零一二三四五六七八九十百千万两]+"
_BREAK = r"[，,。！？；;、\n]"
_RENT = r"月租|房租|租金|预算|按月折算|每月"
_CAP = r"不(?:能|要|许|可)?超(?:过)?|不(?:能|要|得)?高于|最多|上限|最高|封顶"
_CONDITION = r"如果|只要|若|除非|的话|仅当|前提|条件|步行|例外|要是"
_NEGATED = r"并非|不是|没说|没要求|没打算|不考虑|不想|不用|不要|不要求|不需要|别给|不接受"
_ROOM = rf"{_AMOUNT}\s*(?:居|室|房)"
_HARD_ROOM = rf"(?:只要|只看|必须|只接受|只租|一定要)(?:是|住|租|看|要|找)*\s*{_ROOM}"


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


def _pending(source: str) -> set[str]:
    """A retraction matters even when the model omits the field entirely."""
    pending = set()
    unresolved = r"没(?:有)?(?:统一|谈拢|商量好|定)|未(?:统一|定)|待定|待确认|再商量|还要核对"
    if re.search(
        r"(?:户型|卧室|房间数|几居).{0,8}(?:不限|不限制|都行|没要求|无所谓)"
        r"|(?:不限|不再限|取消|撤销|不要求).{0,8}(?:户型|卧室|房间数|几居)"
        rf"|(?:不再|不用|取消|撤回).{{0,6}}(?:必须|只看|只租|要求).{{0,4}}{_ROOM}"
        rf"|{_ROOM}.{{0,30}}(?:没有?偏好|没谈拢|未统一)",
        source,
    ):
        pending.update(("rooms", "rooms_required"))
    if re.search(r"搬|入住|起租", source) and re.search(
        rf"(?:搬入|搬家|入住|起租|(?<!看房)日期|(?<!看房)时间|(?<!看房)安排)[^，,。\n]{{0,12}}"
        rf"(?:{unresolved}|不限|商量)",
        source,
    ):
        pending.add("move_in")
    if re.search(
        r"(?:上限|房补|补贴|预算|房租|租金|月租)[^，,。；\n]{0,10}(?:核对|没谈拢|不确定|待定|未统一|不限)"
        r"|(?:上限|房补|补贴|预算|房租|租金|月租)[\s\S]{0,25}(?:上限|房租|租金|预算)"
        r"[\s\S]{0,25}(?:核对|没谈拢|未统一|没商量好)",
        source,
    ):
        pending.update(("target", "max_rent"))
    if re.search(
        r"(?:加钱|加价|例外|放宽).{0,10}(?:取消|作废|撤回)|(?:取消|撤回).{0,10}(?:例外|加价)", source
    ):
        pending.add("exception")
    if re.search(r"通勤.{0,8}(?:不限|不设限)|不对通勤.{0,6}设限", source):
        pending.add("commute")
    if re.search(r"不(?:要求|需要|想住|在乎|排斥).{0,6}地铁", source):
        pending.add("metro")
    if re.search(r"(?:办公地点|工作地点|目的地|调去).{0,12}(?:没定|待定|讨论)", source):
        pending.add("destination")
    if re.search(r"(?:区域|哪个区|地段).{0,5}不限", source):
        pending.add("area")
    if re.search(r"不去了|取消看房|改约时间|别.{0,6}预约看房", source):
        pending.add("viewing")
    return pending


def _rent_supported(field: str, value: int, quote: str, source: str) -> bool:
    """Bind one quoted price to its own role, checking the unabridged clause."""
    quote = quote.strip("，,。！？；; \n")
    quote = re.sub(r"[,，]\s*再[多高]就?不行$", "", quote)
    if not quote or source.count(quote) != 1 or re.search(_BREAK, quote):
        return False
    start = source.index(quote)
    before = re.split(r"[。！？；;\n]", source[:start])[-1]
    after = source[start + len(quote) :]
    clause = re.split(_BREAK, before)[-1] + quote + re.split(_BREAK, after)[0]
    if (
        re.search(_CONDITION, before + quote)
        or re.search(
            r"押金|房补|补贴|服务费|停车|车位|物业|水电|合同|标价|通勤|每人|没说|不是|并非|[0-9][.，,][0-9]",
            clause,
        )
        or re.search(r"[0-9][,，][0-9]", before[-2:] + quote + after[:2])
        or re.match(r"[,，]\s*(?:如果|前提|条件是|但得|但要|需满足|还没定|还得核对)", after)
    ):
        return False
    # Neither truncated digits nor numbers expressed in other units are prices.
    amount = re.search(rf"({_AMOUNT})\s*(?:元|块)?\s*(左右|上下|封顶|以内|靠一靠)?[了吧]?\s*$", clause)
    if not amount or not _has_number(amount[1], value) or not _has_number(quote, value):
        return False
    prefix = clause[: amount.start()]
    if re.search(r"低于|少于|起步|至少|最低|不设|没有上限|不封顶|不想|不要求|不需要|[-.+~至]", prefix):
        return False
    if field == "target":
        return (
            not re.search(_CAP, clause)
            and bool(re.search(r"左右|上下|目标|理想|大概|大约|约|靠一靠", quote))
            and bool(re.search(_RENT, prefix) or ("目标" in prefix and re.search(_RENT, source[:start])))
            and not re.search(r"目标.{0,5}(?:改|重新|取消)", after)
        )
    if amount[2] in {"左右", "上下", "靠一靠"} or re.search(r"目标|大概|约", prefix):
        return False
    if re.search(r"重新定|(?:房租|上限|最高|预算|月租).{0,6}(?:改为|调整|改成|本身|取消)", after):
        return False
    if "可以到" in quote and re.match(r"\s*[,，]\s*再[多高]就?不行", after):
        return bool(re.search(_RENT, prefix))
    # A ceiling must modify this amount, not an earlier number in the same clause.
    if amount[2] != "封顶" and not re.search(rf"(?:{_CAP})(?:是|为|改为|定为|可以到)?\s*$", prefix):
        return False
    return bool(
        re.search(_CAP, quote)
        and (
            re.search(_RENT, prefix)
            or re.search(rf"(?:{_RENT}).{{0,15}}[,，]\s*$", before)
            or (
                not before.strip()
                and re.fullmatch(r"(?:最多|上限|最高|封顶)\s*", prefix)
                and re.search(r"元|块", clause)
            )
        )
    )


def _commute_supported(value: int, quote: str, clause: str, context: str) -> bool:
    # A mode-specific leg or a recreational trip cannot set the door-to-door commute.
    if re.search(
        r"(?:这|那|仅|其中|单独|的|一)一?段|接驳|换乘时间|仅算|只算|不算步行"
        r"|高速(?:公路)?(?:口|入口|出口)|收费站|度假|郊游|周末出游|自驾游",
        clause,
    ):
        return False
    if re.search(r"(?:到|去|至).{0,8}(?:公交站|地铁站?|车站)|配送|外卖|等车|往返|送达|排队|候车", clause):
        return False
    if re.search(r"如果|若是|例外|加价|才愿意|才接受|可以加|加到", context):
        return False
    travel = (
        r"通勤|单程|上下?班|到岗|路程|下班|赶到|到公司|路上|坐(?:公交|班车|地铁)到"
        r"|(?:走路|骑车|骑行|驾车|开车|打车|步行|骑电动车|骑自行车|骑单车|坐车|搭车|乘车)"
    )
    if not re.search(travel, context) or re.search(r"倒计时|等候|停留|休息|休闲|遛狗|锻炼|散步|运动", context):
        return False
    if not re.search(r"通勤|单程|上班|下班|到岗|到|去|至|从家|路上|班车|路程|骑行", context):
        return False
    durations = re.sub(r"超过几分钟(?:不影响|也行|没关系)", "", clause)
    if len(re.findall(r"分钟|小时|刻钟", durations)) != 1:
        return False
    if "一刻钟" in clause:
        return value == 15 and "一刻钟" in quote and not re.search(rf"{_AMOUNT}一刻钟", clause)
    if "半小时" in clause:
        return value == 30 and "半小时" in quote and not re.search(rf"{_AMOUNT}个?半小时", clause)
    return all(
        _has_number(text, value, "分钟")
        or (value % 60 == 0 and _has_number(text, value // 60, r"个?小时(?!半)"))
        for text in (quote, clause)
    )


def _supported(field: str, value, quote: str, source: str) -> bool:
    if not quote.strip() or quote not in source or field in _pending(source):
        return False
    if field in {"target", "max_rent"}:
        return _rent_supported(field, value, quote, source) or supported_price(field, value, quote, source)
    start = source.index(quote)
    after = source[start + len(quote) :]
    clause = re.split(_BREAK, source[:start])[-1] + quote + re.split(_BREAK, after)[0]
    if field in {"rooms", "rooms_required"}:
        # The profile has no representation for a range or a minimum number of rooms.
        if re.search(
            rf"(?:至少|起码|最少|不低于|不少于|最多|不超过).{{0,5}}{_ROOM}"
            rf"|{_ROOM}\s*(?:起步|以上|以下|及以上|(?:或|到|至|和|、)\s*{_ROOM})"
            rf"|{_AMOUNT}\s*(?:或|到|至|、)\s*{_ROOM}|{_ROOM}\s*{_ROOM}",
            clause,
        ):
            return False
        if re.search(r"也(?:成|行|可以|能接受|愿意)", clause) and re.search(
            rf"{_ROOM}.{{0,8}}(?:最好|首选|理想)|(?:优先|首选).{{0,8}}{_ROOM}", source[:start]
        ):
            return False
        if re.search(rf"{_NEGATED}|问.{{0,8}}价|帮朋友|仅供参考|不再|并不|不只", clause):
            return False
        if re.search(rf"(?:改成|改为|改看|换成).{{0,8}}{_ROOM}", after):
            return False
        if field == "rooms_required":
            return value is True and bool(re.search(_HARD_ROOM, quote))
        return _has_number(quote, value, r"(?:居|室|房)") and _has_number(clause, value, r"(?:居|室|房)")
    if field == "commute":
        # A short duration can refer back to the journey immediately before it.
        prefix = re.split(r"[。！？；;\n]", source[:start])[-1]
        context = (prefix + quote + re.split(_BREAK, after)[0]).strip()
        if not re.search(r"通勤|单程|上班|下班|路程|到岗", clause) and re.search(
            r"(?:公交站|地铁站|快递|送餐|排队|往返|等车)", context
        ):
            return False
        return not re.search(r"(?:通勤|单程).{0,8}(?:改|必须控制)", after) and _commute_supported(
            value, quote, clause, context
        )
    if field == "cat":
        if value is False:
            return not re.search(r"不是|并非|没说", clause) and bool(
                re.search(r"不带(?:任何)?(?:猫|宠物)|猫不来|猫不随住|没有?打算养猫", quote)
            )
        return (
            "猫" in quote
            and not re.search(r"不|没|可能|待定|还在问", clause)
            and not re.search(r"不带猫|猫不来|猫接走|猫不随住", after)
            and bool(re.search(r"随住|跟我住|一起住|一起搬|猫入住", quote))
        )
    if field == "cat_count":
        return (
            not re.search(r"只带.{0,4}只猫", after)
            and not re.search(r"不带|没说|并非|不是", clause)
            and all(_has_number(text, value, r"只\s*猫") for text in (quote, clause))
        )
    if field == "metro":
        return (
            value is True
            and "地铁" in quote
            and "不" not in clause
            and bool(re.search(r"近|旁|沿线|有地铁.{0,5}更好|地铁站?.{0,12}米最好", quote))
        )
    if field == "exception":
        return (
            value["destination"] in quote
            and "步行" in quote
            and _has_number(quote, value["minutes"], "分钟")
            and _has_number(quote, value["max_rent"], r"(?:元|块|[。！？；;]|$)")
            and any(word in quote for word in ("不超过", "以内", "以下"))
        )
    if field == "viewing" and any(word in quote for word in ("待定", "可能", "再定", "再确认")):
        return "待定" in value and not re.search(r"[0-9]+[:点时]", value)
    if not isinstance(value, str) or not value or value not in quote:
        return False
    if field in {"area", "transport", "destination", "viewing", "move_in"}:
        if field == "area" and re.search(r"上学|读书|工作|上班|就读", clause) and not re.search(
            r"租|找房|住在|想住|搬到", clause
        ):
            return False
        if re.search(_NEGATED, clause) or re.search(
            re.escape(value) + r".{0,5}(?:不用|不要|别给|不去)", after
        ):
            return False
        if field == "transport" and re.search(r"改坐|改乘|改开", after):
            return False
        if field == "destination" and re.search(r"改去.{0,10}上班", after):
            return False
        if field == "move_in" and re.search(r"(?:月|号|日).{0,6}(?:入住|搬入|起租)", after):
            return False
        if field == "viewing" and re.search(r"(?:改约|改到|确认).{0,12}看", after):
            return False
    return True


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
    # A detached flag cannot establish a hard requirement or invalidate other fields.
    if proposed.get("rooms") is None and proposed.get("rooms_required") is True:
        proposed.pop("rooms_required")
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
    hard_rooms = re.findall(_HARD_ROOM, evidence.get("rooms_required", ""))
    if "rooms_required" in changes and (
        "rooms" not in changes
        or len(hard_rooms) != 1
        or not _has_number(hard_rooms[0], changes["rooms"], r"(?:居|室|房)")
    ):
        uncertain.append("rooms_required")
        del changes["rooms_required"]
        del evidence["rooms_required"]
    if "exception" in changes and "max_rent" in uncertain:
        uncertain.append("exception")
        del changes["exception"]
        del evidence["exception"]
    if changes.get("target") and changes.get("max_rent") and changes["target"] > changes["max_rent"]:
        for key in ("target", "max_rent", "exception"):
            if key in changes:
                uncertain.append(key)
                del changes[key]
                del evidence[key]
    profile = validate_profile({**current, **changes})
    uncertain.extend(sorted(_pending(source).difference(uncertain)))
    uncertain.extend(key for key in _budget_gaps(source, profile) if key not in uncertain)
    return {
        "profile": profile,
        "evidence": evidence,
        "unverified": uncertain,
        "questions": candidate.questions,
        "mode": "live",
    }
