"""R375 3a432280 (12-23 독립 판정) — summarize 비용 합계는 유한·0 이상 숫자만 (bool·±Infinity·음수·NaN 제외 · cost_invalid 로 따로 셈).

역검증: AS_SRC=<수정 전 판> 이면 bool·Infinity·음수 시험이 실패해야 한다.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
SRC = Path(os.environ.get("AS_SRC") or (LIB / "adaptive_shadow.py")).resolve()
_spec = importlib.util.spec_from_file_location("as_3a43", SRC)
asd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(asd)


def _row(cost):
    return {"class": "x", "shadow_kind": "model", "adopted": False, "executed_by": "existing_route",
            "actual_selection": {"estimated_cost_usd": cost}}


def _sum(tmp_path, costs_json):
    p = tmp_path / "s.jsonl"
    p.write_text("\n".join('{"class":"x","shadow_kind":"model","adopted":false,"executed_by":"existing_route",'
                           '"actual_selection":{"estimated_cost_usd":%s}}' % c for c in costs_json) + "\n", encoding="utf-8")
    return asd.summarize(p, config={})


@pytest.mark.parametrize("bad", ["true", "Infinity", "-Infinity", "-0.5", "NaN"])
def test_invalid_cost_not_added(tmp_path, bad):
    out = _sum(tmp_path, ["0.25", bad])
    assert out["cost_rows"] == 1 and out["cost_usd"] == 0.25, out


def test_valid_costs_and_missing_unchanged(tmp_path):
    out = _sum(tmp_path, ["0.25", "0", "1.5"])
    assert out["cost_rows"] == 3 and out["cost_usd"] == 1.75
    out = _sum(tmp_path, ["null"])
    assert out["cost_rows"] == 0 and out["cost_usd"] is None        # 없음 = 미측정 (0 으로 채우지 않음 · 종전 계약)


def test_huge_int_cost_is_invalid_not_crash(tmp_path):
    """12-24 검토 B3: 1e309 를 넘는 정수 비용 → 종전 math.isfinite OverflowError 로 summarize 전체 예외 · 지금은 cost_invalid."""
    out = _sum(tmp_path, ["0.25", "1" + "0" * 400])
    assert out["cost_rows"] == 1 and out["cost_usd"] == 0.25 and out.get("cost_invalid") == 1, out

def test_finite_costs_whose_sum_overflows_are_not_infinity(tmp_path):
    """리뷰 3b4e4a5c: 행마다 유한값이어도 합계가 넘치면(1e308+1e308 = inf) cost_usd 가 Infinity 로 나가던 것 → 합계 미측정(None) + cost_overflow 표시"""
    out = _sum(tmp_path, ["1e308", "1e308", "0.5"])
    assert (out["cost_usd"], out.get("cost_overflow"), json.dumps(out).count("Infinity")) == (None, True, 0)
