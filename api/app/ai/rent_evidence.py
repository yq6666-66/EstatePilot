"""Additional evidence for one monthly price or a pair of adjacent prices."""

import re

_MONTH = r"每个?月|按月(?:折?算后?)?|一个月"
_SUBJECT = rf"(?:{_MONTH})?(?:月租金?|房租|租金|租房预算|月预算)(?:{_MONTH})?|(?:{_MONTH})(?:预算)?"
_TARGET = r"目标价?|理想价?|希望|想要|最好|尽量|大约|大概|约"
_LIMIT = (
    r"(?:不(?:能|要|得|可|许)?|别)(?:超过?|高于|多于)|最多|最高|上限|封顶|顶多|至多"
    r"|最高能接受|最多能接受|最多能租到"
)
_DIGITS = "零一二三四五六七八九"
_NUMBER = r"[1-9][0-9]{2,6}|[一二三四五六七八九两]千(?:[一二三四五六七八九两]百?)?"
_PRICE = re.compile(
    rf"(?:我(?:们)?的?)?(?:通常|一般|正常(?:情况)?下?|平时|基础)?"
    rf"(?P<lead>{_TARGET}|{_LIMIT})?(?P<subject>{_SUBJECT})?"
    rf"(?:预算|通常|一般|正常|平时)?(?P<role>{_TARGET}|{_LIMIT})?"
    rf"(?:是|为|在|定在|控制在|可以到|能到|到|按)?"
    rf"(?P<number>{_NUMBER})(?:元|块钱?)?(?:/月)?"
    r"(?P<tail>左右|上下|附近|以内|以下|封顶|为上限)?[了吧]?"
)
_BREAK = r"[，,。！？!?；;、\n]"
_UNSAFE = (
    r"如果|只要|除非|条件|前提|仅当|步行|要是|的话|若|例外|放宽|才行|但得|但要"
    r"|押金|补贴|房补|水电|物业|车位|停车|服务费|中介费|合同|每人|合计|总价|分摊"
    r"|同事|朋友|室友|别人|房东|公司|对方|没说|不是|并非|不考虑|不接受|没定|待定|[?？]"
)


def _amount(token: str) -> int:
    if token.isascii():
        return int(token)
    # Both 两千八 and 二千八百 denote 2800. Reject other elisions in the grammar.
    high, low = token.replace("两", "二").rstrip("百").split("千")
    return _DIGITS.index(high) * 1000 + _DIGITS.index(low or "零") * 100


def _role(price: re.Match) -> str | None:
    cues = [price["lead"] or "", price["role"] or "", price["tail"] or ""]
    target = any(re.fullmatch(_TARGET + r"|左右|上下|附近", cue) for cue in cues)
    ceiling = any(re.fullmatch(_LIMIT + r"|以内|以下|为上限", cue) for cue in cues)
    if target != ceiling:
        return "target" if target else "max_rent"
    return None


def _replaced(field: str, after: str) -> bool:
    marker = _LIMIT if field == "max_rent" else r"理想|目标|大约|大概"
    tail = r"封顶|以内|为上限" if field == "max_rent" else r"左右|上下"
    return bool(
        re.search(rf"(?:{marker})[^，,。；;\n]{{0,10}}(?:{_NUMBER})|(?:{_NUMBER})(?:元|块)?(?:{tail})", after)
    )


def supported_price(field: str, value: int, quote: str, source: str) -> bool:
    """Match complete price phrases in the source, retaining the exact citation bounds."""
    if not quote or quote not in source or field not in {"target", "max_rent"}:
        return False
    quote = quote.strip("，,。；; \n")
    if not quote or source.count(quote) != 1:
        return False
    before, _, after = source.partition(quote)
    left = re.split(r"[。！？!?；;\n]", before)[-1]
    right = re.split(r"[。！!；;\n]", after)[0]
    if (
        re.search(_UNSAFE, left + quote + right)
        or _replaced(field, after)
        or re.search(
            r"改为|改成|改到|改一下|重新|调整|取消|撤回|作废|说错|更正|算了|不算|核对|没谈拢|不确定"
            r"|还是按|以.{1,10}为准|也(?:行|可以|能接受)|不行|有误",
            after,
        )
    ):
        return False
    prefix = re.split(_BREAK, before)[-1]
    suffix = re.split(_BREAK, after)[0]
    text = prefix + quote + suffix
    if re.search(r"[0-9]\s+[0-9]|[0-9][,，]\s*[0-9]{1,3}(?![0-9])", left + quote + right):
        return False
    start = len(re.sub(r"[ \t]", "", prefix))
    end = start + len(re.sub(r"[ \t]", "", quote))
    text = re.sub(r"[ \t]", "", text)
    first = _PRICE.match(text)
    if not first:
        return False
    prices = [first]
    if first.end() < len(text):
        offset = first.end() + int(bool(re.match(_BREAK, text[first.end() :])))
        second = _PRICE.fullmatch(text, offset)
        if not second or _role(first) == _role(second):
            return False
        if end not in {first.end(), second.end()} or first.start("number") < start < first.end():
            return False
        prices.append(second)
    if not first["subject"]:
        # A subject may carry over only from the immediately preceding rent phrase.
        prior_text = before.removesuffix(prefix)
        if len(prices) != 1 or _role(first) != field or not prior_text.endswith(("，", ",", "。", "；", ";")):
            return False
        previous_sentence = re.split(r"[。！？!?；;\n]", prior_text[:-1])[-1]
        if re.search(_UNSAFE, previous_sentence):
            return False
        previous = re.split(_BREAK, previous_sentence)[-1]
        prior = _PRICE.fullmatch(re.sub(r"[ \t]", "", previous))
        if not prior or not prior["subject"] or not _role(prior) or _role(prior) == _role(first):
            return False
        prices.append(prior)
    roles = {_role(price): price for price in prices}
    if None in roles or field not in roles:
        return False
    if len(roles) == 2 and _amount(roles["target"]["number"]) > _amount(roles["max_rent"]["number"]):
        return False
    price = roles[field]
    cue = "lead" if price["lead"] else "role" if price["role"] else "number"
    return start <= price.start(cue) and price.end() <= end and _amount(price["number"]) == value
