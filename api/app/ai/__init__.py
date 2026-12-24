"""Backend entry points for requirement review."""

from .privacy import guard_text
from .replay import examples

__all__ = ["analyze", "examples", "guard_text"]


def analyze(text: str, profile: dict, mode: str) -> dict:
    from .workflow import suggest

    result = suggest("requirements", profile, text=text, mode=mode)
    return {k: result[k] for k in ("profile", "evidence", "questions", "mode")}
