# -*- coding: utf-8 -*-
"""R375 6527241017b723ed 같은 종류 확장 (12-23 · D21): 19-orca-10min-loop 에서 고친 두 결함이 다른 예약 등록 모듈에 남아 있었다.

  (가) 후처리 helper(_task-allow-battery · _task-run-hidden) 를 부르고 결과를 보지 않은 채 exit 0
       → 15-auto-dev · 18-daily-artifact-refresh · 19-webtech-sync · register-official-features-task.ps1
  (나) 같은 이름의 작업이 있으면 실행 명령이 옛 경로여도 [SKIP] → register-official-features-task.ps1
  (다) 등록 실패인데 exit 0 → 18-daily-artifact-refresh · 15-auto-dev(FAIL=1 이어도 0) · register-official-features-task.ps1

실제 예약 작업은 건드리지 않는다: 모듈 사본의 schtasks·helper 호출을 대역 파일로 바꿔 tmp 에서 실행한다
(대역으로 못 바꾼 실제 등록기가 한 줄이라도 남으면 실행하지 않고 실패).
역검증: ORCH_TEST_MOD_SRC=<수정 전 setup/modules 사본 폴더> 로 돌리면 실패해야 한다.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
MOD = Path(os.environ.get("ORCH_TEST_MOD_SRC") or (ROOT / "setup" / "modules"))
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows 설치 모듈 전용")

M15, M18, M19W = "15-auto-dev.bat", "18-daily-artifact-refresh.bat", "19-webtech-sync.bat"
BATS = [M15, M18, M19W]
PS1 = "register-official-features-task.ps1"

SCHED = """@echo off
echo SCHED %*>> "%ORCH_FAKE_LOG%"
if /i "%~1"=="/query" exit /b %ORCH_FAKE_QUERY_RC%
if /i "%~1"=="/create" exit /b %ORCH_FAKE_CREATE_RC%
exit /b 9
"""
BATTERY = """@echo off
echo BATTERY %*>> "%ORCH_FAKE_LOG%"
exit /b %ORCH_FAKE_BAT_RC%
"""
HIDDEN = """@echo off
echo HIDDEN>> "%ORCH_FAKE_LOG%"
exit /b %ORCH_FAKE_HID_RC%
"""


def _crlf(p: Path, text: str):
    p.write_bytes(text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))


def _env(tmp: Path, home: Path, **rc):
    env = dict(os.environ, USERPROFILE=str(home), ORCH_FAKE_LOG=str(tmp / "calls.log"),
               ORCH_FAKE_QUERY_RC="1", ORCH_FAKE_CREATE_RC="0", ORCH_FAKE_BAT_RC="0", ORCH_FAKE_HID_RC="0",
               ORCH_FAKE_EXPECT_RC="0")
    env.update({f"ORCH_FAKE_{k.upper()}_RC": str(v) for k, v in rc.items()})
    return env


def _log(tmp: Path):
    p = tmp / "calls.log"
    return p.read_text(encoding="utf-8", errors="replace").splitlines() if p.exists() else []


# ── 배치 모듈 3종 ─────────────────────────────────────────────────────────────────────────
def _run_bat(tmp: Path, name: str, kill=False, **rc):
    home, kit = tmp / "home", tmp / "kit"
    (home / ".claude").mkdir(parents=True)
    if kill:
        (home / ".claude" / "NO-SCHTASKS").write_text("")
    for d in (".claude/scripts", ".claude/hooks", "setup/scripts", "setup/modules"):
        (kit / d).mkdir(parents=True)
    for n in ("daily-artifact-refresh.bat", "run-hidden.vbs", "webtech-sync.py"):
        (kit / ".claude/scripts" / n).write_text("")
    (kit / "setup/scripts/auto-dev-wrapper.bat").write_text("")
    sched, battery, hidden = tmp / "fake_sched.bat", tmp / "fake_battery.bat", tmp / "fake_hidden.bat"
    _crlf(sched, SCHED), _crlf(battery, BATTERY), _crlf(hidden, HIDDEN)
    s = (MOD / name).read_bytes().decode("utf-8").replace("\r\n", "\n")
    s = re.sub(r"(?im)^(\s*)schtasks(?= )", lambda m: f'{m[1]}call "{sched}"', s)
    s = re.sub(r'(?im)^(\s*)call "%~dp0_task-allow-battery[^"]*"', lambda m: f'{m[1]}call "{battery}"', s)
    s = re.sub(r"(?im)^(\s*)powershell\b.*_task-run-hidden.*$", lambda m: f'{m[1]}call "{hidden}"', s)
    s = re.sub(r"(?im)^(\s*)choice\b.*$", r"\1cmd /d /c exit 2", s)                 # «지금 실행할까요» = 아니오
    assert not re.search(r"(?im)^\s*(schtasks|powershell)\b", s), name               # 실제 등록기가 남으면 실행하지 않는다
    assert "_task-allow-battery" not in s and "_task-run-hidden" not in s, name
    bat = kit / "setup" / "modules" / name
    _crlf(bat, s)
    parent = tmp / "parent.bat"
    _crlf(parent, f'@echo off\nchcp 65001 >nul\ncall "{bat}" "{kit}" "{kit}\\setup\\" "{home}"\necho CHILD_RC=%errorlevel%\n')
    r = subprocess.run(["cmd", "/d", "/c", str(parent)], env=_env(tmp, home, **rc), capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=60, creationflags=NW, cwd=str(tmp))
    out = r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")
    m = re.search(r"CHILD_RC=(-?\d+)", out)
    assert m, out                                                                    # 부모 배치가 끝까지 돈다 (구문 오류 없음)
    return int(m.group(1)), out, _log(tmp)


@pytest.mark.parametrize("name", BATS)
def test_bat_all_steps_ok_is_success(tmp_path, name):
    rc, out, log = _run_bat(tmp_path, name)
    assert rc == 0, out
    assert any(x.startswith("BATTERY") for x in log) and "HIDDEN" in log, log          # 후처리 둘 다 실행


@pytest.mark.parametrize("name", BATS)
def test_bat_battery_helper_failure_is_not_success(tmp_path, name):
    rc, out, _ = _run_bat(tmp_path, name, bat=2)
    assert rc != 0, out                                                              # 수정 전: 0
    assert "rc=2" in out, out                                                        # 무엇이 실패했는지 코드와 함께 알린다


@pytest.mark.parametrize("name", BATS)
def test_bat_hidden_helper_failure_is_not_success(tmp_path, name):
    rc, out, _ = _run_bat(tmp_path, name, hid=5)
    assert rc != 0, out                                                              # 수정 전: 0
    assert "rc=5" in out, out


@pytest.mark.parametrize("name", BATS)
@pytest.mark.parametrize("helper_rc", [-1, -1073741819])
def test_bat_negative_helper_rc_is_failure(tmp_path, name, helper_rc):
    rc, out, _ = _run_bat(tmp_path, name, hid=helper_rc)                             # 충돌한 PowerShell = 음수 종료 코드
    assert rc != 0, out


@pytest.mark.parametrize("name", BATS)
def test_bat_register_failure_is_not_success_and_skips_post_steps(tmp_path, name):
    rc, out, log = _run_bat(tmp_path, name, create=1)
    assert rc != 0, out                                                              # 수정 전: 15·18 은 0
    assert not any(x.startswith(("BATTERY", "HIDDEN")) for x in log), log            # 기존 작업 설정은 그대로 (046be70a 계약)


@pytest.mark.parametrize("name", BATS)
def test_bat_killswitch_still_skips_with_zero(tmp_path, name):
    rc, out, log = _run_bat(tmp_path, name, kill=True, bat=2, hid=5, create=1)
    assert rc == 0 and not log, (out, log)                                           # NO-SCHTASKS = 의도적 건너뜀 (실패 아님)


def test_auto_dev_failure_does_not_print_ok_banner(tmp_path):
    _, out, _ = _run_bat(tmp_path, M15, hid=5)
    assert "Auto-Dev OK" not in out, out
    (tmp_path / "ok").mkdir()
    _, out, _ = _run_bat(tmp_path / "ok", M15)
    assert "Auto-Dev OK" in out, out


# ── register-official-features-task.ps1 ───────────────────────────────────────────────────
FAKE_HIDDEN_PS1 = """param([string]$TaskName, [string]$Vbs = "", [string]$Expect = "", [switch]$Revert)
if ($Expect) {
  Add-Content -LiteralPath $env:ORCH_FAKE_LOG -Value ("EXPECT " + $TaskName + " " + $Expect) -Encoding utf8
  exit [int]$env:ORCH_FAKE_EXPECT_RC
}
Add-Content -LiteralPath $env:ORCH_FAKE_LOG -Value ("HIDDEN " + $TaskName) -Encoding utf8
exit [int]$env:ORCH_FAKE_HID_RC
"""
TASKS = ["OrchestrationV1-OfficialFeaturesCheck", "OrchestrationV1-OfficialFeaturesCheck-OnLogon"]


def _run_ps1(tmp: Path, kill=False, **rc):
    home, kit = tmp / "home", tmp / "kit"
    (home / ".claude").mkdir(parents=True)
    if kill:
        (home / ".claude" / "NO-SCHTASKS").write_text("")
    (kit / ".claude/scripts").mkdir(parents=True)
    (kit / "setup/modules").mkdir(parents=True)
    (kit / ".claude/scripts/run-official-features-check.bat").write_text("")
    (kit / ".claude/scripts/run-hidden.vbs").write_text("")
    sched = tmp / "fake_sched.cmd"
    _crlf(sched, SCHED)
    raw = (MOD / PS1).read_bytes()
    s = raw.decode("utf-8-sig")
    quoted = 'call `"' + str(sched) + '`"'
    s, n = re.subn(r'(?<=")schtasks(?= /)', lambda m: quoted, s)                     # "schtasks /Query … · "schtasks /Create …
    assert n >= 3, n
    assert not re.search(r'(?im)^[^#\n]*\bschtasks(\.exe)?\s+/', s.replace(str(sched), "")), "실제 등록기가 남음"
    (kit / "setup/modules" / PS1).write_bytes(b"\xef\xbb\xbf" + s.encode("utf-8"))
    (kit / "setup/modules/_task-run-hidden.ps1").write_bytes(FAKE_HIDDEN_PS1.encode("ascii"))
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(kit / "setup/modules" / PS1)],
                       env=_env(tmp, home, **rc), capture_output=True, stdin=subprocess.DEVNULL, timeout=120,
                       creationflags=NW, cwd=str(tmp))
    out = r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")
    return r.returncode, out, _log(tmp)


def _creates(log):
    return [x for x in log if x.lower().startswith("sched /create")]


def test_ps1_new_tasks_registered_and_hidden(tmp_path):
    rc, out, log = _run_ps1(tmp_path, query=1)
    assert rc == 0, out
    assert len(_creates(log)) == 2 and [x for x in log if x.startswith("HIDDEN")] == [f"HIDDEN {t}" for t in TASKS], log


def test_ps1_existing_current_task_is_left_alone(tmp_path):
    rc, out, log = _run_ps1(tmp_path, query=0, expect=0)
    assert rc == 0 and not _creates(log), (out, log)                                 # 지금 wrapper 를 가리키면 다시 등록하지 않는다
    assert len([x for x in log if x.startswith("HIDDEN")]) == 2, log


def test_ps1_existing_task_with_old_command_is_reregistered(tmp_path):
    rc, out, log = _run_ps1(tmp_path, query=0, expect=6)                             # 6 = 실행 명령이 지금 wrapper 와 다름
    assert len(_creates(log)) == 2, (out, log)                                       # 수정 전: [SKIP] · 옛 경로 그대로
    assert rc == 0, out
    wrapper = str(tmp_path / "kit" / ".claude" / "scripts" / "run-official-features-check.bat").lower()
    assert all(wrapper in x.lower() for x in log if x.startswith("EXPECT")), log     # 대조 기준 = 지금 wrapper 경로


def test_ps1_unreadable_existing_task_is_not_overwritten_but_reported(tmp_path):
    rc, out, log = _run_ps1(tmp_path, query=0, expect=1)                             # 대조 자체가 실패 (검사기 오류)
    assert not _creates(log), log                                                    # 모르는 구성을 덮어쓰지 않는다
    assert rc != 0, out


def test_ps1_hidden_step_failure_is_not_success(tmp_path):
    rc, out, _ = _run_ps1(tmp_path, query=1, hid=5)
    assert rc != 0, out                                                              # 수정 전: 0
    assert "5" in out, out


def test_ps1_register_failure_is_not_success(tmp_path):
    rc, out, log = _run_ps1(tmp_path, query=1, create=1)
    assert rc != 0, out                                                              # 수정 전: [WARN] 만 찍고 0
    assert not [x for x in log if x.startswith("HIDDEN")], log


def test_ps1_killswitch_changes_nothing(tmp_path):
    rc, out, log = _run_ps1(tmp_path, kill=True, query=1)
    assert rc == 0 and not log, (out, log)                                           # 수정 전: 킬스위치 확인 없이 등록 시도


def test_ps1_keeps_bom_and_stays_parseable():
    raw = (MOD / PS1).read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "한글 든 .ps1 = UTF-8 BOM (PowerShell 5.1)"
    raw.decode("utf-8")
