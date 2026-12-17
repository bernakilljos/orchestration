"""R375 b21c6162 (12-13 remaining-12 판정): 비Git·Git 조회 실패를 «변경 0 = 정상» 으로 오인하던 훅 2곳.

pre-install-lock.sh:33 · check-infra-sync.sh:13 — 종전엔 git 명령이 실패해도 출력 0줄을 «미커밋 0 / 변경 없음» 으로 세어 통과.
기대: Git 아님 = 해당 없음(통과) · Git 인데 조회 실패 = 미측정(정상으로 보지 않음) · 정상 Git = 기존 동작 그대로.
"""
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
pytestmark = pytest.mark.skipif(not BASH or not shutil.which("git"), reason="bash·git 없음")


def _run(hook: str, proj: Path, stdin: str = "") -> str:
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj))
    for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE"):
        env.pop(k, None)
    r = subprocess.run([BASH, str(HOOKS / hook)], input=stdin.encode("utf-8"), cwd=str(proj),
                       capture_output=True, timeout=60, env=env)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    return r.stdout.decode("utf-8", "replace")


def _git(proj: Path, *a):
    subprocess.run(["git", "-C", str(proj), *a], check=True, capture_output=True, timeout=60)


def _repo(tmp_path: Path) -> Path:
    p = tmp_path / "kit"
    (p / "plugins").mkdir(parents=True)
    (p / ".claude" / "hooks").mkdir(parents=True)
    (p / "README.md").write_text("x\n", encoding="utf-8")
    _git(p, "init", "-q")
    _git(p, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    _git(p, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init")
    return p


def _break_index(p: Path):
    (p / ".git" / "index").write_bytes(b"DIRC\x00\x00\x00\x02broken")   # 깨진 인덱스 → git status·diff --cached 실패


INSTALL = json.dumps({"tool_input": {"command": "bash install.bat"}})


def test_pre_install_lock_nongit_is_not_applicable(tmp_path):
    p = tmp_path / "plain"
    p.mkdir()
    assert _run("pre-install-lock.sh", p, INSTALL).strip() == ""


def test_pre_install_lock_clean_git_passes_and_dirty_blocks(tmp_path):
    p = _repo(tmp_path)
    assert _run("pre-install-lock.sh", p, INSTALL).strip() == ""
    (p / "new.txt").write_text("y", encoding="utf-8")
    out = _run("pre-install-lock.sh", p, INSTALL)
    assert '"decision":"block"' in out and "uncommitted 변경 1 건" in out


def test_pre_install_lock_git_status_failure_is_unmeasured_block(tmp_path):
    p = _repo(tmp_path)
    _break_index(p)
    out = _run("pre-install-lock.sh", p, INSTALL)
    assert '"decision":"block"' in out and "미측정" in out


def test_check_infra_sync_nongit_is_silent(tmp_path):
    p = tmp_path / "plain"
    (p / "plugins").mkdir(parents=True)
    assert _run("check-infra-sync.sh", p).strip() == ""


def test_check_infra_sync_git_diff_failure_reports_unmeasured(tmp_path):
    p = _repo(tmp_path)
    _break_index(p)
    assert "[미측정]" in _run("check-infra-sync.sh", p)


def test_check_infra_sync_normal_warn_kept(tmp_path):
    p = _repo(tmp_path)
    (p / ".claude" / "hooks" / "h.sh").write_text("x", encoding="utf-8")
    _git(p, "add", "-A")
    assert "guide.txt-setup 미갱신" in _run("check-infra-sync.sh", p)


def _break_repo(p: Path):
    (p / ".git" / "HEAD").write_text("garbage\n", encoding="utf-8")       # rev-parse 자체 실패 (손상 저장소)


def test_pre_install_lock_revparse_failure_is_unknown_not_none(tmp_path):
    """6b482634 판정: rev-parse 실패(손상 .git·권한)를 NONE(통과)으로 보던 분기 → UNKNOWN(미측정 차단)."""
    p = _repo(tmp_path)
    _break_repo(p)
    out = _run("pre-install-lock.sh", p, INSTALL)
    assert '"decision":"block"' in out and "rev-parse 실패" in out


def test_check_infra_sync_revparse_failure_is_unknown_not_none(tmp_path):
    p = _repo(tmp_path)
    _break_repo(p)
    assert "[미측정]" in _run("check-infra-sync.sh", p)


# --- 반례 테스트: git binary 불가 / cd 실패 (R375 b21c 추가 · 2026-12-14) ---

_GIT_NAMES = ("git", "git.exe")


def _shadow_without_git(d: str, into: Path) -> str:
    """git 이 든 PATH 폴더의 «git 만 뺀» 사본(심볼릭 링크 모음)을 만든다.
    T11(12-17) CI 실측: Linux 는 git 이 /usr/bin 에 cat·ls·grep 과 함께 있어 폴더째 빼면 훅 8행 `cat` 부터
    «command not found»(rc 127) — 시험하려던 «git 없음» 이 아니라 «coreutils 없음» 이 됐다. Windows(Git for Windows)는
    git 폴더와 coreutils 폴더가 달라 폴더째 빼도 됐다 → POSIX 에서만 사본으로 바꿔 같은 조건(git 만 없음)을 만든다."""
    into.mkdir(parents=True, exist_ok=True)
    for ent in os.scandir(d):
        if ent.name in _GIT_NAMES:
            continue
        try:
            os.symlink(ent.path, into / ent.name)
        except OSError:
            pass                                   # 같은 이름·깨진 항목은 건너뜀 (git 이 아닌 도구 하나가 빠질 뿐)
    return str(into)


def _nogit_env(proj: Path) -> dict:
    """PATH 에서 git 만 뺀다 (bash·coreutils 는 유지 · 경로 하드코딩 X)."""
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj))
    for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE"):
        env.pop(k, None)
    keep, seen = [], {}
    for d in env.get("PATH", "").split(os.pathsep):
        if not d:
            continue
        if not any((Path(d) / n).exists() for n in _GIT_NAMES):
            keep.append(d)
        elif os.name == "posix":
            real = os.path.realpath(d)             # /bin → /usr/bin 같은 겹침은 사본 1개
            if real not in seen:
                seen[real] = _shadow_without_git(real, proj.parent / f"nogit-path-{len(seen)}")
                keep.append(seen[real])
    env["PATH"] = os.pathsep.join(keep)
    return env


