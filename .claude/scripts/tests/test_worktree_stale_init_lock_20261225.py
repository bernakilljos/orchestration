"""12-25 후보 ④: 폴더 없는 잠긴 worktree 등록이 영구 잔존 (kit 실측 5개 · 10-26~12-02).

원인: git worktree add 가 중단되면 관리 폴더에 locked=«initializing» 이 남고 작업 폴더는 없다 →
git worktree prune 은 잠긴 등록을 지우지 않는다 · worktree_cleanup 도 잠금이면 보존만 했다.
계약: 잠금 사유가 git 자체의 «initializing» · 작업 폴더 없음 · 잠금 파일 3일+ 일 때만 unlock 뒤 prune.
사람이 건 잠금(다른 사유)·새 잠금(생성 중일 수 있음)·폴더 있는 등록은 그대로 둔다.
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
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    (r / "a.txt").write_text("1\n", encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "1")
    return r


def _stale_entry(repo: Path, wt: Path, reason: str, days_old: float, drop_folder: bool = True) -> Path:
    """중단된 worktree add 재현: 등록 + 잠금 사유 기록 + (선택) 작업 폴더 삭제 + 잠금 파일 나이."""
    _git(repo, "worktree", "add", "-q", "--detach", str(wt))
    admin = repo / ".git" / "worktrees" / wt.name
    lk = admin / "locked"
    lk.write_text(reason + "\n", encoding="utf-8")
    if drop_folder:
        shutil.rmtree(wt)
    t = time.time() - days_old * 86400
    os.utime(lk, (t, t))
    return admin


def _run(repo, tmp):
    cmd = 'source "%s"; worktree_cleanup "%s" 3 "%s"' % (_posix(LIB), _posix(repo), _posix(tmp))
    r = subprocess.run([BASH, "-c", cmd], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout


def _listed(repo, wt: Path) -> bool:
    return _posix(wt) in _git(repo, "worktree", "list", "--porcelain").stdout


def test_old_initializing_lock_without_folder_is_pruned(repo, tmp_path):
    tmp = tmp_path / "T"
    tmp.mkdir()
    wt = tmp_path / "gone"
    admin = _stale_entry(repo, wt, "initializing", 5)
    out = _run(repo, tmp)
    assert not admin.exists()
    assert not _listed(repo, wt)
    assert "중단된 생성 잠금 해제" in out


def test_human_lock_new_lock_and_existing_folder_kept(repo, tmp_path):
    tmp = tmp_path / "T"
    tmp.mkdir()
    human = tmp_path / "human"
    a1 = _stale_entry(repo, human, "usb 디스크", 30)            # 사람이 건 잠금
    fresh = tmp_path / "fresh"
    a2 = _stale_entry(repo, fresh, "initializing", 0.1)         # 지금 생성 중일 수 있음
    alive = tmp_path / "alive"
    a3 = _stale_entry(repo, alive, "initializing", 30, drop_folder=False)   # 폴더 있음
    _run(repo, tmp)
    for a, w in ((a1, human), (a2, fresh), (a3, alive)):
        assert a.exists(), a
        assert _listed(repo, w), w


def test_dry_run_changes_nothing(repo, tmp_path):
    tmp = tmp_path / "T"
    tmp.mkdir()
    wt = tmp_path / "gone"
    admin = _stale_entry(repo, wt, "initializing", 5)
    cmd = 'export WT_DRY=1; source "%s"; worktree_cleanup "%s" 3 "%s"' % (_posix(LIB), _posix(repo), _posix(tmp))
    r = subprocess.run([BASH, "-c", cmd], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert admin.exists()
    assert "해제예정" in r.stdout


def test_relative_gitdir_existing_folder_kept(repo, tmp_path):
    """반례: worktree.useRelativePaths 로 gitdir 이 상대 경로면 작업 위치 기준으로 «없음» 오판 → 살아 있는 등록 잠금 해제 위험."""
    tmp = tmp_path / "T"
    tmp.mkdir()
    wt = tmp_path / "rel"
    _git(repo, "-c", "worktree.useRelativePaths=true", "worktree", "add", "-q", "--detach", str(wt))
    admin = repo / ".git" / "worktrees" / wt.name
    lk = admin / "locked"
    lk.write_text("initializing\n", encoding="utf-8")
    t = time.time() - 5 * 86400
    os.utime(lk, (t, t))
    assert not os.path.isabs((admin / "gitdir").read_text(encoding="utf-8").strip())
    _run(repo, tmp)
    assert lk.exists()


def test_relative_gitdir_missing_folder_pruned(repo, tmp_path):
    tmp = tmp_path / "T"
    tmp.mkdir()
    wt = tmp_path / "relgone"
    _git(repo, "-c", "worktree.useRelativePaths=true", "worktree", "add", "-q", "--detach", str(wt))
    admin = repo / ".git" / "worktrees" / wt.name
    (admin / "locked").write_text("initializing\n", encoding="utf-8")
    shutil.rmtree(wt)
    t = time.time() - 5 * 86400
    os.utime(admin / "locked", (t, t))
    _run(repo, tmp)
    assert not admin.exists()
