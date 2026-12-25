"""12-26 설계 검증 D1: git 등록이 풀리고 폴더만 남은 스냅샷 게이트 폴더(<기본>-<트리12> · .git 없음)가 있으면
worktree add 가 «already exists» 로 거부해 같은 트리 게이트가 매번 «worktree 생성 실패» 로 끝났다
(실물: %TEMP% orch-gate-…-c8a4ba24f39b · 안에 .claude/state/sessions.db 만 남음).
남은 폴더를 정리하고 새로 만들어 게이트가 돌아야 한다 · 기본 단일 게이트 폴더 동작은 그대로."""
import importlib.util
import json
import subprocess
import time
from pathlib import Path

from tests._gitkit import init_repo  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("gate_isolated_d1", ROOT / ".claude" / "scripts" / "gate-isolated.py")
gi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gi)


def _git(cwd, *a):
    return subprocess.run(["git", *a], cwd=str(cwd), capture_output=True, text=True, check=True).stdout.strip()


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    init_repo(repo, user=None)
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "config", "user.name", "t")
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", "a.py")
    _git(repo, "commit", "-qm", "init")
    (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
    _git(repo, "add", "a.py")
    return repo


def _runner(calls):
    def run(wt):
        calls.append(wt)
        p = wt / ".claude" / "state" / "regression-gate.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"tree": _git(wt, "write-tree"), "status": "pass", "at": int(time.time())}),
                     encoding="utf-8")
        return 0
    return run


def test_leftover_snapshot_dir_without_git_is_recreated(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    tree = _git(repo, "write-tree")
    left = gi.worktree_path(repo, tree)
    (left / ".claude" / "state").mkdir(parents=True)
    (left / ".claude" / "state" / "sessions.db").write_bytes(b"x")   # 실물과 같은 꼴 (.git 없음)
    calls = []
    assert gi.run(repo, _runner(calls), snap={"tree": tree, "base": _git(repo, "rev-parse", "HEAD")}) == 0
    assert calls == [left]
