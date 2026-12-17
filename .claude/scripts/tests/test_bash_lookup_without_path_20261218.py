"""12-18 실측(a3137f0e 환경 의존성): 예약 실행의 PATH 에는 Git\\cmd 만 있고 bash 가 없어 매일 09시 공식 기능 점검이 종료 1 로 끝났다.
bash 를 찾는 배치 파일은 Git 설치 폴더를 먼저 본다. 실제 점검·설치 대신 임시 프로젝트의 가짜 스크립트만 실행한다."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CHECK = ROOT / ".claude" / "scripts" / "run-official-features-check.bat"
SYNC = ROOT / "setup" / "modules" / "12-kit-sync.bat"
_GIT = [Path(os.environ.get(k) or "?") / sub / "bin" / "bash.exe"
        for k, sub in (("PROGRAMFILES", "Git"), ("PROGRAMFILES(X86)", "Git"), ("LOCALAPPDATA", "Programs/Git"))]
windows_git = pytest.mark.skipif(sys.platform != "win32" or not any(p.is_file() for p in _GIT), reason="Windows + 기본 폴더의 Git 필요")


def _env(home: Path, **over) -> dict:
    """예약 실행과 같은 PATH (Windows 폴더만 · bash 없음)."""
    win = os.environ.get("SystemRoot", r"C:\Windows")
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("PATH", "CLAUDE_PROJECT_DIR", "MSYSTEM")}
    env.update({"PATH": f"{win}\\System32;{win}", "USERPROFILE": str(home), **over})
    assert shutil.which("bash.exe", path=env["PATH"]) is None or "System32" in str(shutil.which("bash.exe", path=env["PATH"]))
    return env


def _bat(path: Path, *args, env):
    return subprocess.run([str(path), *args], env=env, capture_output=True, timeout=120, stdin=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _project(tmp_path: Path, rc: int = 0) -> Path:
    p = tmp_path / "대상 폴더"                        # 공백·한글 경로
    s = p / ".claude" / "scripts"
    s.mkdir(parents=True)
    shutil.copy(CHECK, s / CHECK.name)
    for name in ("check-official-features.sh", "sync-plugins.sh"):
        (s / name).write_text(f"#!/usr/bin/env bash\necho ran > \"{name}.ran\"\necho Summary ok\nexit {rc}\n", encoding="utf-8", newline="\n")
    return p


@windows_git
@pytest.mark.parametrize("rc", [0, 7])
def test_official_check_runs_without_bash_on_path_and_keeps_exit_code(tmp_path, rc):
    p = _project(tmp_path, rc)
    r = _bat(p / ".claude" / "scripts" / CHECK.name, env=_env(tmp_path))
    assert r.returncode == rc, r.stdout + r.stderr
    assert (p / "check-official-features.sh.ran").is_file()


@windows_git
def test_official_check_without_any_bash_fails_and_leaves_a_log(tmp_path):
    p = _project(tmp_path)
    none = str(tmp_path / "없음")
    r = _bat(p / ".claude" / "scripts" / CHECK.name,
             env=_env(tmp_path, PROGRAMFILES=none, ProgramW6432=none, LOCALAPPDATA=none, **{"PROGRAMFILES(X86)": none}))
    if (p / "check-official-features.sh.ran").is_file():
        pytest.skip("Windows 가 PROGRAMFILES 를 원래 값으로 되돌림 — bash 없는 조건을 만들지 못함")
    assert r.returncode == 1 and b"bash not found" in r.stdout
    assert b"bash.exe not found" in (p / ".claude" / "logs" / "check-official-features.log").read_bytes()


@windows_git
def test_kit_sync_module_runs_without_bash_on_path(tmp_path):
    p = _project(tmp_path)
    r = _bat(SYNC, str(p), env=_env(tmp_path / "home"))
    assert (p / "sync-plugins.sh.ran").is_file(), r.stdout + r.stderr
    assert b"Summary ok" in r.stdout


def test_every_batch_that_looks_for_bash_checks_the_git_folder():
    bats = [f for d in (ROOT / ".claude" / "scripts", ROOT / "setup", ROOT / "plugins") for f in d.rglob("*.bat")]
    looking = [f for f in [*bats, *ROOT.glob("*.bat")] if re.search(r"(?i)\bwhere(\.exe)?\s+bash", f.read_text(encoding="utf-8", errors="replace"))]
    assert len(looking) >= 5, looking                  # 0건 통과 방지
    missing = [f.name for f in looking if r"\Git\bin\bash.exe" not in f.read_text(encoding="utf-8", errors="replace")]
    assert missing == []
