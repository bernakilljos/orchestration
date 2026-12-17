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


LOOKUP = [".claude/scripts/run-official-features-check.bat", ".claude/scripts/hourly-report.bat", ".claude/scripts/external-trends-sync.bat",
          ".claude/scripts/daily-cleanup.bat", "setup/modules/12-kit-sync.bat"]


def _lookup_block(rel: str) -> str:
    """배치에서 bash 를 찾는 부분만 (실제 정리·보고·설치는 실행하지 않는다)."""
    text = (ROOT / rel).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    start = text.index('set "BASH_EXE="')
    end = text.index("if not defined BASH_EXE (", text.index("if not defined BASH_EXE (", start) + 1)
    return text[start:end]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 배치")
@pytest.mark.parametrize("rel", LOOKUP)
@pytest.mark.parametrize("where", ["System32", "WindowsApps", "진짜"])
def test_wsl_stub_is_not_taken_as_bash(tmp_path, rel, where):
    """12-18 필수 Windows CI 실측: Git 을 못 찾으면 System32 의 WSL 안내용 bash.exe 를 골라 «bash 없음» 기록도 없이 실패했다."""
    real = os.environ.get("SystemRoot", r"C:\Windows")
    win, local = tmp_path / "Win", tmp_path / "Local"
    stub = {"System32": win / "System32", "WindowsApps": local / "Microsoft" / "WindowsApps", "진짜": tmp_path / "my tools"}[where]
    stub.mkdir(parents=True)
    shutil.copy(Path(real) / "System32" / "where.exe", stub / "bash.exe")
    bat = tmp_path / "t.bat"
    bat.write_text("@echo off\nchcp 65001 >nul\n"
                   f'set "PROGRAMFILES={tmp_path}\\x"\nset "PROGRAMFILES(X86)={tmp_path}\\x"\nset "LOCALAPPDATA={local}"\n'
                   f'set "SystemRoot={win}"\n' + _lookup_block(rel) + "\necho [%BASH_EXE%]\n", encoding="utf-8", newline="\r\n")
    r = _bat(bat, env={**_env(tmp_path), "PATH": f"{stub};{real}\\System32;{real}"})
    got = r.stdout.decode("utf-8", "replace").strip().splitlines()[-1]
    if where == "진짜":
        assert got.lower() in (f"[{stub / 'bash.exe'}]".lower(), "[bash.exe]"), got
    else:
        # 장비에 진짜 WSL 껍데기가 있으면 그 폴더는 여기서 바꾼 SystemRoot 밖이라 따로 허용하지 않고 이름만 본다
        assert str(stub).lower() not in got.lower() and got != "[bash.exe]", got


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
