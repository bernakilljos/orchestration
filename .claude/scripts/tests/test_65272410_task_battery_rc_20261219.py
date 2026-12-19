"""R375 65272410: 스케줄러 후처리 helper(_task-allow-battery)가 결과와 무관하게 0 을 돌려줘 배터리·놓친 실행 설정 실패가
조용히 지나갔다(2026-10-16 노트북 배터리 2시간+ 정지 재발 가능) · 19-orca-10min-loop 은 새로 등록할 때만 적용하고 결과를 보지 않았다.
수정: helper = 0 적용·확인 / 1 설정 실패 / 2 사후 조회 불일치 / 3 작업 없음 · 19번 = 이미 있던 작업에도 매번 적용 · 0 아니면 rc 1.
실제 작업 스케줄러는 바꾸지 않는다 (helper 는 없는 작업 이름으로 읽기만 · 19번은 대역)."""
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
MOD = ROOT / "setup" / "modules"
HELPER = MOD / ("_task-allow-battery" + ".bat")
M19 = MOD / ("19-orca-10min-loop" + ".bat")
windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows 전용 배치")


def _cmd(bat: Path, *args, env=None):
    r = subprocess.run(["cmd", "/d", "/c", "call", str(bat), *args], capture_output=True, env=env, timeout=120)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


@windows
def test_helper_missing_task_is_reported_not_zero():
    """종전: 작업이 없어도 0 · 지금: 3 (읽기만 · 스케줄러 변경 없음)."""
    rc, out = _cmd(HELPER, "orch-test-no-such-task-" + uuid.uuid4().hex[:12])
    assert rc == 3, (rc, out)


@windows
def test_helper_empty_name_is_noop_zero():
    rc, _ = _cmd(HELPER)
    assert rc == 0


def test_helper_text_has_set_failure_and_readback_codes():
    s = HELPER.read_bytes().decode("ascii")                    # 한글 없음 (cmd OEM 코드페이지 오분할 방지 계약 유지)
    assert "-ErrorAction Stop" in s and "catch{exit 1}" in s and "{exit 2}" in s and "exit /b %errorlevel%" in s
    assert not re.search(r"(?im)^exit /b 0\s*$", s.split('if "%~1"==""')[1]), "결과와 무관한 exit /b 0 이 남아 있음"


STUB = r"""@echo off
echo %*>> "%FAKE_LOG%"
if /i "%~1"=="/query" (
  if not exist "%FAKE_TASK%" exit /b 1
  if /i "%~5"=="LIST" type "%FAKE_TASK%"
  exit /b 0
)
if /i "%~1"=="/create" (
  > "%FAKE_TASK%" echo Task To Run: %~5
  exit /b 0
)
exit /b 1
"""


