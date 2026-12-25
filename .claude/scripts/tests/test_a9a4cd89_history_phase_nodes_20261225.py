"""R375 a9a4cd89 (12-25): 전체 실행 게이트는 파일별 시간을 parallel.phase_nodes[].file_sec 에만 남긴다 —
이력(_file_sec_history · 배정 순서·자원 추정 공용)과 예측 오차(gate_prediction_error)가 run_events 만 읽어
12-24 16:31 이후 이력이 비던 결함의 반례. run_events 가 있으면 그것만(이중 계산 X) · last_nodes 는 마지막 단계 중복이라 제외."""
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import independent_verifier as iv  # noqa: E402


def _ev(file_sec):
    return {"file_sec": file_sec, "test_execution_sec": sum(v for v in file_sec.values() if isinstance(v, (int, float))),
            "executed": {f"{k}::t": "passed" for k in file_sec}}


def _re(file_sec):   # run_events 실제 모양 (실행 수 = executed_ids)
    return {"file_sec": file_sec, "test_execution_sec": sum(file_sec.values()), "executed_ids": [f"{k}::t" for k in file_sec]}


def _write(path: Path, name: str, g: dict, mtime: int):
    p = path / f"regression-gate.{name}.json"
    p.write_text(json.dumps(g), encoding="utf-8")
    os.utime(p, (mtime, mtime))


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(iv, "_gate_resv_file", lambda: tmp_path / "gate-reservations.json")
    return tmp_path


def test_phase_nodes_only_gate_counts_in_history(state):
    _write(state, "a", {"full": True, "parallel": {"phase_nodes": [_ev({"t_a.py": 5.0, "t_b.py": 2.0}), _ev({"t_c.py": 1.0})]}}, 1000)
    hist, tot, n = iv._file_sec_history()
    assert hist == {"t_a.py": [5.0], "t_b.py": [2.0], "t_c.py": [1.0]}
    assert tot == pytest.approx(8.0) and n == 3


def test_run_events_win_no_double_count(state):
    _write(state, "a", {"rest_phase": {"phase_evidence": {"run_events": [_re({"t_a.py": 4.0})]}},
                        "parallel": {"phase_nodes": [_ev({"t_a.py": 4.0, "t_z.py": 9.0})]}}, 1000)
    hist, tot, n = iv._file_sec_history()
    assert hist == {"t_a.py": [4.0]} and tot == pytest.approx(4.0) and n == 1


def test_last_nodes_alone_not_read(state):
    _write(state, "a", {"parallel": {"last_nodes": _ev({"t_a.py": 3.0})}}, 1000)
    assert iv._file_sec_history()[0] == {}


def test_bad_values_skipped_only(state):
    _write(state, "a", {"parallel": {"phase_nodes": [{"file_sec": {"t_a.py": "x", "t_b.py": float("nan"), "t_c.py": -1, "t_d.py": 2.5},
                                                      "test_execution_sec": "bad", "executed": "bad"}, "bad-node"]}}, 1000)
    hist, tot, n = iv._file_sec_history()
    assert hist == {"t_d.py": [2.5]} and tot == 0.0 and n == 0


def test_prediction_error_actual_is_latest_phase_nodes_gate(state):
    _write(state, "old1", {"rest_phase": {"phase_evidence": {"run_events": [_re({"t_a.py": 10.0})]}}}, 1000)
    _write(state, "old2", {"parallel": {"phase_nodes": [_ev({"t_a.py": 10.0})]}}, 2000)
    _write(state, "new", {"parallel": {"phase_nodes": [_ev({"t_a.py": 30.0})]}}, 3000)
    r = iv.gate_prediction_error()
    assert r["actual_run"] == "regression-gate.new.json"
    assert r["history_runs"] == ["regression-gate.old2.json", "regression-gate.old1.json"]
    assert r["pred_total_sec"] == pytest.approx(10.0) and r["actual_total_sec"] == pytest.approx(30.0)
