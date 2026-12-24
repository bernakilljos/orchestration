"""상태줄 «회귀» 값 — 끝나지 못한 게이트를 «신규실패 0» 초록으로 보이지 않기 (12-23 · 12월 Fable 호출 계약 검증 4 · 원칙 9).

실측 [확인] regression-gate*.json 분포: blocked 38 · incomplete_staging 16 · unverified 5 · syntax_error 2 · perf_regression 1 이
모두 new_failures 빈 값 → 종전 표시 «신규실패 0»(초록).
"""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("slc_gate", Path(__file__).resolve().parents[1] / "statusline_context.py")
slc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(slc)


def test_measured_statuses_show_count():
    assert "신규실패 0" in slc._gate_regress_text({"status": "pass", "new_failures": []})
    assert "신규실패 2" in slc._gate_regress_text({"status": "regression", "new_failures": ["a", "b"]})
    assert "\x1b[1;31m" in slc._gate_regress_text({"status": "regression", "new_failures": ["a"]})


def test_unfinished_gate_is_unmeasured_not_green():
    for st in ("blocked", "incomplete_staging", "unverified", "syntax_error", "perf_unmeasured", ""):
        t = slc._gate_regress_text({"status": st, "new_failures": []})
        assert "신규실패" not in t and "미측정" in t and "\x1b[36m" in t, (st, t)


def test_perf_regression_is_red():
    t = slc._gate_regress_text({"status": "perf_regression", "new_failures": []})
    assert "성능회귀" in t and "\x1b[1;31m" in t