def _run19(tmp: Path, existing: bool, bat_rc: int, hidden_wraps: bool = True):
    home, kit = tmp / "home", tmp / "kit"
    (home / ".claude").mkdir(parents=True)
    (kit / ".claude" / "scripts").mkdir(parents=True)
    (kit / "setup" / "modules").mkdir(parents=True)
    wrapper = kit / ".claude" / "scripts" / "orca-10min-loop.bat"
    wrapper.write_text("")
    (kit / ".claude" / "scripts" / "run-hidden.vbs").write_text("")
    stub, battery, hidden, log, task = (tmp / "t.bat", tmp / "battery.bat", tmp / "hidden.bat", tmp / "calls.log", tmp / "task.txt")
    stub.write_bytes(STUB.replace("\n", "\r\n").encode())
    battery.write_bytes(f'@echo off\r\necho BATTERY %*>> "%FAKE_LOG%"\r\nexit /b {bat_rc}\r\n'.encode())
    hidden.write_bytes(b'@echo off\r\necho HIDDEN>> "%FAKE_LOG%"\r\n'          # 실제 후처리처럼 대역 작업을 wscript 로 감쌈
                       + (b'if exist "%FAKE_TASK%" > "%FAKE_TASK%" echo Task To Run: wscript.exe //B "%FAKE_WRAPPER%"\r\n' if hidden_wraps else b'')
                       + b'exit /b 0\r\n')
    if existing == "substring":                                  # 다른 명령의 인수에 경로가 섞인 작업
        task.write_text(f'Task To Run: cmd.exe /c echo "{wrapper}"\n', encoding="utf-8")
    elif existing:
        task.write_text(f'Task To Run: wscript.exe //B "{wrapper}"\n', encoding="utf-8")
    s = M19.read_bytes().decode("utf-8").replace("\r\n", "\n")
    s = re.sub(r"(?im)^(\s*)schtasks(?= )", lambda m: f'{m[1]}call "{stub}"', s)
    s = re.sub(r'(?im)^(\s*)call "%~dp0_task-allow-battery.*$', lambda m: f'{m[1]}call "{battery}" "%TASK%"', s)
    verify = tmp / "verify.py"                                   # TASK_HAS_WRAPPER(-Expect) 대역 = 정확 일치 (12-19 Action 정확 대조)
    verify.write_text("import os,sys\nw=os.environ['FAKE_WRAPPER']\n"
                      "l=open(os.environ['FAKE_TASK'],encoding='utf-8',errors='replace').read().splitlines()[0].strip() if os.path.exists(os.environ['FAKE_TASK']) else ''\n"
                      "ok=['Task To Run: wscript.exe //B \"'+w+'\"']+([] if os.environ.get('EXPECT_HIDDEN') else ['Task To Run: '+w])\n"
                      "sys.exit(0 if l in ok else 6)\n", encoding="utf-8")
    s = re.sub(r"(?im)^(\s*)powershell\b.*_task-run-hidden.*-Expect.*$", lambda m: f'{m[1]}"{sys.executable}" "{verify}" >nul 2>&1', s)
    s = re.sub(r"(?im)^(\s*)powershell\b.*_task-run-hidden.*$", lambda m: f'{m[1]}call "{hidden}"', s)
    code = "\n".join(ln for ln in s.splitlines() if not ln.strip().lower().startswith("rem"))
    assert not re.search(r"(?i)(?<![\w-])(schtasks|powershell)(\.exe)?\s+[/-]", code), code   # 실제 등록기 0
    bat = kit / "setup" / "modules" / M19.name
    bat.write_bytes(s.replace("\n", "\r\n").encode("utf-8"))
    env = {**os.environ, "USERPROFILE": str(home), "FAKE_LOG": str(log), "FAKE_TASK": str(task), "FAKE_WRAPPER": str(wrapper)}
    rc, out = _cmd(bat, env=env)
    calls = log.read_text(encoding="utf-8", errors="replace").splitlines() if log.exists() else []
    return rc, out, calls


@windows
@pytest.mark.parametrize("existing", [True, False])
def test_module19_battery_failure_fails(tmp_path, existing):
    rc, out, calls = _run19(tmp_path, existing, bat_rc=1)
    assert rc == 1 and "battery" in out and "ready: 10-min" not in out, (out, calls)
    assert "HIDDEN" not in calls                                  # 실패 뒤 다음 후처리로 넘어가지 않음


@windows
def test_module19_existing_task_still_gets_battery_settings(tmp_path):
    """종전: 이미 지금 wrapper 를 가리키는 작업은 배터리 설정을 건너뜀 (옛 기본값이 남아도 확인 안 함)."""
    rc, out, calls = _run19(tmp_path, existing=True, bat_rc=0)
    assert rc == 0 and any(c.startswith("BATTERY") for c in calls) and not any(c.startswith("/create") for c in calls), (out, calls)


# ── 12-19 부분 판정 보완: TASK_HAS_WRAPPER 부분 문자열 → Action 정확 대조 (_task-run-hidden.ps1 -Expect) ──
RUN_HIDDEN = MOD / "_task-run-hidden.ps1"
_W = r"C:\kit\.claude\scripts\orca-10min-loop.bat"
_V = r"C:\kit\.claude\scripts\run-hidden.vbs"
_WRAP = '//B //NoLogo "%s" "%s"'
_CASES = {   # 이름: (Actions, Triggers, 기대 rc)
    "plain": ([{"Execute": _W, "Arguments": ""}], ["PT10M"], 0),
    "wrapped": ([{"Execute": "wscript.exe", "Arguments": _WRAP % (_V, _W)}], ["PT10M"], 0),
    "quoted_case": ([{"Execute": '"' + _W.upper() + '"', "Arguments": ""}], ["PT10M"], 0),
    "old_vbs": ([{"Execute": "wscript.exe", "Arguments": _WRAP % (r"C:\old\run-hidden.vbs", _W)}], ["PT10M"], 6),
    "substring_in_args": ([{"Execute": "cmd.exe", "Arguments": "/c echo " + _W}], ["PT10M"], 6),
    "bak_path": ([{"Execute": _W + ".bak", "Arguments": ""}], ["PT10M"], 6),
    "two_actions": ([{"Execute": _W, "Arguments": ""}, {"Execute": "other.exe", "Arguments": ""}], ["PT10M"], 6),
    "extra_args": ([{"Execute": _W, "Arguments": "--x"}], ["PT10M"], 6),
    "wrapped_extra": ([{"Execute": "wscript.exe", "Arguments": _WRAP % (_V, _W) + " --x"}], ["PT10M"], 6),
    "wrong_interval": ([{"Execute": _W, "Arguments": ""}], ["PT1H"], 6),
}


