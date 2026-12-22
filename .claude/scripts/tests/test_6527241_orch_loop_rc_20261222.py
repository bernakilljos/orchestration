"""R375 6527241017b723ed (12-22): 19-orca-10min-loop 의 종료 코드 비교 4곳이 «if [not] errorlevel 1» 이었다.
cmd 의 «if errorlevel N» 은 «N 이상» 이라 음수 종료 코드(검사기 PowerShell·schtasks 가 비정상 종료 · 예 -1073741510)를 성공으로 센다.
  - 작업 대조(TASK_HAS_WRAPPER)가 음수로 죽으면 «지금 wrapper 를 가리킨다» 로 판정 → 옛 작업을 그대로 두고, 등록 뒤 확인도 통과 → exit 0 «ready»
  - schtasks /create 가 음수로 죽으면 «등록됨» 으로 보고 일반 권한 재시도·실패 보고를 건너뜀
수정: 4곳 모두 «0 일 때만 성공» · 등록 뒤 확인 실패 줄에 대조 종료 코드(check rc)를 남김.
실제 작업 스케줄러는 건드리지 않는다 — schtasks·PowerShell 호출은 전부 대역으로 바꾼 사본만 실행 (사본에 실제 등록기 호출이 남으면 시험이 먼저 실패).
역검증: ORCH_TEST_M19_SRC=<수정 전 판 파일> 로 같은 시험을 돌리면 실패해야 한다."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
M19 = Path(os.environ.get("ORCH_TEST_M19_SRC") or (ROOT / "setup" / "modules" / ("19-orca-10min-loop" + ".bat")))
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows 전용 배치")
CRASH = [-1, -1073741510]            # 음수 종료 코드 (뒤 값 = 콘솔 강제 종료 STATUS_CONTROL_C_EXIT)

SCHTASKS_STUB = r"""@echo off
echo %*>> "%FAKE_LOG%"
if /i "%~1"=="/query" (
  if not exist "%FAKE_TASK%" exit /b 1
  exit /b 0
)
if /i "%~1"=="/create" (
  if defined FAKE_CREATE_RC exit /b %FAKE_CREATE_RC%
  > "%FAKE_TASK%" echo Task To Run: %~5
  exit /b 0
)
exit /b 1
"""

VERIFY = r"""import os, sys
if os.environ.get("FAKE_VERIFY_RC"):
    sys.exit(int(os.environ["FAKE_VERIFY_RC"]))      # 검사기 자체가 죽은 경우
