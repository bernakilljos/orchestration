"""kit 시험·게이트 임시 작업 폴더(worktree) 정리 (12-24 영역 4: 등록 22개 · 정리 규칙 0줄).

계약: 임시 폴더 아래 · kit 이름(orch-gate-* · regress-base-*/wt · orca-repair-sandbox-test/*) · 잠금 없음 · 3일+ ·
미커밋 변경 0 일 때만 git worktree remove (강제 없음) · 그 밖은 보존.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
LIB = KIT / ".claude" / "scripts" / "lib" / "worktree-cleanup.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음")


def _git(cwd, *a):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(cwd), check=True,
                          capture_output=True, text=True)


def _posix(p: Path) -> str:
    return str(p).replace("\\", "/")


@pytest.fixture
def env(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "1")
    tmp = tmp_path / "T"
    tmp.mkdir()
    return repo, tmp


def _add(repo, path: Path, days_old: float = 5):
    path.parent.mkdir(parents=True, exist_ok=True)
    _git(repo, "worktree", "add", "-q", "--detach", str(path))
    t = time.time() - days_old * 86400
    os.utime(path, (t, t))
    return path


def _run(repo, tmp):
    cmd = 'source "%s"; worktree_cleanup "%s" 3 "%s"' % (_posix(LIB), _posix(repo), _posix(tmp))
    r = subprocess.run([BASH, "-c", cmd], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout


def _registered(repo):
    return _git(repo, "worktree", "list", "--porcelain").stdout


def test_old_clean_kit_worktree_removed(env):
    repo, tmp = env
    wt = _add(repo, tmp / "orch-gate-abc-123")
    out = _run(repo, tmp)
    assert "제거" in out and not wt.exists() and _posix(wt) not in _registered(repo)


def test_dirty_worktree_kept(env):
    repo, tmp = env
    wt = _add(repo, tmp / "regress-base-x1" / "wt")
    (wt / "a.txt").write_text("changed\n", encoding="utf-8")
    t = time.time() - 5 * 86400
    os.utime(wt, (t, t))
    out = _run(repo, tmp)
    assert "보존 미커밋변경" in out and wt.exists()


def test_locked_worktree_kept(env):
    repo, tmp = env
    wt = _add(repo, tmp / "orch-gate-locked")
    _git(repo, "worktree", "lock", str(wt))
    out = _run(repo, tmp)
    assert "보존 잠금" in out and wt.exists()


def test_recent_worktree_kept(env):
    repo, tmp = env
    wt = _add(repo, tmp / "orca-repair-sandbox-test" / "p17-mem-1", days_old=1)
    out = _run(repo, tmp)
    assert "보존 1일" in out and wt.exists()


def test_human_named_worktree_kept(env):
    repo, tmp = env
    wt = _add(repo, tmp / "wt_mem")
    out = _run(repo, tmp)
    assert "보존 이름" in out and wt.exists()


def test_outside_temp_kept(env, tmp_path):
    repo, tmp = env
    wt = _add(repo, tmp_path / "elsewhere" / "orch-gate-out")
    out = _run(repo, tmp)
    assert out.strip() == "" and wt.exists()


def test_missing_dir_registration_pruned(env):
    repo, tmp = env
    wt = _add(repo, tmp / "orch-gate-gone")
    shutil.rmtree(wt)
    _run(repo, tmp)
    assert "orch-gate-gone" not in _registered(repo)


def test_dry_run_removes_nothing(env, monkeypatch):
    repo, tmp = env
    wt = _add(repo, tmp / "orch-gate-dry")
    monkeypatch.setenv("WT_DRY", "1")
    out = _run(repo, tmp)
    assert "제거예정" in out and wt.exists() and "orch-gate-dry" in _registered(repo)


def test_ignored_file_worktree_kept(env):
    """git 은 강제 없이도 무시 대상 파일이 있는 작업 폴더를 지운다 → 시험 캐시 외 무시 대상 파일이 있으면 보존."""
    repo, tmp = env
    (repo / ".gitignore").write_text("*.log\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "ignore")
    wt = _add(repo, tmp / "orch-gate-ignored")
    (wt / "result.log").write_text("keep me\n", encoding="utf-8")
    t = time.time() - 5 * 86400
    os.utime(wt, (t, t))
    out = _run(repo, tmp)
    assert "보존 무시대상파일" in out and (wt / "result.log").exists()


def test_pycache_only_worktree_removed(env):
    repo, tmp = env
    (repo / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")   # kit 과 같은 무시 규칙
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "ignore pycache")
    wt = _add(repo, tmp / "orch-gate-pyc")
    (wt / "__pycache__").mkdir()
    (wt / "__pycache__" / "m.cpython-314.pyc").write_bytes(b"x")
    t = time.time() - 5 * 86400
    os.utime(wt, (t, t))
    out = _run(repo, tmp)
    assert "제거" in out and not wt.exists()
