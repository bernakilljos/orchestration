"""R375 a56d (2026-12-14) VCS 상태 판정 합격 시험."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
HOOKS = KIT / ".claude" / "hooks"
BASH = shutil.which("bash")
GIT = shutil.which("git")

pytestmark = pytest.mark.skipif(not BASH or not GIT, reason="bash·git 없음")

# _vcs_state() 함수 정의 (hook 에서 복사)
VCS_STATE_FUNC = '''
_vcs_state() {  # 출력: git · none · unknown
  if command -v git >/dev/null 2>&1 && [ "$(git rev-parse --is-inside-work-tree 2>/dev/null)" = "true" ]; then echo git; return; fi
  [ -n "${GIT_DIR:-}" ] && { echo unknown; return; }
  local d ents; d="$(pwd -P 2>/dev/null || pwd)"
  while [ -n "$d" ]; do
    ents="$(ls -A "$d" 2>/dev/null)" || { echo unknown; return; }
    printf '%s\\n' "$ents" | grep -qx '\\.git' && { echo unknown; return; }
    [ "$d" = "/" ] || [ "$d" = "$(dirname "$d")" ] && break
    d="$(dirname "$d")"
  done
  echo none
}
'''


def _run(hook: str, proj: Path, stdin: str = "") -> str:
    """훅을 bash 로 실행."""
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj))
    for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE"):
        env.pop(k, None)
    r = subprocess.run(
        [BASH, str(HOOKS / hook)],
        input=stdin.encode("utf-8"),
        cwd=str(proj),
        capture_output=True,
        timeout=60,
        env=env,
    )
    assert r.returncode == 0, f"hook failed: {r.stderr.decode('utf-8', 'replace')}"
    return r.stdout.decode("utf-8", "replace")


def _run_vcs_state(proj: Path) -> str:
    """_vcs_state() 함수를 bash 에서 직접 실행."""
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj))
    for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE"):
        env.pop(k, None)
    # _vcs_state 함수를 inline 으로 정의하고 호출
    script = VCS_STATE_FUNC + "\n_vcs_state\n"
    r = subprocess.run(
        [BASH, "-c", script],
        cwd=str(proj),
        capture_output=True,
        timeout=60,
        env=env,
    )
    return r.stdout.decode("utf-8", "replace").strip()


def _git(proj: Path, *a):
    """git 명령."""
    subprocess.run([GIT, "-C", str(proj), *a], check=True, capture_output=True, timeout=60)


def _repo_git(tmp_path: Path) -> Path:
    """Git 저장소 생성."""
    p = tmp_path / "kit"
    (p / "plugins").mkdir(parents=True)
    (p / ".claude" / "hooks").mkdir(parents=True)
    (p / "README.md").write_text("x\n", encoding="utf-8")
    _git(p, "init", "-q")
    _git(p, "-c", "user.name=test", "-c", "user.email=test@test", "add", "-A")
    _git(p, "-c", "user.name=test", "-c", "user.email=test@test", "commit", "-q", "-m", "init")
    return p


def _repo_plain(tmp_path: Path) -> Path:
    """Git/SVN 없는 평범한 폴더."""
    p = tmp_path / "plain"
    (p / "plugins").mkdir(parents=True)
    (p / "README.md").write_text("x\n", encoding="utf-8")
    return p


# ============================================================================
# _vcs_state() 판정 테스트
# ============================================================================


def test_vcs_git_clean(tmp_path):
    """Git 저장소 · 미커밋 없음 → 'git' 판정."""
    p = _repo_git(tmp_path)
    state = _run_vcs_state(p)
    assert state == "git", f"Expected 'git', got '{state}'"


def test_vcs_git_dirty(tmp_path):
    """Git 저장소 · 미커밋 있음 → 'git' 판정."""
    p = _repo_git(tmp_path)
    (p / "new.txt").write_text("y", encoding="utf-8")
    state = _run_vcs_state(p)
    assert state == "git", f"Expected 'git', got '{state}'"


def test_vcs_git_broken_index(tmp_path):
    """Git 저장소 · 손상된 index → _vcs_state() 는 'git' 반환 (rev-parse 는 성공)
    
    주의: _vcs_state() 는 git rev-parse --is-inside-work-tree 만 체크하고,
    git status/diff 의 실패는 체크하지 않는다. broken index 를 감지하는 것은
    hook 에서 git status 를 호출할 때다 (test_hook_pre_install_lock_git_revparse_failure 참조).
    """
    p = _repo_git(tmp_path)
    (p / ".git" / "index").write_bytes(b"DIRC\x00\x00\x00\x02broken")
    state = _run_vcs_state(p)
    assert state == "git", f"Expected 'git' (_vcs_state 는 rev-parse 만 봄), got '{state}'"


def test_vcs_git_broken_head(tmp_path):
    """Git 저장소 · HEAD 손상 → 'unknown' 판정."""
    p = _repo_git(tmp_path)
    (p / ".git" / "HEAD").write_text("garbage\n", encoding="utf-8")
    state = _run_vcs_state(p)
    assert state == "unknown", f"Expected 'unknown' (rev-parse 실패), got '{state}'"


def test_vcs_no_vcs(tmp_path):
    """Git/SVN 없음 → 'none' 판정."""
    p = _repo_plain(tmp_path)
    state = _run_vcs_state(p)
    assert state == "none", f"Expected 'none', got '{state}'"


def test_vcs_korean_path(tmp_path):
    """한글·공백 경로 → 'git' 판정."""
    p = tmp_path / "한글_공백_폴더 테스트"
    (p / "plugins").mkdir(parents=True)
    (p / ".claude" / "hooks").mkdir(parents=True)
    (p / "README.md").write_text("x\n", encoding="utf-8")
    _git(p, "init", "-q")
    _git(p, "-c", "user.name=test", "-c", "user.email=test@test", "add", "-A")
    _git(p, "-c", "user.name=test", "-c", "user.email=test@test", "commit", "-q", "-m", "init")
    
    state = _run_vcs_state(p)
    assert state == "git", f"Expected 'git' (한글·공백 OK), got '{state}'"


# ============================================================================
# pre-install-lock.sh 훅 테스트
# ============================================================================


def test_hook_pre_install_lock_git_clean(tmp_path):
    """훅: pre-install-lock.sh · Git clean → 통과."""
    p = _repo_git(tmp_path)
    INSTALL = json.dumps({"tool_input": {"command": "bash install.bat"}})
    out = _run("pre-install-lock.sh", p, INSTALL).strip()
    assert out == "", f"Expected empty output, got '{out}'"


def test_hook_pre_install_lock_git_dirty(tmp_path):
    """훅: pre-install-lock.sh · Git dirty → 차단."""
    p = _repo_git(tmp_path)
    (p / "new.txt").write_text("y", encoding="utf-8")
    INSTALL = json.dumps({"tool_input": {"command": "bash install.bat"}})
    out = _run("pre-install-lock.sh", p, INSTALL)
    assert '"decision":"block"' in out, f"Expected block, got '{out}'"
    assert "uncommitted 변경" in out, f"Expected 'uncommitted 변경' marker, got '{out}'"


def test_hook_pre_install_lock_git_revparse_failure(tmp_path):
    """훅: pre-install-lock.sh · Git rev-parse 실패 → 차단 (미측정)."""
    p = _repo_git(tmp_path)
    (p / ".git" / "HEAD").write_text("garbage\n", encoding="utf-8")
    INSTALL = json.dumps({"tool_input": {"command": "bash install.bat"}})
    out = _run("pre-install-lock.sh", p, INSTALL)
    assert '"decision":"block"' in out, f"Expected block, got '{out}'"
    assert "미측정" in out or "Git 저장소" in out, f"Expected unmeasured marker, got '{out}'"


# ============================================================================
# check-infra-sync.sh 훅 테스트
# ============================================================================


def test_hook_check_infra_sync_git_clean(tmp_path):
    """훅: check-infra-sync.sh · Git clean 무변경 → 통과."""
    p = _repo_git(tmp_path)
    out = _run("check-infra-sync.sh", p).strip()
    assert out == "", f"Expected empty, got '{out}'"


def test_hook_check_infra_sync_git_revparse_failure(tmp_path):
    """훅: check-infra-sync.sh · Git rev-parse 실패 → 미측정 경고."""
    p = _repo_git(tmp_path)
    (p / ".git" / "HEAD").write_text("garbage\n", encoding="utf-8")
    out = _run("check-infra-sync.sh", p)
    assert "[미측정]" in out or "미측정" in out, f"Expected unmeasured marker, got '{out}'"


def test_hook_check_infra_sync_no_plugins(tmp_path):
    """훅: check-infra-sync.sh · plugins 없음 → 통과 (서브프로젝트)."""
    p = tmp_path / "sub"
    p.mkdir()
    (p / "README.md").write_text("x\n", encoding="utf-8")
    out = _run("check-infra-sync.sh", p).strip()
    assert out == "", f"Expected empty, got '{out}'"


# ============================================================================
# 회귀 테스트: 기존 Git 정상 케이스 (기능 손실 X)
# ============================================================================


def test_regression_git_operational_commands(tmp_path):
    """회귀: Git 정상 작업 (commit/status/log) 가능해야 함."""
    p = _repo_git(tmp_path)
    # commit 가능
    _git(p, "-c", "user.name=test", "-c", "user.email=test@test", "commit", "--allow-empty", "-m", "test")
    # status 가능
    r = subprocess.run([GIT, "-C", str(p), "status", "--porcelain"], capture_output=True, timeout=60)
    assert r.returncode == 0, "git status 실패"
    # log 가능
    r = subprocess.run([GIT, "-C", str(p), "log", "--oneline"], capture_output=True, timeout=60)
    assert r.returncode == 0, "git log 실패"
    assert len(r.stdout) > 0, "git log 출력 없음"




# ============================================================================
# 추가 환경 축: .git 파일, 동시 호출, .svn 폴더
# ============================================================================


def test_vcs_dotgit_file_not_folder(tmp_path):
    """발견사항: .git 이 폴더가 아니라 파일인 경우 (git worktree 등)."""
    p = tmp_path / "kit"
    (p / "plugins").mkdir(parents=True)
    (p / ".git").write_text("gitdir: /other/path/.git\n", encoding="utf-8")
    state = _run_vcs_state(p)
    # git worktree 는 .git 파일을 가지고 있으므로 조상을 타고 올라감
    # ls -A 에서 .git 을 grep 하면 매칭됨 → unknown 판정
    assert state == "unknown", f"Expected 'unknown' (.git file), got '{state}'"


def test_vcs_state_multiple_calls_concurrent(tmp_path):
    """동시 호출: 같은 저장소에서 _vcs_state() 를 여러 번 호출 → 모두 'git' 반환."""
    p = _repo_git(tmp_path)
    import threading
    results = []
    def call_vcs_state():
        state = _run_vcs_state(p)
        results.append(state)
    threads = [threading.Thread(target=call_vcs_state) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 3 and all(r == "git" for r in results), f"Expected all 'git', got {results}"


def test_vcs_svn_folder_only_no_git(tmp_path):
    """발견사항: .svn 폴더만 있고 .git 없음 → _vcs_state() 는 'none' 반환."""
    p = tmp_path / "svn_repo"
    (p / "plugins").mkdir(parents=True)
    (p / ".svn").mkdir()
    state = _run_vcs_state(p)
    # _vcs_state 는 .git 만 체크하고 .svn 은 무시 → none
    assert state == "none", f"Expected 'none' (.svn 폴더만), got '{state}'"


def test_hook_pre_install_lock_multiple_calls_same_repo(tmp_path):
    """훅 반복 호출: 같은 저장소에 다중 install 시도."""
    p = _repo_git(tmp_path)
    INSTALL = json.dumps({"tool_input": {"command": "bash install.bat"}})
    
    # 첫 호출: clean repo 는 통과
    out1 = _run("pre-install-lock.sh", p, INSTALL).strip()
    assert out1 == "", f"Step 1: Expected empty, got '{out1}'"
    
    # 미커밋 추가
    (p / "new.txt").write_text("y", encoding="utf-8")
    
    # 두 호출: 모두 차단
    out2 = _run("pre-install-lock.sh", p, INSTALL)
    out3 = _run("pre-install-lock.sh", p, INSTALL)
    assert '"decision":"block"' in out2, f"Step 2: Expected block, got '{out2}'"
    assert '"decision":"block"' in out3, f"Step 3: Expected block, got '{out3}'"


def test_hook_check_infra_sync_no_infra_change(tmp_path):
    """훅: plugins 없이 다른 파일만 변경 → 통과."""
    p = tmp_path / "sub"
    p.mkdir()
    (p / "README.md").write_text("x\n", encoding="utf-8")
    (p / ".git").mkdir()
    _git(p, "init", "-q")
    _git(p, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    _git(p, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init")
    out = _run("check-infra-sync.sh", p).strip()
    assert out == "", f"Expected empty (no plugins), got '{out}'"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


def test_real_git_worktree_is_git_not_unknown(tmp_path):
    """77cb0add 판정: 정상 git worktree(`git worktree add` · .git 파일 + 유효 gitdir) 와 가짜 .git 파일 구분 —
    정상 worktree 는 git 으로 판정돼야 한다 (서브에이전트 2차 시험은 가짜 gitdir 로만 시험해 이 축을 빠뜨림)."""
    main = _repo_git(tmp_path)
    wt = tmp_path / "wt"
    subprocess.run(["git", "-C", str(main), "worktree", "add", "-q", str(wt)], check=True, capture_output=True)
    assert (wt / ".git").is_file()
    assert _run_vcs_state(wt) == "git"
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(wt))
    for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE"):
        env.pop(k, None)
    r = subprocess.run([BASH, str(HOOKS / "check-infra-sync.sh")], cwd=str(wt), capture_output=True, env=env, timeout=60)
    assert r.returncode == 0 and "[미측정]" not in r.stdout.decode("utf-8", "replace")