def _run_env(hook: str, proj: Path, env: dict, stdin: str = "") -> str:
    r = subprocess.run([BASH, str(HOOKS / hook)], input=stdin.encode("utf-8"), cwd=str(proj),
                       capture_output=True, timeout=60, env=env)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    return r.stdout.decode("utf-8", "replace")


def test_pre_install_lock_git_missing_with_repo_is_unknown_not_none(tmp_path):
    """git 실행 불가 + .git 있음 = Git 저장소인데 못 읽음 → 미측정 차단 (종전: command -v git 실패 시 VCS=none 통과)."""
    p = _repo(tmp_path)
    env = _nogit_env(p)
    assert subprocess.run([BASH, "-c", "command -v git"], env=env, capture_output=True).returncode != 0
    out = _run_env("pre-install-lock.sh", p, env, INSTALL)
    assert '"decision":"block"' in out and "git 명령을 찾을 수 없음" in out and "미측정" in out
    assert _run_env("check-infra-sync.sh", p, env).count("[미측정]") == 1


def test_git_missing_without_repo_stays_none(tmp_path):
    """git 실행 불가 + 조상 어디에도 .git 없음 = 실제 NONE 유지 (Git 없는 PC 의 비Git 폴더를 막지 않음)."""
    p = tmp_path / "plain"
    (p / "plugins").mkdir(parents=True)
    env = _nogit_env(p)
    assert _run_env("pre-install-lock.sh", p, env, INSTALL).strip() == ""
    assert _run_env("check-infra-sync.sh", p, env).strip() == ""


