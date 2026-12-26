"""12-27 R375 ba92800a 임계 경로: 게이트 결과의 느린 시험 목록(parallel.slowest)은 pytest 실행마다 덮어써
마지막 실행(시간 민감 직렬 단계) 것만 남았다 — 영향 단계·나머지 전체 단계의 느린 시험은 기록이 없어 임계 경로를 나눌 수 없었다.
고친 뒤: 실행마다 쌓아 slowest_by_run 으로 남긴다 · 종전 parallel.slowest(마지막 실행) 계약은 그대로.
옛 판 역검증: IV_SRC=<옛 판 경로>."""
import importlib.util
import os
import sys
from pathlib import Path

SRC = Path(os.environ.get("IV_SRC") or Path(__file__).resolve().parents[1] / "lib" / "independent_verifier.py")


def _load():
    sys.path.insert(0, str(SRC.parent))
    sp = importlib.util.spec_from_file_location("iv_ba92_slowest", SRC)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def test_each_run_slowest_kept_and_last_contract_unchanged():
    iv = _load()
    assert hasattr(iv, "_record_slowest"), "옛 판: 실행마다 덮어씀 (단계별 기록 없음)"
    iv._GATE_SLOWEST_RUNS.clear()
    out1 = "=== slowest ===\n150.13s setup    tests/test_a.py::test_x[server]\n2.50s call     tests/test_b.py::test_y\n"
    out2 = "=== slowest ===\n15.30s call     tests\\test_c.py::test_z\n"
    iv._record_slowest(out1, serial=False, mark="", workers=10)
    iv._record_slowest(out2, serial=True, mark="timing", workers=0)
    runs = iv._GATE_SLOWEST_RUNS
    assert [r["run"] for r in runs] == [1, 2]
    assert runs[0]["slowest"][0] == {"sec": 150.13, "phase": "setup", "test": "tests/test_a.py::test_x[server]"}
    assert runs[0]["role"] == "primary"                          # 비교 기준(HEAD 사본) 실행과 구분
    assert runs[1]["serial"] is True and runs[1]["mark"] == "timing" and runs[1]["workers"] == 0
    assert iv._LAST_GATE_WORKERS["slowest"] == [{"sec": 15.3, "phase": "call", "test": "tests/test_c.py::test_z"}]


def test_gate_result_writes_slowest_by_run_and_resets_per_gate():
    text = SRC.read_text(encoding="utf-8")
    assert 'res["slowest_by_run"]' in text                       # 결과 기록 (코드 읽기 · 게이트 전체 실행은 무거움)
    body = text[text.index("def regression_gate("):]
    assert "_GATE_SLOWEST_RUNS.clear()" in body[:3000]           # 게이트마다 새로 (앞 게이트 기록이 섞이지 않음)