w = os.environ["FAKE_WRAPPER"]
p = os.environ["FAKE_TASK"]
line = open(p, encoding="utf-8", errors="replace").read().splitlines()[0].strip() if os.path.exists(p) else ""
ok = ['Task To Run: wscript.exe //B "' + w + '"'] + ([] if os.environ.get("EXPECT_HIDDEN") else ["Task To Run: " + w])
sys.exit(0 if line in ok else 6)
"""


def _run(tmp: Path, existing=None, killswitch=False, **fake):
    """existing: None 작업 없음 · "stale" 다른 명령을 실행하는 같은 이름 작업. fake: FAKE_VERIFY_RC·FAKE_CREATE_RC."""
    home, kit = tmp / "home", tmp / "kit"
    (home / ".claude").mkdir(parents=True)
    (kit / ".claude" / "scripts").mkdir(parents=True)
    (kit / "setup" / "modules").mkdir(parents=True)
    if killswitch:
        (home / ".claude" / "NO-SCHTASKS").write_text("")
    wrapper = kit / ".claude" / "scripts" / "orca-10min-loop.bat"
    wrapper.write_text("")
    (kit / ".claude" / "scripts" / "run-hidden.vbs").write_text("")
    stub, battery, hidden, verify = tmp / "t.bat", tmp / "battery.bat", tmp / "hidden.bat", tmp / "verify.py"
    log, task = tmp / "calls.log", tmp / "task.txt"
    stub.write_bytes(SCHTASKS_STUB.replace("\n", "\r\n").encode())
    battery.write_bytes(b'@echo off\r\necho BATTERY>> "%FAKE_LOG%"\r\nexit /b 0\r\n')
    hidden.write_bytes(b'@echo off\r\necho HIDDEN>> "%FAKE_LOG%"\r\n'
                       b'if exist "%FAKE_TASK%" > "%FAKE_TASK%" echo Task To Run: wscript.exe //B "%FAKE_WRAPPER%"\r\nexit /b 0\r\n')
    verify.write_text(VERIFY, encoding="utf-8")
    if existing == "stale":
        task.write_text("Task To Run: C:\\old-kit\\orca-10min-loop.bat\n", encoding="utf-8")
    s = M19.read_bytes().decode("utf-8").replace("\r\n", "\n")
    s = re.sub(r"(?im)^(\s*)schtasks(?= )", lambda m: f'{m[1]}call "{stub}"', s)
    s = re.sub(r'(?im)^(\s*)call "%~dp0_task-allow-battery.*$', lambda m: f'{m[1]}call "{battery}" "%TASK%"', s)
    s = re.sub(r"(?im)^(\s*)powershell\b.*_task-run-hidden.*-Expect.*$", lambda m: f'{m[1]}"{sys.executable}" "{verify}" >nul 2>&1', s)
    s = re.sub(r"(?im)^(\s*)powershell\b.*_task-run-hidden.*$", lambda m: f'{m[1]}call "{hidden}"', s)
    code = "\n".join(ln for ln in s.splitlines() if not ln.strip().lower().startswith("rem"))
    assert not re.search(r"(?i)(?<![\w-])(schtasks|powershell)(\.exe)?\s+[/-]", code), code     # 실제 등록기 호출 0
    bat = kit / "setup" / "modules" / "19-orca-10min-loop.bat"
    bat.write_bytes(s.replace("\n", "\r\n").encode("utf-8"))
    env = {**os.environ, "USERPROFILE": str(home), "FAKE_LOG": str(log), "FAKE_TASK": str(task), "FAKE_WRAPPER": str(wrapper)}
    for k in ("FAKE_VERIFY_RC", "FAKE_CREATE_RC", "EXPECT_HIDDEN"):
        env.pop(k, None)
    env.update({k: str(v) for k, v in fake.items()})
    r = subprocess.run(["cmd", "/d", "/c", "call", str(bat)], capture_output=True, env=env, timeout=120)
    out = (r.stdout + r.stderr).decode("utf-8", "replace")
    calls = log.read_text(encoding="utf-8", errors="replace").splitlines() if log.exists() else []
    return r.returncode, out, calls, task


@pytest.mark.parametrize("crash", CRASH)
def test_checker_crash_with_stale_task_is_not_reported_ready(tmp_path, crash):
    """종전: 대조 검사기가 음수로 죽으면 옛 경로 작업을 «현재 wrapper» 로 보고 그대로 둔 채 exit 0 «ready»."""
    rc, out, calls, task = _run(tmp_path, existing="stale", FAKE_VERIFY_RC=crash)
    assert rc == 1 and "ready: 10-min" not in out, (rc, out, calls)
    assert "already points at the current wrapper" not in out, out
    assert f"check rc={crash}" in out, out                       # 불일치(6)·작업 없음(3)과 검사기 비정상 종료를 구분할 수 있음


@pytest.mark.parametrize("crash", CRASH)
def test_checker_crash_after_fresh_register_is_not_reported_ready(tmp_path, crash):
    """종전: 새로 등록한 뒤 확인 단계의 검사기가 음수로 죽어도 «등록 확인됨» → exit 0."""
    rc, out, calls, _ = _run(tmp_path, FAKE_VERIFY_RC=crash)
    assert rc == 1 and "ready: 10-min" not in out and "not registered with the current wrapper" in out, (rc, out, calls)


@pytest.mark.parametrize("crash", CRASH)
def test_create_crash_is_retried_and_reported_as_register_failure(tmp_path, crash):
    """종전: schtasks /create 가 음수로 죽으면 «등록됨» 으로 보고 일반 권한 재시도·등록 실패 보고·후처리 중단을 건너뜀."""
    rc, out, calls, task = _run(tmp_path, FAKE_CREATE_RC=crash)
    assert rc == 1 and "Failed to register" in out, (rc, out, calls)
    assert sum(c.startswith("/create") for c in calls) == 2, calls          # highest 실패 → 일반 권한 재시도까지
    assert "BATTERY" not in calls and "HIDDEN" not in calls and not task.exists(), calls


def test_create_crash_keeps_existing_stale_task_untouched(tmp_path):
    rc, out, calls, task = _run(tmp_path, existing="stale", FAKE_CREATE_RC=-1)
    assert rc == 1 and "Failed to register" in out, (rc, out)
    assert task.read_text(encoding="utf-8").strip() == "Task To Run: C:\\old-kit\\orca-10min-loop.bat"


def test_no_errorlevel_threshold_compare_left_in_module():
    """«if errorlevel 1»·«if not errorlevel 1» = 음수 종료 코드를 성공으로 셈 (Microsoft IF 문서: errorlevel N = N 이상)."""
    code = [ln for ln in M19.read_bytes().decode("utf-8").splitlines() if not ln.strip().lower().startswith("rem")]
    bad = [ln.strip() for ln in code if re.search(r"(?i)\bif\s+(not\s+)?errorlevel\s+\d", ln)]
    assert not bad, bad


# ── 기존 계약 유지 (수정 전·후 모두 통과해야 하는 대조군) ──
def test_normal_fresh_register_is_ready(tmp_path):
    rc, out, calls, task = _run(tmp_path)
    assert rc == 0 and "ready: 10-min" in out, (rc, out, calls)
    assert sum(c.startswith("/create") for c in calls) == 1 and "BATTERY" in calls and "HIDDEN" in calls, calls
    assert "wscript.exe" in task.read_text(encoding="utf-8")


def test_stale_task_is_reregistered_when_checker_reports_mismatch(tmp_path):
    rc, out, calls, _ = _run(tmp_path, existing="stale")
    assert rc == 0 and "re-registering" in out and sum(c.startswith("/create") for c in calls) == 1, (rc, out, calls)


def test_killswitch_is_labelled_skip_exit_zero_and_calls_nothing(tmp_path):
    """NO-SCHTASKS = 의도적 건너뜀: [SKIP] 표시 + 0 (실패 1·필수 누락 2 와 구분) · 등록기·후처리 호출 0."""
    rc, out, calls, task = _run(tmp_path, existing="stale", killswitch=True, FAKE_VERIFY_RC=-1)
    assert rc == 0 and "[SKIP]" in out and calls == [] and "ready" not in out, (rc, out, calls)