_SYS_WS = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "wscript.exe")
_CASES.update({   # 12-19 검토 c2dcf188 후속: 비활성·복수 트리거 · 같은 이름 다른 경로의 wscript
    "disabled_only_pt10m": ([{"Execute": _W, "Arguments": ""}], [("PT10M", False)], 6),
    "extra_enabled_trigger": ([{"Execute": _W, "Arguments": ""}], [("PT10M", True), ("PT1H", True)], 6),
    "disabled_extra_ok": ([{"Execute": _W, "Arguments": ""}], [("PT10M", True), ("PT1H", False)], 0),
    "system_wscript_full_path": ([{"Execute": _SYS_WS, "Arguments": _WRAP % (_V, _W)}], ["PT10M"], 0),
    "foreign_wscript_same_name": ([{"Execute": r"C:\evil\wscript.exe", "Arguments": _WRAP % (_V, _W)}], ["PT10M"], 6),
})


def _trig(t):
    return {"Interval": t[0], "Enabled": t[1]} if isinstance(t, tuple) else {"Interval": t}


@windows
@pytest.mark.parametrize("name", sorted(_CASES))
def test_run_hidden_expect_exact_action_match(tmp_path, name):
    import json
    acts, trigs, want = _CASES[name]
    snap = tmp_path / "snap.json"
    snap.write_text(json.dumps({"Actions": acts, "Triggers": [_trig(t) for t in trigs]}), encoding="utf-8")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(RUN_HIDDEN), "-TaskName", "X",
                        "-Vbs", _V, "-Expect", _W, "-ExpectInterval", "PT10M", "-Snapshot", str(snap)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == want, (name, r.returncode, r.stdout, r.stderr)


def test_run_hidden_rewraps_old_launcher_text():
    """기존 wscript 작업을 무조건 두던 것 → 우리 launcher 패턴인데 vbs 경로가 다르면 지금 vbs 로 다시 감쌈 (정적 확인 · 실제 스케줄러 변경 X)."""
    s = RUN_HIDDEN.read_text(encoding="utf-8-sig")
    body = s.split("foreach ($a in @($t.Actions))")[1]
    assert "if ($isWscript) {" in body and "-ne (Get-NormPath $Vbs)" in body and "$a.Arguments = $new" in body


@windows
def test_module19_substring_only_task_is_reregistered(tmp_path):
    """종전: 작업 정보 어딘가에 wrapper 경로가 들어 있기만 하면(다른 명령의 인수라도) 현재 작업으로 보고 그대로 둠."""
    rc, out, calls = _run19(tmp_path, existing="substring", bat_rc=0)
    assert rc == 0 and any(c.startswith("/create") for c in calls), (out, calls)


@windows
@pytest.mark.parametrize("wrapped,want", [(True, 0), (False, 6)])
def test_run_hidden_expect_hidden_requires_wrapped_form(tmp_path, wrapped, want):
    """등록 뒤 확인(-ExpectHidden): 숨김 후처리 뒤에도 직접 wrapper 실행이 남아 있으면 불일치 (창이 뜰 수 있음)."""
    import json
    act = {"Execute": "wscript.exe", "Arguments": _WRAP % (_V, _W)} if wrapped else {"Execute": _W, "Arguments": ""}
    snap = tmp_path / "snap.json"
    snap.write_text(json.dumps({"Actions": [act], "Triggers": [{"Interval": "PT10M"}]}), encoding="utf-8")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(RUN_HIDDEN), "-TaskName", "X",
                        "-Vbs", _V, "-Expect", _W, "-ExpectInterval", "PT10M", "-ExpectHidden", "-Snapshot", str(snap)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == want, (r.stdout, r.stderr)


@windows
def test_module19_post_check_rejects_direct_wrapper_after_hidden_step(tmp_path):
    """숨김 후처리가 작업을 감싸지 못했으면(대역 rc 0 인데 그대로) 등록 뒤 확인이 실패해야 함."""
    rc, out, calls = _run19(tmp_path, existing=False, bat_rc=0, hidden_wraps=False)
    assert rc == 1 and "not registered with the current wrapper" in out, (out, calls)
