"""R375 M02-02 (12-23 독립 판정 a8834eee) — _tested_at 이 손상 수치에서 죽지 않고 «재사용 안 함» 을 돌려준다.

역검증: IV_SRC=<수정 전 판> 으로 돌리면 Infinity·1e999·bool 시험이 실패해야 한다.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
SRC = Path(os.environ.get("IV_SRC") or (LIB / "independent_verifier.py")).resolve()
sys.path.insert(0, str(LIB))
_spec = importlib.util.spec_from_file_location("iv_m0202", SRC)
iv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(iv)

BAD = -10 ** 12


@pytest.mark.parametrize("raw", ["Infinity", "-Infinity", "1e999", "NaN"])
def test_json_overflow_values_are_rejected_not_raised(raw):
    prev = json.loads('{"tested_at": %s}' % raw)            # json 이 inf/nan float 로 읽음
    assert iv._tested_at(prev) == BAD


@pytest.mark.parametrize("raw", [True, False])
def test_bool_is_not_a_timestamp(raw):
    assert iv._tested_at({"tested_at": raw}) == BAD


def test_valid_and_existing_damaged_values_unchanged():
    now = int(time.time())
    assert iv._tested_at({"tested_at": now - 10}) == now - 10           # 정상 그대로
    assert iv._tested_at({"tested_at": str(now - 10)}) == now - 10      # 숫자 문자열 = 종전 계약 그대로
    for bad in ("깨짐", None, -5, 10 ** 13, 0):                          # 55차 계약 그대로
        assert iv._tested_at({"tested_at": bad}) == BAD
    assert iv._tested_at({}) == BAD
