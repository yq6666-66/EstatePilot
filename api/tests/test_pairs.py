"""Synthetic arithmetic checks, never counted as study observations."""

import runpy
from pathlib import Path

import pytest

aggregate = runpy.run_path(str(Path(__file__).resolve().parents[2] / "evaluation" / "pairs.py"))["aggregate"]


def rounds():
    return [
        {
            "code": str(i),
            "batch": "synthetic",
            "arm": arm,
            "mode": mode,
            "state": "saved",
            "ms": ms,
            "errors": 0,
            "critical": False,
        }
        for i in range(5)
        for arm, mode, ms in (("manual", "manual", 100000), ("assisted", "live", 50000))
    ]


def test_fallback_keeps_wait_and_failure_has_no_zero_time():
    rows = rounds()
    rows[-1].update(mode="fallback", ms=150000)
    result = aggregate(rows)
    assert result["time_reduction"] == 0.3 and result["min_delta_ms"] == -50000
    assert not result["criteria_met"]
    rows[-1].update(state="failed", critical=None, errors=None)
    result = aggregate(rows)
    assert result["time_reduction"] == 0.5 and result["pairs"] == 4 and result["criteria_met"] is None
    assert aggregate([])["time_reduction"] is None


def test_time_gain_requires_quality_and_real_attempt():
    rows = rounds()
    assert aggregate(rows)["criteria_met"]
    rows[-1].update(critical=True, errors=1)
    assert not aggregate(rows)["criteria_met"]
    with pytest.raises(ValueError):
        aggregate([*rows, rows[-1]])
    for mode in ("blocked", "replay"):
        rows[-1].update(mode=mode)
        with pytest.raises(ValueError):
            aggregate(rows)
