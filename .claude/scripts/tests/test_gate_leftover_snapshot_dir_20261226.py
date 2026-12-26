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
import os
_spec = importlib.util.spec_from_file_location("gate_isolated_d1", os.environ.get("GI_SRC") or ROOT / ".claude" / "scripts" / "gate-isolated.py")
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


def test_round39_orphan_snapshot_worktree_swept(tmp_path, monkeypatch):
    """12-26 결함 점검 영역 4 #1: 강제 종료된 다른 트리 스냅샷 worktree(등록된 채 · 주인 없음 · 10분 지남)는 다음 게이트가 정리 ·
    주인이 잠금을 쥔 것·게시 검사(-pub) 폴더·10분 안 된 것은 남긴다."""
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    head = _git(repo, "rev-parse", "HEAD")
    dead, busy, young = "a" * 12, "b" * 12, "c" * 12
    for t in (dead, busy, young):
        _git(repo, "worktree", "add", "--detach", str(gi.worktree_path(repo, t)), head)
    pub = Path(str(gi.worktree_path(repo, "d" * 12)) + "-pub")
    _git(repo, "worktree", "add", "--detach", str(pub), head)
    old = time.time() - 3600
    for t in (dead, busy):
        os.utime(gi.worktree_path(repo, t), (old, old))
    os.utime(pub, (old, old))
    state = repo / ".claude" / "state"
    state.mkdir(parents=True, exist_ok=True)
    pl = gi._proc_lib()
    st, fd = pl.lock_state(state / f"gate-isolated.{busy}.lock")
    try:
        gone = gi._sweep_orphan_snapshots(repo, state, pl)
    finally:
        pl.release(fd)
    assert not gi.worktree_path(repo, dead).exists()
    assert gi.worktree_path(repo, busy).exists() and gi.worktree_path(repo, young).exists() and pub.exists()
    assert gone == [gi.worktree_path(repo, dead).name]
    assert str(gi.worktree_path(repo, dead)).replace("\\", "/").lower() not in _git(repo, "worktree", "list").replace("\\", "/").lower()
