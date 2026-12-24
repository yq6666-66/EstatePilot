"""Freedom to edit local demo text does not authorize model egress."""

import re
import unicodedata

_BLOCKED = (
    ("手机号", r"(?<![0-9])(?:\+?86[- ]?)?1[3-9](?:[- ]?[0-9]){9}(?![0-9])"),
    ("证件号码", r"(?<![0-9])[0-9]{17}[0-9Xx](?![0-9])"),
    ("电子邮箱", r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"),
    ("具体住址", r"(?:路|街|巷)\s*\d+\s*号|\d+\s*[栋幢号座]\s*(?:楼)?\d+\s*(?:单元|室)"),
    ("联系方式", r"(?:微信号?|联系电话|手机号?|电话|[Vv][Xx])\s*[:：是]?\s*[a-zA-Z0-9_-]{6,}"),
    ("凭据", r"(?i:sk-[\w-]{10,}|bearer\s+[a-z0-9.\-_]{8,}|api_key\s*=\s*\S+)"),
)


def guard_text(value: str) -> None:
    """Reject suspicious data without reflecting it into API errors or logs."""
    clean = unicodedata.normalize("NFKC", value)
    clean = "".join(ch for ch in clean if unicodedata.category(ch) != "Cf")
    for label, pattern in _BLOCKED:
        if match := re.search(pattern, clean):
            raise ValueError(f"第 {match.start() + 1} 字附近疑似含有{label}，请改用虚构资料。")
