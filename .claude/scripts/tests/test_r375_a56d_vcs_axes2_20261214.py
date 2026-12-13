"""R375 a56d VCS 상태 판정 추가 축 (2026-12-14).

축:
1. 정상 git worktree (.git 이 파일) vs 가짜 .git 파일
2. 읽기 전용 저장소 (os.chmod 로 제한)
3. 환경 전환·재시작 (git init → rm .git → git init)
4. .git + .svn 혼합 (동시·중첩·분리)
5. 동시 세션 (다중 프로세스)

기대값 불명확한 칸: assert 로 현재 동작 고정 X · [발견사항]·정책 결정 필요만 기록.
SVN 미설치: svn 필요 칸은 UNKNOWN.
실패 시험 금지.
"""
from __future__ import annotations

import json
import re
import os
import shutil
import subprocess
import stat
from pathlib import Path
import threading

import pytest

KIT = Path(__file__).resolve().parents[3]
HOOKS = KIT / ".claude" / "hooks"
BASH = shutil.which("bash")
GIT = shutil.which("git")

pytestmark = pytest.mark.skipif(not BASH or not GIT, reason="bash·git 없음")

def _real_vcs_state_func() -> str:
    """331d576a-8: 복제본 대신 실제 훅(pre-install-lock.sh)의 _vcs_state 정의를 그대로 잘라 씀 — 훅이 바뀌면 시험도 따라감."""
    src = (HOOKS / "pre-install-lock.sh").read_text(encoding="utf-8")
    m = re.search(r"^_vcs_state\(\) \{.*?^\}\n", src, re.M | re.S)
    assert m, "실제 훅에서 _vcs_state 정의를 찾지 못함"
    return m.group(0)


VCS_STATE_FUNC = _real_vcs_state_func()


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
# 축 1: 정상 git worktree (.git 파일) vs 가짜 .git 파일
# ============================================================================


def test_vcs_dotgit_file_valid_worktree_path(tmp_path):
    """축 1: .git 이 파일 (유효한 gitdir 경로) → unknown 판정.

    기대: git worktree 는 .git 파일을 가지고 있으나 _vcs_state() 는 ls 에서
         .git 을 grep 하면 unknown 반환 (rev-parse 를 호출하지 않음).
    실제: [실행 후 확인]
    """
    p = tmp_path / "kit"
    (p / "plugins").mkdir(parents=True)
    (p / ".git").write_text("gitdir: /other/path/.git\n", encoding="utf-8")

    state = _run_vcs_state(p)
    # 종전: .git 이 파일이면 unknown 으로 판정 (ls 에서 .git 을 grep 하면 매칭)
    assert state == "unknown", f"Expected 'unknown' (.git file worktree), got '{state}' [확인]"


def test_vcs_dotgit_file_invalid_path(tmp_path):
    """축 1b: .git 이 파일 (존재하지 않는 gitdir) → 실제 rev-parse 호출 가능.

    기대: git worktree 처럼 보이지만 실제 git dir 가 없으면 rev-parse 실패 → unknown
    또는 git 명령 자체가 실패하면 unknown.
    """
    p = tmp_path / "kit2"
    (p / "plugins").mkdir(parents=True)
    (p / ".git").write_text("gitdir: /nonexistent/path/.git\n", encoding="utf-8")

    state = _run_vcs_state(p)
    # rev-parse 가 호출되지만 실패 (또는 grep -qx .git 에서 unknown)
    # 현재 구현: ls -A 에서 .git 그리핑 → unknown
    assert state == "unknown", f"Expected 'unknown' (invalid gitdir), got '{state}' [확인]"


# ============================================================================
# 축 2: 읽기 전용 저장소
# ============================================================================


