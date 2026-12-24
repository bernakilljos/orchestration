"""Stop 계약 시험 안내 — 격리 게이트가 도는 동안 게이트 스냅샷에 든 파일은 «게이트 결과 대기» (12-24 실측 · 게이트 5차 직렬 1).

종전: 게이트가 돌아도 «위 시험을 돌려 통과를 확인» 반복 → 그대로 pytest 를 띄우면 gate-reservations 예약으로 게이트 일꾼을 뺏음.
지금: 살아 있는 gate-isolated 실행 표식 + 작업본 = 색인 인 파일 → 게이트 결과 대기 (통과 처리 아님) · 작업본에만 바뀐 파일은 그대로 요구.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]


def _git(r, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(r), check=True, capture_output=True)


@pytest.fixture
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_gate_wait_1224", KIT / ".claude" / "scripts" / "request-ledger.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    r = tmp_path / "r"
    (r / ".claude" / "state").mkdir(parents=True)
    for n in ("a.py", "b.py"):
        (r / n).write_text("x = 1\n", encoding="utf-8")
    _git(r, "init", "-q", "-b", "main")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "1")
    (r / "a.py").write_text("x = 2\n", encoding="utf-8")          # a = 스테이징만 (작업본 = 색인)
    _git(r, "add", "a.py")
    (r / "b.py").write_text("x = 3\n", encoding="utf-8")          # b = 작업본에만 (게이트 밖)
    monkeypatch.setattr(m, "ROOT", r)
    return m, r


def _tree(r):
    return subprocess.run(["git", "write-tree"], cwd=str(r), capture_output=True, text=True, check=True).stdout.strip()


def _marker(r, pid, tree=None):
    (r / ".claude" / "state" / "gate-isolated.t.running.json").write_text(
        json.dumps({"pid": pid, "tree": tree or _tree(r)}), encoding="utf-8")


def test_live_gate_covers_staged_only_file(rl):
    m, r = rl
    _marker(r, os.getpid())                                            # 살아 있는 pid
    assert m._gate_covered_pending({"a.py": ["t"], "b.py": ["t"]}) == ["a.py"]


def test_no_live_gate_keeps_old_behavior(rl):
    m, r = rl
    assert m._gate_covered_pending({"a.py": ["t"]}) == []               # 표식 없음
    _marker(r, 2 ** 22 + 12345)                                         # 죽은 pid
    assert m._gate_covered_pending({"a.py": ["t"]}) == []


def test_half_written_marker_ignored(rl):
    m, r = rl
    (r / ".claude" / "state" / "gate-isolated.t.running.json").write_text('{"pid": 12', encoding="utf-8")
    assert m._gate_covered_pending({"a.py": ["t"]}) == []


def test_untracked_file_not_covered(rl):
    """12-24 실측: 추적 안 된 파일(git diff 에 안 나옴)을 «게이트가 맡음» 으로 오판 — 게이트 스냅샷(색인)에 없다."""
    m, r = rl
    (r / "c.py").write_text("y = 1\n", encoding="utf-8")
    _marker(r, os.getpid())
    assert m._gate_covered_pending({"a.py": ["t"], "c.py": ["t"]}) == ["a.py"]


def test_staged_after_gate_start_not_covered(rl):
    """설계 검증 반례: 게이트 시작(트리 고정) 뒤 스테이징한 파일 = 작업본 = 색인이지만 게이트는 옛 트리를 시험 → 대기 아님."""
    m, r = rl
    _marker(r, os.getpid())                                            # 게이트 트리 = 지금 색인 (a 의 x = 2)
    (r / "a.py").write_text("x = 9\n", encoding="utf-8")
    _git(r, "add", "a.py")                                             # 게이트 뒤 스테이징
    assert m._gate_covered_pending({"a.py": ["t"]}) == []
