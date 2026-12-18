# -*- coding: utf-8 -*-
"""R375 5b3bc151 — 설치 모듈의 예약 작업 등록이 실패해도 기존 작업이 남고, 설치 연쇄가 끊기지 않는다.

실제 예약 작업은 건드리지 않는다: 모듈 복사본의 schtasks 호출을 파일로 흉내 낸 대역으로 바꿔 cmd 로 실행한다.
2026-12-17 실측: 삭제 → 등록 순서라 등록 실패 시 기존 작업이 사라졌고, 15-auto-dev 는 훅 생성 블록의 괄호 때문에
rc 255 로 죽어 부모(setup.bat)의 다음 단계까지 실행되지 않았다.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows 설치 모듈 전용")

M15 = "setup/modules/15-auto-dev.bat"
M18 = "setup/modules/18-daily-artifact-refresh.bat"
M19 = "setup/modules/19-webtech-sync.bat"
WATCHDOG = ".claude/scripts/external-watchdog-register.bat"
ALL = [M15, M18, M19, WATCHDOG]

# 등록 뒤 후처리(배터리 설정·숨김 실행)는 기존 작업의 설정과 실행 명령을 바꾼다 — 불렸는지 기록하는 대역
POST = """@echo off
echo POST>> "%ORCH_FAKE_TASK%.post"
exit /b 0
"""
STUB = """@echo off
if /i "%~1"=="/delete" del "%ORCH_FAKE_TASK%" >nul 2>&1 & exit /b 0
if /i "%~1"=="/create" if "%ORCH_FAKE_FAIL%"=="1" exit /b 1
if /i "%~1"=="/create" echo NEW> "%ORCH_FAKE_TASK%"& exit /b 0
if exist "%ORCH_FAKE_TASK%" exit /b 0
exit /b 1
"""


def _run(tmp, rel, fail=False, kill=False):
    home, kit = tmp / "home", tmp / "kit"
    (home / ".claude").mkdir(parents=True)
    if kill:
        (home / ".claude/NO-SCHTASKS").write_text("")
    for d in (".claude/scripts", ".claude/hooks", "setup/scripts", "setup/modules"):
        (kit / d).mkdir(parents=True)
    for n in ("daily-artifact-refresh.bat", "run-external-watchdog.bat", "run-external-watchdog.vbs"):
        (kit / ".claude/scripts" / n).write_text("")
    (kit / "setup/scripts/auto-dev-wrapper.bat").write_text("")
    stub, task = tmp / "fake.bat", tmp / "task.txt"
    stub.write_bytes(STUB.replace("\n", "\r\n").encode())
    task.write_text("OLD")
    s = (ROOT / rel).read_bytes().decode("utf-8").replace("\r\n", "\n")
    s = re.sub(r"(?im)^(\s*)schtasks(?= )", lambda m: f'{m[1]}call "{stub}"', s)
    post = tmp / "post.bat"
    post.write_bytes(POST.replace("\n", "\r\n").encode())
    s = re.sub(r'(?im)^(\s*)(?:call "%~dp0_task|powershell\b.*(?:_task-run-hidden|Set-ScheduledTask)).*$', lambda m: f'{m[1]}call "{post}"', s)
    s = re.sub(r'(?im)^(\s*)(powershell|choice).*$', r"\1rem", s)
    assert not re.search(r"(?im)^\s*(schtasks|powershell)\b", s)      # 실제 등록기·설정 변경이 남으면 실행하지 않는다
    (kit / rel).write_bytes(s.replace("\n", "\r\n").encode("utf-8"))
    parent = tmp / "parent.bat"
    parent.write_bytes((f'@echo off\r\nchcp 65001 >nul\r\ncall "{kit / rel}" "{kit}" "{kit}\\setup\\" "{home}"\r\n'
                        "echo CHILD_RC=%errorlevel%\r\n").encode("utf-8"))
    env = dict(os.environ, USERPROFILE=str(home), ORCH_FAKE_TASK=str(task), ORCH_FAKE_FAIL="1" if fail else "0")
    r = subprocess.run(["cmd", "/d", "/c", str(parent)], env=env, capture_output=True, stdin=subprocess.DEVNULL,
                       timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
    return (task.read_text().strip() if task.exists() else None), r.stdout.decode("utf-8", "replace"), kit


@pytest.mark.parametrize("rel", ALL)
def test_failed_register_keeps_existing_task(tmp_path, rel):
    task, out, _ = _run(tmp_path, rel, fail=True)
    assert task == "OLD", out
    assert "CHILD_RC=" in out, out                                    # 부모 설치가 이어진다
    assert not (tmp_path / "task.txt.post").exists(), "등록 실패인데 기존 작업의 설정·실행 명령을 바꾸는 후처리가 실행됨"   # 판정 046be70a
    assert "등록 완료" not in out and "Registered:" not in out, out     # 실패를 성공으로 알리지 않는다


@pytest.mark.parametrize("rel", ALL)
def test_successful_register_replaces_task(tmp_path, rel):
    task, out, _ = _run(tmp_path, rel)
    assert task == "NEW" and "CHILD_RC=0" in out, out
    assert (tmp_path / "task.txt.post").exists(), "등록 성공 뒤 후처리가 빠짐"


@pytest.mark.parametrize("rel", ALL)
def test_killswitch_leaves_scheduler_alone(tmp_path, rel):
    task, out, _ = _run(tmp_path, rel, fail=False, kill=True)
    assert task == "OLD" and "CHILD_RC=0" in out, out
    assert not (tmp_path / "task.txt.post").exists()


def test_auto_dev_generates_runnable_hook(tmp_path):
    _, out, kit = _run(tmp_path, M15)
    hook = kit / ".claude/hooks/auto-dev-session-cron.sh"
    text = hook.read_bytes().decode("utf-8").replace("\r\n", "\n")
    assert text.startswith("#!/usr/bin/env bash\n"), text[:60]
    assert 'PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"' in text, text
    git = shutil.which("git")
    bash = next((d / "bin/bash.exe" for d in Path(git).resolve().parents if (d / "bin/bash.exe").exists()), None) if git else None
    if not bash:
        pytest.skip("Git Bash 없음 — 문법 실행 확인 불가")
    hook.write_bytes(text.encode("utf-8"))
    r = subprocess.run([str(bash), "-n", str(hook)], capture_output=True, timeout=60,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