def test_ancestor_listing_failure_is_unknown_not_none(tmp_path):
    """상위 폴더 목록 조회 실패(권한 등) = .git 유무를 모름 → UNKNOWN (종전 [ -e ] 는 부모를 못 읽어도 «없음»).
    Windows 에서 권한 박탈은 재현이 불안정해 ls 를 감싼 PATH 앞 shim 으로 그 폴더 조회만 실패시킨다."""
    p = tmp_path / "plain"
    (p / "plugins").mkdir(parents=True)
    shim = tmp_path / "shim"
    shim.mkdir()
    real_ls = shutil.which("ls")
    target = subprocess.run([BASH, "-c", "cd \"$1\" && pwd -P", "_", str(tmp_path)], capture_output=True,
                            text=True).stdout.strip()
    (shim / "ls").write_text(
        "#!/bin/bash\nfor a in \"$@\"; do [ \"$a\" = \"%s\" ] && exit 2; done\nexec \"%s\" \"$@\"\n"
        % (target, Path(real_ls).as_posix()), encoding="utf-8", newline="\n")
    os.chmod(shim / "ls", 0o755)
    base = dict(os.environ, CLAUDE_PROJECT_DIR=str(p))
    for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE"):
        base.pop(k, None)
    assert _run_env("check-infra-sync.sh", p, base).strip() == ""                 # shim 없음 = NONE
    env = dict(base, PATH=str(shim) + os.pathsep + base["PATH"])
    assert "[미측정]" in _run_env("check-infra-sync.sh", p, env)
    out = _run_env("pre-install-lock.sh", p, env, INSTALL)
    assert '"decision":"block"' in out and "미측정" in out


def test_pre_install_lock_cd_failure_is_unknown_not_none(tmp_path):
    """$PROJECT 경로 접근 불가일 때: VCS=none 으로 통과하는 버그 → UNKNOWN 으로 차단 고정.
    존재하지 않는 경로를 CLAUDE_PROJECT_DIR 로 설정."""
    nonexistent = tmp_path / "does_not_exist"
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(nonexistent))
    for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE"):
        env.pop(k, None)
    r = subprocess.run([BASH, str(HOOKS / "pre-install-lock.sh")], input=INSTALL.encode("utf-8"),
                       cwd=str(tmp_path), capture_output=True, timeout=60, env=env)
    assert r.returncode == 0
    out = r.stdout.decode("utf-8", "replace")
    # cd 실패이므로 decision=block 이고 미측정 메시지
    assert '"decision":"block"' in out and "접근 불가" in out and "미측정" in out


def test_check_infra_sync_cd_failure_is_unmeasured_not_silent(tmp_path):
    """R375 b21c 보완 (54dc28f8 판정): check-infra-sync.sh 진입점 접근 실패 = 미측정 표시 (종전: cd || exit 0 조용히 종료)."""
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path / "does_not_exist"))
    for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE"):
        env.pop(k, None)
    out = _run_env("check-infra-sync.sh", tmp_path, env)
    assert out.count("[미측정]") == 1 and "접근 불가" in out


def test_check_infra_sync_accessible_non_kit_stays_silent(tmp_path):
    """접근 가능하지만 plugins 없는 하위 프로젝트 = 해당 없음 (조용히 통과 유지)."""
    p = tmp_path / "sub"
    p.mkdir()
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(p))
    assert _run_env("check-infra-sync.sh", p, env).strip() == ""


def test_8701_check_infra_sync_project_listing_failure_is_unmeasured(tmp_path):
    """8701ada5 판정: plugins 접근 오류와 부재를 [ -d ] 하나로 섞지 않는다 — 프로젝트 폴더 목록 조회 실패 = 미측정."""
    p = tmp_path / "kit"
    (p / "plugins").mkdir(parents=True)
    shim = tmp_path / "shim"
    shim.mkdir()
    real_ls = shutil.which("ls")
    (shim / "ls").write_text("#!/bin/bash\n[ \"$1\" = \"-A\" ] && [ \"$2\" = \".\" ] && exit 2\nexec \"%s\" \"$@\"\n"
                             % Path(real_ls).as_posix(), encoding="utf-8", newline="\n")
    os.chmod(shim / "ls", 0o755)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(p))
    for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE"):
        env.pop(k, None)
    env["PATH"] = str(shim) + os.pathsep + env["PATH"]
    out = _run_env("check-infra-sync.sh", p, env)
    assert "[미측정]" in out and "목록 조회 실패" in out
