"""계약 시험 미실행 판정 — 이미 커밋돼 HEAD 와 같은 파일은 요구하지 않음 (12-24 실측 · Stop 훅 오탐).

실측: setup/setup.bat·lib/broker.py 는 12-23 에 고친 기록(via git diff)이 남아 있었고 그 뒤 커밋됐다. 지금 HEAD 와 내용이 같은데
  저장된 해시와 달라 검증이 풀리고 수정 시각(22:02 · 시험이 파일 시각만 건드림)으로 다시 «미실행» → Stop 이 계속 시험을 요구.
지금: HEAD 와 차이 없음(스테이징·작업본 변경·추적 안 함 모두 아님) = 커밋 게이트가 이미 맡음 → 요구 안 함.
  스테이징만 된 파일(HEAD 와 다름)은 그대로 요구 · git 조회 실패 = 종전대로 (요구 유지).
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT / ".claude" / "scripts"))
from lib import contract_tests as ct  # noqa: E402

SID = "sess-committed-1224"


def _git(r, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(r), check=True, capture_output=True)


def _repo(tmp_path):
    r = tmp_path / "r"
    (r / "lib").mkdir(parents=True)
    (r / "tests").mkdir()
    (r / "lib" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    (r / "tests" / "test_mod.py").write_text("import lib.mod\n\ndef test_a():\n    assert lib.mod.x\n", encoding="utf-8")
    _git(r, "init", "-q", "-b", "main")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "1")
    return r


def _state(r, rel, sha="old"):
    f = ct._state_file(r, SID)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"since": 0, "edits": {rel: {"at": 1.0, "via": "git diff", "sha": sha,
                                                         "tests": ["tests/test_mod.py"]}}}), encoding="utf-8")


def test_committed_same_as_head_not_pending(tmp_path):
    r = _repo(tmp_path)
    _state(r, "lib/mod.py")
    assert "lib/mod.py" not in ct.pending(r, SID)


def test_worktree_change_still_pending(tmp_path):
    r = _repo(tmp_path)
    (r / "lib" / "mod.py").write_text("x = 2\n", encoding="utf-8")
    _state(r, "lib/mod.py")
    assert "lib/mod.py" in ct.pending(r, SID)


def test_staged_only_change_still_pending(tmp_path):
    r = _repo(tmp_path)
    (r / "lib" / "mod.py").write_text("x = 3\n", encoding="utf-8")
    _git(r, "add", "lib/mod.py")
    _state(r, "lib/mod.py")
    assert "lib/mod.py" in ct.pending(r, SID)


def test_gitignored_file_still_pending(tmp_path):
    """기존 계약(test_contract_tests_nodeid 의 git 무시 폴더 시험 파일): 추적 안 됨·무시 파일은 커밋 게이트를 거친 적 없음 → 그대로 요구."""
    r = _repo(tmp_path)
    (r / ".gitignore").write_text("ign/\n", encoding="utf-8")
    (r / "ign").mkdir()
    (r / "ign" / "x.py").write_text("y = 1\n", encoding="utf-8")
    _state(r, "ign/x.py")
    assert "ign/x.py" in ct.pending(r, SID)