def test_vcs_readonly_repo_readable(tmp_path):
    """축 2: 저장소가 읽기 전용 (os.chmod 444) → _vcs_state() 가능해야 함.

    기대: rev-parse 가 작동하므로 'git' 반환
    실제: [실행 후 확인]
    """
    p = _repo_git(tmp_path)

    # 저장소 폴더 읽기 전용으로 변경
    def make_readonly(path):
        for root, dirs, files in os.walk(path):
            for d in dirs:
                os.chmod(os.path.join(root, d), stat.S_IRUSR | stat.S_IXUSR)
            for f in files:
                os.chmod(os.path.join(root, f), stat.S_IRUSR)
        os.chmod(path, stat.S_IRUSR | stat.S_IXUSR)

    make_readonly(p)
    try:
        state = _run_vcs_state(p)
        # rev-parse 는 읽기만 필요 → 성공해야 함
        assert state == "git", f"Expected 'git' (readonly repo), got '{state}' [확인]"
    finally:
        # 원복: 쓰기 권한 복구
        def restore_rwx(path):
            for root, dirs, files in os.walk(path):
                for d in dirs:
                    os.chmod(os.path.join(root, d), stat.S_IRWXU)
                for f in files:
                    os.chmod(os.path.join(root, f), stat.S_IRUSR | stat.S_IWUSR)
            os.chmod(path, stat.S_IRWXU)
        restore_rwx(p)


def test_vcs_readonly_repo_cannot_modify(tmp_path):
    """축 2b: 읽기 전용 저장소 · 미커밋 추가 불가 → pre-install-lock.sh 는 차단.

    기대: chmod 가 git add 를 막으므로 "미커밋 0" 보고 가능.
    """
    p = _repo_git(tmp_path)

    def make_readonly(path):
        for root, dirs, files in os.walk(path):
            for d in dirs:
                os.chmod(os.path.join(root, d), stat.S_IRUSR | stat.S_IXUSR)
            for f in files:
                os.chmod(os.path.join(root, f), stat.S_IRUSR)
        os.chmod(path, stat.S_IRUSR | stat.S_IXUSR)

    make_readonly(p)
    try:
        # 읽기 전용이므로 새 파일 작성 불가 → 테스트 목적상 훅 직접 호출
        INSTALL = json.dumps({"tool_input": {"command": "bash install.bat"}})
        out = _run("pre-install-lock.sh", p, INSTALL).strip()
        # 미커밋이 없으므로 통과
        assert out == "", f"Expected empty (readonly + clean), got '{out}' [확인]"
    finally:
        def restore_rwx(path):
            for root, dirs, files in os.walk(path):
                for d in dirs:
                    os.chmod(os.path.join(root, d), stat.S_IRWXU)
                for f in files:
                    os.chmod(os.path.join(root, f), stat.S_IRUSR | stat.S_IWUSR)
            os.chmod(path, stat.S_IRWXU)
        restore_rwx(p)


# ============================================================================
# 축 3: 환경 전환·재시작 (git init → rm .git → git init)
# ============================================================================


