# -*- coding: utf-8 -*-
"""R375 6527241017b723ed 같은 종류(D21 · 12-23): external-watchdog-register.bat 이 숨김·배터리 후처리(PowerShell)
결과를 보지 않고 [OK] + exit 0 으로 끝나던 결함.

실제 예약 작업은 건드리지 않는다: bat 사본의 schtasks·powershell 줄을 대역 bat 으로 바꿔 tmp 에서 실행한다.
역검증: ORCH_TEST_WD_SRC=<수정 전 external-watchdog-register.bat 경로> 로 돌리면 실패해야 한다.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(os.environ.get("ORCH_TEST_WD_SRC") or (ROOT / ".claude" / "scripts" / "external-watchdog-register.bat"))
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows 설치 스크립트 전용")

FAKE = """@echo off
echo %~n0 %*>> "%ORCH_FAKE_LOG%"
exit /b %ORCH_FAKE_RC_{tag}%
"""


def _run(tmp: Path, kill=False, create_rc=0, post_rc=0):
    home, scripts = tmp / "home", tmp / "kit" / ".claude" / "scripts"
    (home / ".claude").mkdir(parents=True)
    scripts.mkdir(parents=True)
    if kill:
        (home / ".claude" / "NO-SCHTASKS").write_text("")
    for n in ("run-external-watchdog.vbs", "run-external-watchdog.bat"):
        (scripts / n).write_text("")
    sched, post = tmp / "fake_sched.bat", tmp / "fake_post.bat"
    sched.write_bytes(FAKE.replace("{tag}", "CREATE").replace("\n", "\r\n").encode())
    post.write_bytes(FAKE.replace("{tag}", "POST").replace("\n", "\r\n").encode())
    s = SRC.read_bytes().decode("utf-8").replace("\r\n", "\n")
    s, n1 = re.subn(r"(?m)^(\s*)schtasks /Create", lambda m: f'{m[1]}call "{sched}"', s)
    s, n2 = re.subn(r"(?m)^(\s*)powershell -NoProfile.*Get-ScheduledTask.*$", lambda m: f'{m[1]}call "{post}"', s)
    assert n1 == 1 and n2 == 1, "대역으로 바꿀 줄을 못 찾음 — 실제 등록기를 실행하지 않으려고 중단"
    assert not re.search(r"(?im)^\s*(schtasks|powershell)\b", s), "대역 안 된 실제 등록기 줄이 남음"
    bat = scripts / "external-watchdog-register.bat"
    bat.write_bytes(s.replace("\n", "\r\n").encode("utf-8"))
    env = dict(os.environ, USERPROFILE=str(home), ORCH_FAKE_LOG=str(tmp / "calls.log"),
               ORCH_FAKE_RC_CREATE=str(create_rc), ORCH_FAKE_RC_POST=str(post_rc))
    r = subprocess.run(["cmd", "/d", "/c", str(bat)], env=env, capture_output=True, timeout=60,
                       creationflags=NW, stdin=subprocess.DEVNULL)
    log = tmp / "calls.log"
    calls = log.read_text(encoding="utf-8", errors="replace").splitlines() if log.exists() else []
    return r.returncode, r.stdout.decode("utf-8", "replace"), calls


def test_post_step_failure_is_not_success(tmp_path):
    rc, out, calls = _run(tmp_path, post_rc=1)
    assert any("fake_post" in c for c in calls), calls
    assert rc != 0, out
    assert "[OK]" not in out, out


def test_all_ok_is_success(tmp_path):
    rc, out, calls = _run(tmp_path)
    assert rc == 0, out
    assert "[OK]" in out
    # «스크립트:» 줄은 옛 판·새 판 모두 출력에서 빠진다 → 검사 안 함. 12-23 최소 재현(scratchpad/batskip): 같은 echo 묶음이
    #   bat 안에서 chcp 65001 을 부르면 그 줄이 통째로 사라지고, chcp 가 없으면 글자만 깨진 채 찍힌다 [확인] · 원인 기제는 [미확인] (별도 과제)
    #   12-23 23:35 후속: 조건 = cmd 가 949 로 시작한 뒤 bat 안에서 chcp 65001 (65001 시작이면 0) → 45개 bat 자기 재실행 블록으로 해결
    #   (test_bat_cp65001_relaunch_20261223 · 옛 7 fail→새 16 pass) · 이 시험은 출력 줄 검사 없이 rc·[OK] 만 본다 (판정 불변)


def test_create_failure_stops_before_post(tmp_path):
    rc, out, calls = _run(tmp_path, create_rc=1)
    assert rc != 0
    assert not any("fake_post" in c for c in calls), calls


def test_killswitch_changes_nothing(tmp_path):
    rc, out, calls = _run(tmp_path, kill=True, post_rc=1)
    assert rc == 0
    assert calls == []
