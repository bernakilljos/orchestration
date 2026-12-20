"""R375 20fd33ee (12-20): 분할 admission 측정값 검증 _mem_reading 직접 시험 (107key 표 «직접 시험 0건» 보완).
계약: percent·free_gb·phys_free_gb 셋 다 유한 숫자(bool 제외)·0 이상(percent 0~100) · measured 거짓/누락 = 측정 불가."""
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import independent_verifier as iv  # noqa: E402

OK = {"measured": True, "percent": 55.0, "free_gb": 6.0, "phys_free_gb": 4.0}


def test_normal_reading_ok():
    assert iv._mem_reading(dict(OK)) == (True, "")


@pytest.mark.parametrize("pct", [0, 0.0, 100, 100.0])
def test_percent_boundaries_allowed(pct):
    assert iv._mem_reading({**OK, "percent": pct})[0] is True


@pytest.mark.parametrize("c", [None, [], "x", {}, {**OK, "measured": False}, {k: v for k, v in OK.items() if k != "measured"}])
def test_unmeasured_or_wrong_container(c):
    ok, why = iv._mem_reading(c)
    assert ok is False and why == "메모리 측정 불가"


@pytest.mark.parametrize("key", ["percent", "free_gb", "phys_free_gb"])
@pytest.mark.parametrize("bad", [None, True, False, "5", float("nan"), float("inf"), -float("inf"), -0.01, [1]])
def test_each_field_rejects_bad_values(key, bad):
    ok, why = iv._mem_reading({**OK, key: bad})
    assert ok is False and key in why


@pytest.mark.parametrize("key", ["percent", "free_gb", "phys_free_gb"])
def test_missing_field_rejected(key):
    c = dict(OK)
    del c[key]
    ok, why = iv._mem_reading(c)
    assert ok is False and key in why


def test_percent_above_100_rejected_but_free_unbounded():
    assert iv._mem_reading({**OK, "percent": 100.0001})[0] is False
    assert iv._mem_reading({**OK, "free_gb": 1e6, "phys_free_gb": 1e6})[0] is True


def test_int_and_zero_free_allowed():
    assert iv._mem_reading({**OK, "percent": 1, "free_gb": 0, "phys_free_gb": 0}) == (True, "")


def test_first_bad_field_named_in_order():
    ok, why = iv._mem_reading({**OK, "percent": math.nan, "free_gb": -1})
    assert ok is False and "percent" in why and "free_gb" not in why