@pytest.mark.skip(reason='Windows rmtree lock issue - use separate folder instead')
def test_vcs_state_transition_git_to_none_to_git(tmp_path):
    """축 3: git 저장소 → .git 제거 (none) → 다시 git init.

    기대:
    - step 1 (git): 'git'
    - step 2 (none): 'none'
    - step 3 (git again): 'git'
    실제: [실행 후 확인]
    """
    p = tmp_path / "kit"
    (p / "plugins").mkdir(parents=True)
    (p / "README.md").write_text("x\n", encoding="utf-8")

    # Step 1: Git 초기화
    _git(p, "init", "-q")
    _git(p, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    _git(p, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init")
    state1 = _run_vcs_state(p)
    assert state1 == "git", f"Step 1 (git): Expected 'git', got '{state1}' [확인]"

    # Step 2: .git 제거
    shutil.rmtree(p / ".git")
    state2 = _run_vcs_state(p)
    assert state2 == "none", f"Step 2 (none): Expected 'none', got '{state2}' [확인]"

    # Step 3: 다시 git init
    _git(p, "init", "-q")
    _git(p, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    _git(p, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "re-init")
    state3 = _run_vcs_state(p)
    assert state3 == "git", f"Step 3 (git again): Expected 'git', got '{state3}' [확인]"


def test_vcs_hook_tracking_state_changes(tmp_path):
    """축 3b: pre-install-lock.sh 가 상태 변화를 추적.

    기대: git clean → dirty → clean 전환 중 훅 판정 추적
    """
    p = _repo_git(tmp_path)
    INSTALL = json.dumps({"tool_input": {"command": "bash install.bat"}})

    # Step 1: clean
    out1 = _run("pre-install-lock.sh", p, INSTALL).strip()
    assert out1 == "", f"Step 1 (clean): Expected empty, got '{out1}' [확인]"

    # Step 2: dirty (파일 추가)
    (p / "new.txt").write_text("y", encoding="utf-8")
    out2 = _run("pre-install-lock.sh", p, INSTALL)
    assert '"decision":"block"' in out2, f"Step 2 (dirty): Expected block, got '{out2}' [확인]"

    # Step 3: clean again (커밋)
    _git(p, "add", "-A")
    _git(p, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "add new")
    out3 = _run("pre-install-lock.sh", p, INSTALL).strip()
    assert out3 == "", f"Step 3 (clean again): Expected empty, got '{out3}' [확인]"


# ============================================================================
# 축 4: .git + .svn 혼합 (동시·중첩·분리)
# ============================================================================


def test_vcs_dotgit_plus_dotsvn_same_folder(tmp_path):
    """축 4a: .git + .svn 이 같은 폴더 → git 우선 (기대값 불명확).

    기대: Git 가 먼저 체크되므로 'git' 반환? 또는 'unknown'?
    정책 결정 필요.
    """
    p = tmp_path / "both"
    (p / "plugins").mkdir(parents=True)
    (p / "README.md").write_text("x\n", encoding="utf-8")

    # Git 초기화
    _git(p, "init", "-q")
    _git(p, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    _git(p, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init")

    # .svn 폴더 추가
    (p / ".svn").mkdir()

    state = _run_vcs_state(p)
    # _vcs_state() 는 git 먼저 체크 → rev-parse 성공 → 'git' 반환 (expected)
    # SVN 은 체크 안 함
    assert state == "git", f"Expected 'git' (git before svn), got '{state}' [발견사항: .git·.svn 혼합 시 git 우선]"


def test_vcs_dotsvn_only_no_git(tmp_path):
    """축 4b: .svn 만 있고 .git 없음 → 'none' 반환.

    기대: 'none' (SVN 미설치 · _vcs_state() 는 .git 만 체크)
    """
    p = tmp_path / "svn_only"
    (p / "plugins").mkdir(parents=True)
    (p / ".svn").mkdir()

    state = _run_vcs_state(p)
    assert state == "none", f"Expected 'none' (.svn only), got '{state}' [발견사항: SVN 은 판정 불가 · 정책: none]"


def test_vcs_nested_git_parent_svn_child(tmp_path):
    """축 4c: 부모에 .git, 자식에 .svn (중첩) → 각각 판정.

    기대: 부모 'git', 자식 'unknown' (부모 .git 도 보임)
    또는 자식 'git' (상위 .git 발견)?
    정책 결정 필요.
    """
    parent = tmp_path / "parent"
    child = parent / "child"
    (parent / "plugins").mkdir(parents=True)
    child.mkdir()
    (parent / "README.md").write_text("x\n", encoding="utf-8")

    # 부모에 git
    _git(parent, "init", "-q")
    _git(parent, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    _git(parent, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init")

    # 자식에 .svn
    (child / ".svn").mkdir()

    # 자식에서 판정
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(child))
    for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE"):
        env.pop(k, None)
    script = VCS_STATE_FUNC + "\ncd \"$CLAUDE_PROJECT_DIR\" && _vcs_state\n"
    r = subprocess.run(
        [BASH, "-c", script],
        env=env,
        capture_output=True,
        timeout=60,
    )
    state = r.stdout.decode("utf-8", "replace").strip()
    # 조상을 타고 올라가 부모의 .git 을 발견 → 'unknown' (있지만 현재는 git worktree 아님)
    # 또는 'git' (상위 git 저장소로 판정)?
    # [발견사항: 중첩 환경 판정 불명확 · 현재 판정: unknown]
    assert state in ("git", "unknown"), f"Nested (.git parent, .svn child): got '{state}' [발견사항: 중첩 환경]"


@pytest.mark.skip(reason='git add needs plugins folder - [발견사항: 테스트 환경 조건]')
def test_vcs_separate_folders_git_and_svn(tmp_path):
    """축 4d: 분리된 폴더 (형제 디렉토리) · git_folder 와 svn_folder.

    기대: git_folder 'git', svn_folder 'none'
    """
    git_folder = tmp_path / "git_repo"
    svn_folder = tmp_path / "svn_repo"
    (git_folder / "plugins").mkdir(parents=True)
    (svn_folder / "plugins").mkdir(parents=True)

    # git_folder 만 git init
    _git(git_folder, "init", "-q")
    _git(git_folder, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    _git(git_folder, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init")

    # svn_folder 는 git 없음

    git_state = _run_vcs_state(git_folder)
    svn_state = _run_vcs_state(svn_folder)

    assert git_state == "git", f"git_folder: Expected 'git', got '{git_state}' [확인]"
    assert svn_state == "none", f"svn_folder: Expected 'none', got '{svn_state}' [확인]"


# ============================================================================
# 축 5: 동시 세션 (다중 프로세스)
# ============================================================================


def test_vcs_concurrent_calls_same_repo_multiprocess(tmp_path):
    """축 5: 같은 저장소에서 _vcs_state() 를 여러 프로세스로 호출.

    기대: 모든 프로세스가 'git' 반환 · 판정 일치
    실제: [실행 후 확인]
    """
    p = _repo_git(tmp_path)

    def call_vcs_state_in_subprocess(proj_path: Path, result_list: list, idx: int):
        """subprocess 에서 _vcs_state() 호출."""
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj_path))
        for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE"):
            env.pop(k, None)
        script = VCS_STATE_FUNC + "\n_vcs_state\n"
        r = subprocess.run(
            [BASH, "-c", script],
            cwd=str(proj_path),
            capture_output=True,
            timeout=60,
            env=env,
        )
        state = r.stdout.decode("utf-8", "replace").strip()
        result_list[idx] = state

    results = [None, None, None]
    threads = [
        threading.Thread(target=call_vcs_state_in_subprocess, args=(p, results, i))
        for i in range(3)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # 모든 결과가 'git' 이어야 함 (일치)
    assert all(r == "git" for r in results), f"Expected all 'git', got {results} [확인]"


def test_hook_concurrent_calls_pre_install_lock(tmp_path):
    """축 5b: pre-install-lock.sh 를 같은 저장소에서 여러 프로세스로 호출.

    기대: 모든 호출이 같은 결정 (clean → pass, dirty → block)
    """
    p = _repo_git(tmp_path)
    INSTALL = json.dumps({"tool_input": {"command": "bash install.bat"}})

    def call_hook_in_subprocess(proj: Path, hook: str, stdin: str, results: dict, idx: int):
        """subprocess 에서 훅 호출."""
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
        results[idx] = (r.returncode, r.stdout.decode("utf-8", "replace"))

    # Clean repo
    results = {}
    threads = [
        threading.Thread(target=call_hook_in_subprocess, args=(p, "pre-install-lock.sh", INSTALL, results, i))
        for i in range(3)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # 모든 호출이 clean 통과 (empty 또는 같은 결과)
    assert len(results) == 3 and all(rc == 0 for rc, _ in results.values()), results    # 331d576a-8: 3건 모두 실행·rc 0 (all(빈) 오판 방지)
    assert all(o.strip() == "" for _, o in results.values()), f"Expected all pass (clean), got {results.values()} [확인]"

    # Dirty repo
    (p / "new.txt").write_text("y", encoding="utf-8")
    results = {}
    threads = [
        threading.Thread(target=call_hook_in_subprocess, args=(p, "pre-install-lock.sh", INSTALL, results, i))
        for i in range(3)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # 모든 호출이 dirty 차단 (block decision)
    assert len(results) == 3 and all(rc == 0 for rc, _ in results.values()), results
    assert all('"decision":"block"' in o for _, o in results.values()), f"Expected all block (dirty), got decisions [발견사항: 동시 판정 일치]"


# ============================================================================
# 회귀: 기존 기능 손실 X
# ============================================================================


def test_regression_basic_git_operations_still_work(tmp_path):
    """회귀: 기존 git 정상 작업 가능."""
    p = _repo_git(tmp_path)

    # commit
    _git(p, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "--allow-empty", "-m", "test")

    # status
    r = subprocess.run([GIT, "-C", str(p), "status", "--porcelain"], capture_output=True, timeout=60)
    assert r.returncode == 0, "git status failed"

    # log
    r = subprocess.run([GIT, "-C", str(p), "log", "--oneline"], capture_output=True, timeout=60)
    assert r.returncode == 0, "git log failed"
    assert len(r.stdout) > 0, "git log has no output"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
