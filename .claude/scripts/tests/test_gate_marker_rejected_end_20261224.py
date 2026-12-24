"""실패 경로 표 «검증 거부 조기 종료» 칸 (12-24 결함 점검 영역 4 · 실측: 게이트 4차 bf79640b 표식 21:03 잔존).

종전: run() 의 조기 종료(결과 없음·이번 실행 결과 아님·종료 코드↔상태 불일치 = return 1)가 _finished 전에 끝나
  표식이 남고 다음 실행이 «강제 종료·정전» 으로 셈 (_note_interrupted).
지금: return 으로 끝난 실행 = 끝까지 돈 실행 → 표식 삭제 · 예외로 끝난 실행만 표식 유지 (기존 계약 test_running_marker_kept_when_runner_raises).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_gate_isolated import _fake, _repo, _runs, gi  # noqa: E402


def test_status_mismatch_end_removes_marker_and_not_counted_interrupted(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    st = repo / ".claude" / "state"
    rc = gi.run(repo, _fake("regression", 0, []))                 # 종료 코드 0 + 상태 regression = 불일치 → return 1
    assert rc == 1
    assert not (st / "gate-isolated.running.json").exists()
    gi.run(repo, _fake("regression", 2, []))                       # 다음 실행
    assert not any(r.get("interrupted") for r in _runs(repo))      # 앞 실행을 강제 종료로 세지 않음


def test_missing_result_end_removes_marker(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    rc = gi.run(repo, lambda wt: 0)                                # 결과 파일을 안 씀 → «결과 없음» return 1
    assert rc == 1
    assert not (repo / ".claude" / "state" / "gate-isolated.running.json").exists()
