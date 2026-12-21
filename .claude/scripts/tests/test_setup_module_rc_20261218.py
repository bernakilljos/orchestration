# -*- coding: utf-8 -*-
"""R375 7fae0f83 A (거짓 성공·누락·구형 재생성·덮어쓰기): 설치 모듈이 실패·필수 누락을 종료 코드로 상위까지 전달한다.

종전 (HEAD 7fae0f83 실측·동일 구문 재현):
  - 13-init-state-db.bat: 대상·Python·init 스크립트 없음, init 실패 모두 «OK» + exit 0 («if errorlevel 0» 은 양의 실패 코드에도 참) ·
    블록 안 echo 글 «이(가) 없음» 의 «)» 가 블록을 닫아 «없음 was unexpected» 로 배치와 부모(setup.bat)가 rc 255 로 죽음
  - 12-kit-sync.bat: sync·스키마 결과를 파이프로 버리고 항상 OK · 전역 ~/.claude/orca 큐·설정을 새로 만듦
  - 19-orca-10min-loop.bat: 같은 이름 작업이 있으면 옛 경로여도 건너뜀 · 후처리 결과 미확인
  - setup.bat: 마지막 요약 줄의 «(Full)!» 괄호로 rc 255 · 항상 exit 0 · 음수 종료 코드 미집계
  - install-to-target.sh: 복사 실패 무시 + statusLine 옛 직접 호출 · install-to.md: state/context-cache 복사·settings 덮어쓰기
  - auto-install-deps.sh: 실패해도 1시간 보류 · pip 동시 실행 · 대상 솔루션의 requirements.txt 설치
모든 실행은 격리 임시 폴더에서 한다 (운영 DB·대상 프로젝트·~/.claude·실제 예약 작업을 건드리지 않는다 · 창 없음).
"""
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
MOD = ROOT / "setup" / "modules"
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WIN = sys.platform == "win32"
windows = pytest.mark.skipif(not WIN, reason="Windows cmd 배치")
SYSROOT = Path(os.environ.get("SystemRoot", r"C:\Windows"))
_GIT = [Path(os.environ.get(k) or "?") / sub / "bin" / "bash.exe"
        for k, sub in (("PROGRAMFILES", "Git"), ("PROGRAMFILES(X86)", "Git"), ("LOCALAPPDATA", "Programs/Git"))]
BASH = next((str(p) for p in _GIT if p.is_file()), None) or shutil.which("bash")
needs_git_bash = pytest.mark.skipif(not WIN or not any(p.is_file() for p in _GIT), reason="Windows + 기본 폴더의 Git 필요")
needs_bash = pytest.mark.skipif(not BASH, reason="bash 없음")


def _cmd(bat: Path, *args, env=None, codepage=None, timeout=180):
    """배치를 cmd 로 실제 실행 (창 없음). codepage 를 주면 그 코드페이지 콘솔에서 시작한다."""
    line = subprocess.list2cmdline([str(bat), *map(str, args)])
    if codepage:
        line = f"chcp {codepage} >nul & {line}"
    r = subprocess.run("cmd /d /c " + line, capture_output=True, env=env, timeout=timeout,
                       stdin=subprocess.DEVNULL, creationflags=NW)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


def _env(home: Path, path: str = None, **over) -> dict:
    home.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("CLAUDE_PROJECT_DIR", "MSYSTEM")}
    env.update({"USERPROFILE": str(home), "TEMP": str(home), "TMP": str(home)})
    if path is not None:
        env["PATH"] = path
    env.update(over)
    return env


NO_TOOLS_PATH = f"{SYSROOT}\\System32;{SYSROOT};{SYSROOT}\\System32\\Wbem;{SYSROOT}\\System32\\WindowsPowerShell\\v1.0"


# ── 13-init-state-db.bat ──────────────────────────────────────────────────────
M13 = MOD / "13-init-state-db.bat"


def _target13(tmp_path: Path, body) -> Path:
    t = tmp_path / "대상 폴더"                                  # 공백·한글 경로
    (t / ".claude/scripts").mkdir(parents=True)
    if body is not None:
        (t / ".claude/scripts/init-state-db.py").write_text(body, encoding="utf-8")
    return t


@windows
def test_module13_missing_target_is_required_missing(tmp_path):
    rc, out = _cmd(M13, tmp_path / "nope", env=_env(tmp_path))
    assert rc == 2 and "FAILED rc=2" in out and "Init OK" not in out, out


@windows
def test_module13_missing_init_script_is_required_missing(tmp_path):
    rc, out = _cmd(M13, _target13(tmp_path, None), env=_env(tmp_path))
    assert rc == 2 and "[MISSING]" in out and "Init OK" not in out, out


@windows
@pytest.mark.parametrize("child_rc", [3, 1, -5])
def test_module13_init_failure_code_is_reported(tmp_path, child_rc):
    if not shutil.which("python"):
        pytest.skip("python 없음")
    rc, out = _cmd(M13, _target13(tmp_path, f"import sys\nsys.exit({child_rc})\n"), env=_env(tmp_path))
    assert rc == 1, out
    assert "[ERR]" in out and "Init OK" not in out and "FAILED rc=1" in out, out


@windows
def test_module13_python_missing_is_required_missing(tmp_path):
    rc, out = _cmd(M13, _target13(tmp_path, "print('ok')\n"), env=_env(tmp_path, NO_TOOLS_PATH))
    assert rc == 2 and "[MISSING]" in out and "Init OK" not in out, out


@windows
@pytest.mark.parametrize("codepage", [None, 949, 65001])
def test_module13_success_in_any_console_codepage(tmp_path, codepage):
    """cp949 콘솔에서 직접 실행해도 (setup.iss·탐색기) UTF-8 한글 줄 때문에 구문이 깨지지 않는다."""
    if not shutil.which("python"):
        pytest.skip("python 없음")
    rc, out = _cmd(M13, _target13(tmp_path, "print('db ok')\n"), env=_env(tmp_path), codepage=codepage)
    assert rc == 0, out
    assert "Init OK" in out and "unexpected" not in out and "예상되지" not in out, out


@windows
def test_module13_failure_does_not_kill_parent_and_is_counted(tmp_path):
    """부모 배치가 call 뒤에도 계속 돌고 (종전 rc 255 로 부모까지 종료) 실패가 집계된다."""
    parent = tmp_path / "parent.bat"
    parent.write_bytes((f'@echo off\r\nchcp 65001 >nul\r\nset ERRORS=0\r\ncall "{M13}" "{tmp_path / "nope"}"\r\n'
                        'if not "%errorlevel%"=="0" set /a ERRORS+=1\r\necho PARENT_CONTINUED ERRORS=%ERRORS%\r\n').encode("utf-8"))
    rc, out = _cmd(parent, env=_env(tmp_path))
    assert "PARENT_CONTINUED ERRORS=1" in out, out


# ── 12-kit-sync.bat ───────────────────────────────────────────────────────────
M12 = MOD / "12-kit-sync.bat"


def _target12(tmp_path: Path, sync_rc=0, validate_rc=None) -> Path:
    t = tmp_path / "대상 폴더"
    s = t / ".claude" / "scripts"
    s.mkdir(parents=True)
    if sync_rc is not None:
        (s / "sync-plugins.sh").write_text(f"#!/usr/bin/env bash\necho ran > sync.ran\necho Summary ok\necho boom-detail >&2\nexit {sync_rc}\n",
                                           encoding="utf-8", newline="\n")
    if validate_rc is not None:
        (s / "validate-plugin-schema.py").write_text(f"import sys\nprint('검증 통과' if {validate_rc} == 0 else '오류 1건')\nsys.exit({validate_rc})\n",
                                                     encoding="utf-8")
    return t


@needs_git_bash
def test_module12_sync_failure_is_reported_not_piped_away(tmp_path):
    t = _target12(tmp_path, sync_rc=7)
    rc, out = _cmd(M12, t, env=_env(tmp_path / "home"))
    assert (t / "sync.ran").is_file(), out
    assert rc == 1 and "rc=7" in out and "FAILED rc=1" in out and "Kit sync OK" not in out, out
    assert "boom-detail" in out, out                               # 실패 원문을 숨기지 않는다


@needs_git_bash
def test_module12_missing_sync_script_and_target_are_required_missing(tmp_path):
    rc, out = _cmd(M12, _target12(tmp_path, sync_rc=None), env=_env(tmp_path / "home"))
    assert rc == 2 and "[MISSING]" in out and "Kit sync OK" not in out, out
    rc, out = _cmd(M12, tmp_path / "nope", env=_env(tmp_path / "home"))
    assert rc == 2 and "Kit sync OK" not in out, out


@needs_git_bash
def test_module12_schema_failure_is_reported(tmp_path):
    if not shutil.which("python"):
        pytest.skip("python 없음")
    rc, out = _cmd(M12, _target12(tmp_path, sync_rc=0, validate_rc=4), env=_env(tmp_path / "home"))
    assert rc == 1 and "rc=4" in out and "Kit sync OK" not in out, out


@needs_git_bash
def test_module12_success_and_schema_skip_is_labelled(tmp_path):
    """검증 스크립트가 없으면 의도적 건너뜀 [SKIP] 으로 표시하고 성공 (실패·필수 누락과 구분)."""
    rc, out = _cmd(M12, _target12(tmp_path, sync_rc=0), env=_env(tmp_path / "home"))
    assert rc == 0 and "Kit sync OK" in out and "[SKIP]" in out and "Summary ok" in out, out
    assert "[WARN] sync-plugins.sh" not in out, out                # 종전: 블록이 일찍 닫혀 else 가지 문구가 항상 찍혔다


@needs_git_bash
def test_module12_unwritable_temp_is_failure_not_ok(tmp_path):
    """출력 파일을 못 만들면 sync 가 실행되지 않는다 — 종료 코드가 0 으로 남아도 성공으로 보지 않는다."""
    t = _target12(tmp_path, sync_rc=0)
    env = _env(tmp_path / "home", TEMP=str(tmp_path / "없는 폴더"), TMP=str(tmp_path / "없는 폴더"))
    rc, out = _cmd(M12, t, env=env)
    assert rc == 1 and "Kit sync OK" not in out and not (t / "sync.ran").exists(), out


@needs_git_bash
def test_module12_does_not_recreate_legacy_global_queue(tmp_path):
    home = tmp_path / "home"
    rc, out = _cmd(M12, _target12(tmp_path, sync_rc=0), env=_env(home))
    assert rc == 0, out
    assert not (home / ".claude" / "orca").exists(), "설치가 전역 구형 큐·설정을 새로 만들었다"


@needs_git_bash
def test_module12_keeps_existing_global_queue_untouched(tmp_path):
    home = tmp_path / "home"
    q = home / ".claude" / "orca"
    (q / "tasks").mkdir(parents=True)
    (q / "workers-config.json").write_text('{"mine":1}', encoding="utf-8")
    rc, out = _cmd(M12, _target12(tmp_path, sync_rc=0), env=_env(home))
    assert rc == 0 and (q / "workers-config.json").read_text(encoding="utf-8") == '{"mine":1}', out


# ── 19-orca-10min-loop.bat (실제 schtasks·PowerShell 대신 대역 · 명령 조립만 검증) ────────────
M19 = MOD / "19-orca-10min-loop.bat"
SCHTASKS_STUB = r"""@echo off
setlocal enabledelayedexpansion
echo %*>> "%FAKE_LOG%"
if /i "%~1"=="/query" (
  if not exist "%FAKE_TASK%" exit /b 1
  if /i "%~5"=="LIST" type "%FAKE_TASK%"
  exit /b 0
)
if /i "%~1"=="/create" (
  if "%FAKE_CREATE_FAIL%"=="1" exit /b 1
  if "%FAKE_CREATE_NOOP%"=="1" exit /b 0
  > "%FAKE_TASK%" echo Task To Run: %~5
  exit /b 0
)
exit /b 1
"""
POST_STUB = ("@echo off\r\necho POST %*>> \"%FAKE_LOG%\"\r\n"
             # 실제 숨김 후처리처럼 등록된 대역 작업을 wscript 로 감쌈 (성공일 때만 · 작업이 있을 때만)
             "if \"%FAKE_POST_RC%\"==\"0\" if exist \"%FAKE_TASK%\" > \"%FAKE_TASK%\" echo Task To Run: wscript.exe //B \"%FAKE_WRAPPER%\"\r\n"
             "exit /b %FAKE_POST_RC%\r\n")
# 12-19 R375 65272410: 19번 TASK_HAS_WRAPPER = _task-run-hidden.ps1 -Expect (Action 정확 일치) → 대역도 정확 일치로 판정
#   (대역 작업 파일의 첫 줄이 wrapper 그 자체 또는 wscript 가 감싼 wrapper 일 때만 0 · 부분 문자열 X)
VERIFY_PY = r"""import os, sys
w = os.environ["FAKE_WRAPPER"]
try:
    b = open(os.environ["FAKE_TASK"], "rb").read()
except OSError:
    sys.exit(3)
for enc in ("utf-8", "mbcs"):
    try:
        line = b.decode(enc).splitlines()[0].strip()
        break
    except (UnicodeDecodeError, LookupError, IndexError):
        line = ""
ok = ['Task To Run: wscript.exe //B "' + w + '"']
if not os.environ.get("EXPECT_HIDDEN"):      # 등록 뒤 확인(-ExpectHidden)은 감싼 형태만 (12-19 c2dcf188)
    ok.append("Task To Run: " + w)
sys.exit(0 if line in ok else 6)
"""


def _verify_stub(tmp: Path) -> Path:
    py, bat = tmp / "fake-verify.py", tmp / "fake-verify.bat"
    py.write_text(VERIFY_PY, encoding="utf-8")
    bat.write_bytes(f'@"{sys.executable}" "{py}"\r\n@exit /b %errorlevel%\r\n'.encode())
    return bat


def _run19(tmp: Path, existing=None, kill=False, wrapper=True, vbs=True, **flags):
    home, kit = tmp / "home", tmp / "kit 폴더"
    (home / ".claude").mkdir(parents=True, exist_ok=True)
    if kill:
        (home / ".claude" / "NO-SCHTASKS").write_text("")
    (kit / ".claude" / "scripts").mkdir(parents=True)
    (kit / "setup" / "modules").mkdir(parents=True)
    wrapper_path = kit / ".claude" / "scripts" / "orca-10min-loop.bat"
    if wrapper:
        wrapper_path.write_text("")
    if vbs:
        (kit / ".claude" / "scripts" / "run-hidden.vbs").write_text("")
    stub, post, log, task = tmp / "fake-task-tool.bat", tmp / "fake-post.bat", tmp / "calls.log", tmp / "task.txt"
    stub.write_bytes(SCHTASKS_STUB.replace("\n", "\r\n").encode())
    post.write_bytes(POST_STUB.encode())
    if existing == "current":
        task.write_text(f"Task To Run: wscript.exe //B \"{wrapper_path}\"\n", encoding="utf-8")
    elif existing == "stale":
        task.write_text("Task To Run: C:\\old\\place\\orca-10min-loop.bat\n")
    s = M19.read_bytes().decode("utf-8").replace("\r\n", "\n")
    s = re.sub(r"(?im)^(\s*)schtasks(?= )", lambda m: f'{m[1]}call "{stub}"', s)
    verify = _verify_stub(tmp)
    s = re.sub(r"(?im)^(\s*)powershell\b.*_task-run-hidden.*-Expect.*$", lambda m: f'{m[1]}call "{verify}" >nul 2>&1', s)
    s = re.sub(r'(?im)^(\s*)(?:call "%~dp0_task-allow-battery|powershell\b.*_task-run-hidden).*$', lambda m: f'{m[1]}call "{post}"', s)
    code = "\n".join(ln for ln in s.splitlines() if not ln.strip().lower().startswith("rem"))
    assert not re.search(r"(?i)(?<![\w-])(schtasks|powershell)(\.exe)?\s+[/-]", code), code   # 실제 등록기가 한 곳이라도 남으면 실행하지 않는다
    bat = kit / "setup" / "modules" / M19.name
    bat.write_bytes(s.replace("\n", "\r\n").encode("utf-8"))
    env = _env(home, FAKE_LOG=str(log), FAKE_TASK=str(task), FAKE_WRAPPER=str(wrapper_path), FAKE_POST_RC=str(flags.get("post_rc", 0)),
               FAKE_CREATE_FAIL="1" if flags.get("create_fail") else "0", FAKE_CREATE_NOOP="1" if flags.get("create_noop") else "0")
    rc, out = _cmd(bat, env=env)
    calls = log.read_text(encoding="utf-8", errors="replace").splitlines() if log.exists() else []
    return rc, out, calls, task, wrapper_path


@windows
def test_module19_killswitch_is_labelled_skip_and_touches_nothing(tmp_path):
    rc, out, calls, _, _ = _run19(tmp_path, existing="stale", kill=True)
    assert rc == 0 and "[SKIP]" in out and calls == [], (out, calls)


@windows
@pytest.mark.parametrize("missing", ["wrapper", "vbs"])
def test_module19_missing_wrapper_or_launcher_is_required_missing(tmp_path, missing):
    rc, out, calls, _, _ = _run19(tmp_path, **{missing: False})
    assert rc == 2 and "[MISSING]" in out and not any("/create" in c for c in calls), (out, calls)


@windows
def test_module19_stale_task_is_reregistered_with_current_wrapper(tmp_path):
    """종전: 같은 이름 작업이 있으면 옛 경로여도 «already exists. Skipping» + exit 0."""
    rc, out, calls, task, wrapper = _run19(tmp_path, existing="stale")
    creates = [c for c in calls if c.startswith("/create")]
    assert rc == 0 and len(creates) == 1, (out, calls)
    assert '/tn "Orca_10MinLoop"' in creates[0] and f'/tr "{wrapper}"' in creates[0] and "/sc minute /mo 10 /f" in creates[0], creates
    assert str(wrapper) in task.read_text(encoding="utf-8"), task.read_text(encoding="utf-8")


@windows
def test_module19_current_task_is_left_alone(tmp_path):
    rc, out, calls, _, _ = _run19(tmp_path, existing="current")
    assert rc == 0 and not any(c.startswith("/create") for c in calls), (out, calls)


@windows
def test_module19_register_failure_keeps_old_task_and_fails(tmp_path):
    rc, out, calls, task, _ = _run19(tmp_path, existing="stale", create_fail=True)
    assert rc == 1 and "old" in task.read_text() and "ready" not in out, (out, calls)
    assert not any(c.startswith("POST") for c in calls), calls      # 실패 뒤 기존 작업 설정을 바꾸는 후처리 없음


@windows
def test_module19_post_step_failure_is_reported(tmp_path):
    rc, out, calls, _, _ = _run19(tmp_path, post_rc=5)
    assert rc == 1 and "ready" not in out, (out, calls)


@windows
def test_module19_verifies_registration_after_create(tmp_path):
    """등록 명령이 0 을 돌려줘도 실제 조회에 지금 wrapper 가 없으면 실패."""
    rc, out, calls, _, _ = _run19(tmp_path, create_noop=True)
    assert rc == 1 and "not registered" in out, (out, calls)


# ── setup.bat 집계 (모듈은 종료 코드만 내는 대역 · 권한 상승·전역 설치 없음) ────────────────
SETUP = ROOT / "setup" / "setup.bat"


def _run_setup(tmp: Path, rcs: dict, mode="full"):
    kit, home, target = tmp / "kit", tmp / "home", tmp / "target"
    (kit / "setup" / "modules").mkdir(parents=True)
    home.mkdir(exist_ok=True)
    shutil.copy(SETUP, kit / "setup" / "setup.bat")
    names = sorted(set(re.findall(r'call "%MOD%\\([\w.-]+\.bat)"', SETUP.read_bytes().decode("utf-8"))))
    assert len(names) >= 15, names
    log = tmp / "ran.log"
    for n in names:
        (kit / "setup" / "modules" / n).write_bytes(
            f'@echo off\r\necho {n}>> "{log}"\r\nexit /b {rcs.get(n[:-4], 0)}\r\n'.encode())
    for n in ("install_codex.bat", "install_gemini.bat"):
        (kit / n).write_bytes(f'@echo off\r\nexit /b {rcs.get(n[:-4], 0)}\r\n'.encode())
    env = _env(home, NO_TOOLS_PATH, SKIP_ELEVATION="1", SETUP_NO_PAUSE="1")     # npm·volta·python 없는 PATH: 전역 제거·pip 단계가 돌지 않는다
    rc, out = _cmd(kit / "setup" / "setup.bat", mode, target, env=env, timeout=300)
    ran = log.read_text().split() if log.exists() else []
    setup_log = (home / "orchestration-setup.log").read_text(encoding="utf-8", errors="replace") if (home / "orchestration-setup.log").exists() else ""
    return rc, out, ran, names, setup_log


@windows
def test_setup_all_steps_ok_exits_zero_and_reaches_summary(tmp_path):
    """종전: 요약 줄의 괄호 때문에 «! was unexpected» rc 255 로 끝났다."""
    rc, out, ran, names, log = _run_setup(tmp_path, {})
    assert rc == 0 and "No errors" in out and "unexpected" not in out, out
    assert sorted(ran) == names, (ran, names)
    assert "[DONE] rc=0" in log and "[RC] 13-init-state-db rc=0" in log, log


@windows
def test_setup_counts_failed_missing_and_negative_codes_and_exits_nonzero(tmp_path):
    rc, out, ran, names, log = _run_setup(tmp_path, {"13-init-state-db": 2, "12-kit-sync": 1, "14-mcp-figma": -3})
    assert rc == 3, out
    assert sorted(ran) == names, "실패 뒤에도 나머지 단계는 실행된다"
    assert "13-init-state-db[MISSING rc=2]" in out and "12-kit-sync[FAILED rc=1]" in out and "14-mcp-figma[FAILED rc=-3]" in out, out
    assert "No errors" not in out and "[RC] 14-mcp-figma rc=-3" in log, (out, log)


@windows
def test_setup_standalone_mode_passes_child_code(tmp_path):
    rc, out, _, _, _ = _run_setup(tmp_path, {"install_codex": 4}, mode="codex")
    assert rc == 4 and "FAILED" in out, out


# ── 배치 공통: 블록 안 echo 괄호 · 콘솔 코드페이지 ─────────────────────────────────────
def _iv():
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    import independent_verifier as iv
    return iv


def test_bat_checker_catches_echo_paren_that_closes_block():
    iv = _iv()
    crlf = b"\r\n"
    bad = crlf.join([b"@echo off", b"if exist x (", "  echo Python 이(가) 없음".encode("utf-8"), b")", b""])
    good = crlf.join([b"@echo off", b"if exist x (", "  echo Python 이(가^) 없음".encode("utf-8"), b'  echo "quoted (ok)"', b")",
                      b"echo top level (ok)", b""])
    assert any("echo" in p and "3행" in p for p in iv.bat_syntax_problems(bad)), iv.bat_syntax_problems(bad)
    assert iv.bat_syntax_problems(good) == []


def test_all_tracked_bats_pass_the_checker():
    iv = _iv()
    bats = [p for p in list(ROOT.glob("*.bat")) + list((ROOT / "setup").rglob("*.bat")) + list((ROOT / ".claude" / "scripts").glob("*.bat"))]
    assert len(bats) >= 40
    bad = {p.name: iv.bat_syntax_problems(p.read_bytes()) for p in bats}
    assert not {k: v for k, v in bad.items() if v}


def test_setup_bats_with_korean_switch_console_to_utf8_first():
    """UTF-8 한글이 든 배치를 cp949 콘솔이 읽으면 줄·괄호가 깨진다 (setup.iss 는 모듈을 cmd /c 로 직접 부른다)."""
    miss = []
    for p in sorted(list(MOD.glob("*.bat")) + list((ROOT / "setup").glob("*.bat")) + [ROOT / "install_codex.bat", ROOT / "install_gemini.bat", ROOT / "install.bat"]):
        lines = p.read_bytes().split(b"\r\n")
        first_non_ascii = next((i for i, ln in enumerate(lines) if any(c > 127 for c in ln)), None)
        if first_non_ascii is None:
            continue
        if not any(ln.strip().lower().startswith(b"chcp 65001") for ln in lines[:first_non_ascii]):
            miss.append(p.name)
    assert not miss, miss


# ── install-to-target.sh (정본 위임) · install-to.md ─────────────────────────────────
def _fake_kit(tmp: Path, merge_rc: int) -> Path:
    kit = tmp / "kit"
    (kit / ".claude" / "scripts").mkdir(parents=True)
    src = (ROOT / ".claude" / "scripts" / "install-to-target.sh").read_bytes().replace(b"\r\n", b"\n")
    (kit / ".claude" / "scripts" / "install-to-target.sh").write_bytes(src)
    (kit / ".claude" / "scripts" / "merge-to-target.py").write_text(
        "import sys, pathlib\n"
        "pathlib.Path(__file__).with_name('merge.args').write_text('|'.join(sys.argv[1:]), encoding='utf-8')\n"
        f"sys.exit({merge_rc})\n", encoding="utf-8")
    return kit


def _bash(script: Path, *args):
    r = subprocess.run([BASH, script.as_posix(), *args], capture_output=True, timeout=120, stdin=subprocess.DEVNULL, creationflags=NW)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


@needs_bash
@pytest.mark.parametrize("merge_rc", [0, 2])
def test_install_to_target_delegates_to_merge_and_keeps_exit_code(tmp_path, merge_rc):
    kit, target = _fake_kit(tmp_path, merge_rc), tmp_path / "대상"
    target.mkdir()
    (target / "plugins").mkdir()
    (target / "plugins" / "mine.txt").write_text("target-only")
    rc, out = _bash(kit / ".claude" / "scripts" / "install-to-target.sh", target.as_posix(), "--apply")
    assert rc == merge_rc, out
    args = (kit / ".claude" / "scripts" / "merge.args").read_text(encoding="utf-8").split("|")
    assert args[-1] == "--apply" and Path(args[0]).resolve() == target.resolve(), args
    assert (target / "plugins" / "mine.txt").read_text() == "target-only"        # 종전: plugins/ 를 지우고 통째 복사
    assert ("업그레이드 완료" not in out) and (("실패" in out) == (merge_rc != 0)), out


@needs_bash
def test_install_to_target_default_is_preview_and_bad_target_fails(tmp_path):
    kit, target = _fake_kit(tmp_path, 0), tmp_path / "t"
    target.mkdir()
    rc, _ = _bash(kit / ".claude" / "scripts" / "install-to-target.sh", target.as_posix())
    assert rc == 0 and "--apply" not in (kit / ".claude" / "scripts" / "merge.args").read_text(encoding="utf-8")
    rc, out = _bash(kit / ".claude" / "scripts" / "install-to-target.sh", (tmp_path / "없음").as_posix())
    assert rc == 2, out


def test_install_to_target_has_no_direct_copy_or_legacy_statusline():
    s = (ROOT / ".claude" / "scripts" / "install-to-target.sh").read_text(encoding="utf-8")
    code = "\n".join(ln for ln in s.splitlines() if not ln.lstrip().startswith("#"))
    assert "|| true" not in code and "rm -rf" not in code and "cp " not in code and "statusline_context.py" not in code


def test_install_to_command_does_not_overwrite_target_owned_assets():
    a = ROOT / "plugins" / "exec_orch" / "commands" / "install-to.md"
    b = ROOT / ".claude" / "commands" / "install-to.md"
    assert a.read_bytes().replace(b"\r\n", b"\n") == b.read_bytes().replace(b"\r\n", b"\n")      # 원본 = sync 결과물
    s = a.read_text(encoding="utf-8")
    script = s[s.index("```bash"):]
    assert "merge-to-target.py" in script
    assert not re.search(r"for d in [^\n]*\b(state|context-cache)\b", script), "kit 의 state·context-cache 를 대상에 복사"
    assert "settings.json" not in script and "orca-enabled" not in script and "2>/dev/null" not in script, script
    assert "wc -l" not in script and "exit 1" in script                                      # 개수 세기 아닌 종료 코드 판정


def test_installers_do_not_create_legacy_global_queue():
    for rel in ("setup/modules/12-kit-sync.bat", ".claude/scripts/install.sh"):
        s = (ROOT / rel).read_bytes().decode("utf-8")
        code = "\n".join(ln for ln in s.splitlines() if not ln.strip().lower().startswith(("rem", "#")))
        assert not re.search(r"mkdir[^\n]*\.claude[\\/]orca", code), rel
        assert not re.search(r">\s*\"?[^\n]*orca[\\/]workers-config\.json", code), rel


# ── auto-install-deps.sh (pip 은 대역 · 실제 설치 없음) ────────────────────────────────
def _deps(tmp: Path, *, playwright="present", pip_rc=0, kit=True, requirements=None, env_extra=None, wait=4.0, pipcheck_rc=0, reqcheck="real",
          launch_rc=0, req_import_rc=0):
    proj, fake, home = tmp / "proj", tmp / "fakebin", tmp / "home"
    for d in (proj / "plugins", fake, home):
        d.mkdir(parents=True, exist_ok=True)
    if kit:
        (proj / "setup" / "modules").mkdir(parents=True, exist_ok=True)
    if requirements is not None:
        (proj / "requirements.txt").write_text(requirements, encoding="utf-8")
    log, flag = tmp / "pip.log", tmp / "pw.installed"
    py = Path(sys.executable).as_posix()
    # import playwright: present = 있음 · missing = pip 뒤에만 있음 · never = 설치해도 없음
    imp = {"present": "exit 0", "missing": f'[ -f "{flag.as_posix()}" ] && exit 0 || exit 1', "never": "exit 1"}[playwright]
    (fake / "python").write_bytes((
        "#!/usr/bin/env bash\n"
        'case "$*" in\n'
        f'  *"packaging.requirements"*) n=$(cat "{(tmp / "reqcheck.n").as_posix()}" 2>/dev/null || echo 0); n=$((n+1)); '
         f'echo $n > "{(tmp / "reqcheck.n").as_posix()}"; '
         f'if [ "{reqcheck}" = initial ] || {{ [ "{reqcheck}" = after ] && [ $n -gt 1 ]; }}; then exit 3; fi; exec "{py}" "$@";;\n'
        f'  *"-m pip check"*) echo "PIPCHECK" >> "{log.as_posix()}"; [ {pipcheck_rc} -eq 0 ] || echo "pkg-a 1.0 has requirement pkg-b>=2"; exit {pipcheck_rc};;\n'
        f'  *"-m pip"*) echo "PIP-START $*" >> "{log.as_posix()}"; sleep 1; echo "PIP-END" >> "{log.as_posix()}"; '
        f'[ {pip_rc} -eq 0 ] && touch "{flag.as_posix()}"; exit {pip_rc};;\n'
        f'  *"-m playwright"*) echo "CHROMIUM $*" >> "{log.as_posix()}"; exit 0;;\n'
        f'  *"chromium.launch"*) echo "LAUNCH" >> "{log.as_posix()}"; exit {launch_rc};;\n'
        f'  *"import PIL, fitz, docx"*) echo "REQIMPORT" >> "{log.as_posix()}"; exit {req_import_rc};;\n'
        f'  *"import playwright"*) {imp};;\n'
        "esac\n"
        f'exec "{py}" "$@"\n').encode())
    os.chmod(fake / "python", 0o755)
    hook = tmp / "hook.sh"
    hook.write_bytes((ROOT / "plugins/exec_orch/hooks/auto-install-deps.sh").read_bytes().replace(b"\r\n", b"\n"))
    unix = subprocess.run([BASH, "-c", 'cygpath -u "$1" 2>/dev/null || echo "$1"', "_", str(fake)], capture_output=True, text=True,
                          creationflags=NW).stdout.strip()
    # claude CLI 가 PATH 에 있으면 MCP 등록 단계가 돈다 → claude 없는 PATH 로 (실제 MCP 설정을 건드리지 않는다)
    runner = tmp / "run.sh"
    # 12-19 gate27: 고정 sleep 은 부하 때 백그라운드 설치가 덜 끝나 status 가 pending 인 채로 읽혔다 (전체 실행에서만 실패) →
    #   훅이 앞단에서 쓰는 pending 이 최종(ready·failed)으로 바뀔 때까지 기다린다 (상한 90초 · 백그라운드 안 띄우면 바로 끝)
    st = (proj / ".claude" / "state" / "auto-install-deps.status").as_posix()
    runner.write_bytes((f'export PATH="{unix}:/usr/bin:/bin"\nbash "{hook.as_posix()}"\nrc=$?\n'
                        f'end=$(( $(date +%s) + 90 ))\n'
                        f'while grep -q "^state=pending" "{st}" 2>/dev/null && [ "$(date +%s)" -lt "$end" ]; do sleep 0.2; done\n'
                        f'sleep 0.3\nexit $rc\n').encode("utf-8"))
    env = {k: v for k, v in os.environ.items() if k.upper() != "MSYSTEM"}
    env.update({"CLAUDE_PROJECT_DIR": proj.as_posix(), "HOME": str(home), "USERPROFILE": str(home), "CLAUDE_CONFIG_DIR": str(home)})
    env.update(env_extra or {})
    r = subprocess.run([BASH, runner.as_posix()], capture_output=True, env=env, cwd=proj, timeout=120, stdin=subprocess.DEVNULL, creationflags=NW)
    status = proj / ".claude" / "state" / "auto-install-deps.status"
    return (r.returncode, log.read_text().splitlines() if log.exists() else [],
            status.read_text(encoding="utf-8") if status.exists() else "", proj)


@needs_bash
def test_deps_nothing_missing_is_ready_without_pip(tmp_path):
    rc, calls, status, _ = _deps(tmp_path, wait=0.5)
    assert rc == 0 and calls == [] and "state=ready" in status, (calls, status)


@needs_bash
def test_deps_failed_install_is_recorded_and_retried_before_an_hour(tmp_path):
    """종전: 실패해도 표식이 먼저 남아 1시간 동안 다시 시도하지 않았고 실패 기록도 없었다."""
    rc, calls, status, proj = _deps(tmp_path, playwright="missing", pip_rc=1)
    assert rc == 0 and "state=failed" in status and "pip-playwright(rc=1)" in status, (calls, status)
    n = len(calls)
    rc, calls, status, _ = _deps(tmp_path, playwright="missing", pip_rc=1)                     # 바로 다시: 재시도 간격 안 → 안 돈다
    assert len(calls) == n, calls
    rc, calls, status, _ = _deps(tmp_path, playwright="missing", pip_rc=0, env_extra={"AUTO_INSTALL_RETRY_S": "0"})
    assert len(calls) > n and "state=ready" in status, (calls, status)                         # 실패 뒤엔 1시간을 기다리지 않는다


@needs_bash
def test_deps_success_is_throttled_for_an_hour(tmp_path):
    rc, calls, status, _ = _deps(tmp_path, playwright="missing")
    assert "state=ready" in status and any("PIP-START" in c for c in calls), (calls, status)
    n = len(calls)
    (tmp_path / "pw.installed").unlink()
    rc, calls, _, _ = _deps(tmp_path, playwright="missing", env_extra={"AUTO_INSTALL_RETRY_S": "0"})
    assert len(calls) == n, calls


@needs_bash
def test_deps_pip_check_recorded_as_info_after_success(tmp_path):
    """12-21 R375 e6c322c8: 설치 성공 뒤 같은 인터프리터 pip check · 결과는 정보(pip_check=ok) — 충돌이 있어도 ready 유지·건수 기록."""
    rc, calls, status, _ = _deps(tmp_path, playwright="missing")
    assert "PIPCHECK" in calls and "state=ready" in status and "pip_check=ok" in status, (calls, status)
    rc, calls, status, _ = _deps(tmp_path / "b", playwright="missing", pipcheck_rc=1)
    assert "state=ready" in status and "pip_check=issues:1" in status, (calls, status)


# 12-21 R375 e6c322c8 리뷰 0a7843b9: 요구사항 검사기 rc≠0 + 빈 출력 = «누락 없음» 아님 (false-ready 반례)
@needs_bash
def test_deps_initial_requirement_check_failure_is_failed_not_ready(tmp_path):
    rc, calls, status, _ = _deps(tmp_path, requirements="definitely-not-installed-pkg-xyz>=1\n", reqcheck="initial", wait=0.5)
    assert "state=failed" in status and "check-requirements(rc=3)" in status, (calls, status)
    assert not any("definitely-not-installed" in c for c in calls), calls          # 판정 못 했으니 설치도 안 함


@needs_bash
def test_deps_post_install_check_failure_is_failed_not_ready(tmp_path):
    rc, calls, status, _ = _deps(tmp_path, requirements="definitely-not-installed-pkg-xyz>=1\n", reqcheck="after")
    assert "state=failed" in status and "verify-requirements-check(rc=3)" in status, (calls, status)


@needs_bash
def test_deps_check_ok_with_empty_output_is_ready(tmp_path):
    rc, calls, status, _ = _deps(tmp_path, requirements="pytest>=1\n", wait=0.5)        # 이미 설치 = 누락 0 · rc 0
    assert "state=ready" in status and calls == [], (calls, status)


@needs_bash
def test_deps_unparsable_requirement_is_failed_not_missing_zero(tmp_path):
    rc, calls, status, _ = _deps(tmp_path, requirements="pytest>=1\nthis is not ( a requirement\n", wait=0.5)
    assert "state=failed" in status and "check-requirements(rc=3)" in status, (calls, status)


@needs_bash
def test_deps_import_still_failing_after_pip_is_failed_not_ready(tmp_path):
    """pip 이 0 으로 끝나도 같은 인터프리터에서 import 가 안 되면 준비 완료가 아니다."""
    rc, calls, status, _ = _deps(tmp_path, playwright="never", pip_rc=0)
    assert "state=failed" in status and "import-playwright" in status, (calls, status)


@needs_bash
def test_deps_pip_runs_one_at_a_time(tmp_path):
    rc, calls, status, _ = _deps(tmp_path, playwright="missing", requirements="definitely-not-installed-pkg-xyz>=1\n", wait=6.0)
    pips = [c for c in calls if c.startswith("PIP")]
    assert [c.split()[0] for c in pips] == ["PIP-START", "PIP-END", "PIP-START", "PIP-END"], calls   # 겹치지 않는다
    assert "definitely-not-installed-pkg-xyz>=1" in pips[2] and " -r " not in pips[2], (calls, status)   # 빠진 것만
    # 12-21 R375 e6c322c8: 대역 pip 은 0 으로 끝나지만 실제로 설치하지 않는다 → 같은 인터프리터 재확인에서 남아 있으면 ready 가 아니라 failed
    #   (종전 기대 state=ready = pip 종료 코드만 믿던 동작 · 요구: 설치 완료는 같은 인터프리터의 실제 확인으로)
    assert "state=failed" in status and "verify-requirements(definitely-not-installed-pkg-xyz>=1)" in status, (calls, status)


@needs_bash
def test_deps_target_solution_requirements_are_not_installed(tmp_path):
    """설치 대상(=setup/modules 없음)의 requirements.txt 는 그 솔루션 것 — ORCH 훅이 설치하지 않는다."""
    rc, calls, status, _ = _deps(tmp_path, kit=False, requirements="definitely-not-installed-pkg-xyz>=1\n", wait=0.5)
    assert calls == [] and "state=ready" in status, (calls, status)


@needs_bash
def test_deps_optional_heavy_bundle_is_not_auto_installed(tmp_path):
    """chromadb·sentence-transformers·torch 같은 선택 묶음은 빠져 있어도 자동 설치하지 않는다 (빠진 필수만 설치)."""
    req = "chromadb>=999\nsentence-transformers>=999\ntorch>=999\ndefinitely-not-installed-pkg-xyz>=1\n"
    rc, calls, status, _ = _deps(tmp_path, requirements=req)
    pips = [c for c in calls if c.startswith("PIP-START")]
    assert len(pips) == 1 and "definitely-not-installed-pkg-xyz>=1" in pips[0], calls
    assert not re.search(r"chromadb|sentence-transformers|torch", pips[0]), pips
    rc, calls2, status, _ = _deps(tmp_path / "only-optional", requirements="chromadb>=999\ntorch>=999\n", wait=0.5)
    assert calls2 == [] and "state=ready" in status, (calls2, status)


@needs_bash
def test_deps_retry_backs_off_exponentially_with_a_cap(tmp_path):
    """연속 실패 횟수만큼 재시도 간격이 두 배씩 늘고 상한에서 멈춘다 (종전 수정: 고정 10분)."""
    def attempt(**env):
        return _deps(tmp_path, playwright="missing", pip_rc=1, env_extra={k: str(v) for k, v in env.items()}, wait=3.0)
    _, calls, status, proj = attempt()
    assert "fails=1" in status, status
    mark = proj / ".claude" / "state" / "auto-install-deps.last"
    n = len(calls)

    def aged(sec):
        t0 = time.time() - sec
        os.utime(mark, (t0, t0))
    aged(50)                                                     # 1회 실패: 기다림 = 기본 100초 → 50초 뒤엔 안 돈다
    _, calls, status, _ = attempt(AUTO_INSTALL_RETRY_S=100)
    assert len(calls) == n and "fails=1" in status, (calls, status)
    aged(150)                                                    # 100초 지남 → 다시 시도 → 2회 실패
    _, calls, status, _ = attempt(AUTO_INSTALL_RETRY_S=100)
    assert len(calls) > n and "fails=2" in status, (calls, status)
    n = len(calls)
    aged(150)                                                    # 2회 실패: 기다림 200초 → 150초 뒤엔 안 돈다
    _, calls, status, _ = attempt(AUTO_INSTALL_RETRY_S=100)
    assert len(calls) == n, calls
    _, calls, status, _ = attempt(AUTO_INSTALL_RETRY_S=100, AUTO_INSTALL_RETRY_MAX_S=120)   # 상한 120초 < 150초 → 돈다
    assert len(calls) > n and "fails=3" in status, (calls, status)


# ── Opus 독립 검증 P1 보완 (12-18) ────────────────────────────────────────────
def test_bat_checker_flags_unescaped_pipe_in_block_echo_but_not_real_pipes():
    iv = _iv()
    crlf = b"\r\n"
    gen = lambda body: crlf.join([b"@echo off", b"(", body, b") > out.ps1", b""])            # noqa: E731
    assert any("3행" in p and "|" in p for p in iv.bat_syntax_problems(gen(b"echo $a = (Get-Content x | Select-Object -First 1^)")))
    assert any("3행" in p for p in iv.bat_syntax_problems(gen(b"echo if ($c -match 'a|b'^) { continue }")))
    assert any("<" in p for p in iv.bat_syntax_problems(gen(b"echo a < b")))
    assert iv.bat_syntax_problems(gen(b"echo $a = (Get-Content x ^| Select-Object -First 1^)")) == []
    assert iv.bat_syntax_problems(gen(b'echo "quoted | & < ok"')) == []
    real = crlf.join([b"@echo off", b"for %%a in (x) do (", b'  echo %%a | findstr /b "#" >nul || set "A=1"',
                      b"  echo done & goto END", b")", b":END", b""])
    assert iv.bat_syntax_problems(real) == []                                              # 실제 파이프·명령 연결은 결함 아님


def test_bat_checker_allows_echo_whose_trailing_paren_really_closes_the_block():
    iv = _iv()
    crlf = b"\r\n"
    ok = crlf.join([b"@echo off", b"if exist x (", b"  echo one", b"  echo done)", b"echo after", b""])
    assert iv.bat_syntax_problems(ok) == []
    bad = crlf.join([b"@echo off", b"if exist x (", b"  echo done (really)", b")", b"echo after", b""])      # 다음 줄이 «)» = 글자로 쓰려던 괄호
    assert any("3행" in p for p in iv.bat_syntax_problems(bad))
    bad2 = crlf.join([b"@echo off", b"if exist x (", b"  echo a) b", b")", b""])
    assert any("3행" in p for p in iv.bat_syntax_problems(bad2))


@windows
def test_status_push_generated_script_parses_and_keeps_its_text(tmp_path):
    """status-push.bat 이 만드는 PowerShell 스크립트를 실제 cmd 로 생성해 파서로 검사 (전송·git 은 실행하지 않는다 — echo 블록만 뽑는다).
    종전: 블록 안 «)»·«|» 때문에 파일이 만들어지지 않거나 줄 뒤쪽이 cmd 명령으로 실행됐고 «^verify-» 의 ^ 가 사라졌다."""
    lines = (ROOT / "status-push.bat").read_bytes().decode("utf-8").split("\r\n")
    a = lines.index("(")
    b = max(i for i, ln in enumerate(lines) if ln.startswith(") >"))
    assert b - a > 100 and all(ln.startswith("echo") or not ln.strip() for ln in lines[a + 1:b]), "생성 블록이 echo 줄만으로 이뤄져야 한다"
    out = tmp_path / "gen.ps1"
    gen = tmp_path / "gen.bat"
    gen.write_bytes("\r\n".join(["@echo off", "chcp 65001 >nul", "setlocal enabledelayedexpansion", 'set "PC_ID=PC-000000"', 'set "MAC=000000000000"',
                                  *lines[a:b], f') > "{out}"', ""]).encode("utf-8"))
    rc, text = _cmd(gen, env=_env(tmp_path / "home"))
    assert rc == 0 and text.strip() == "", text                                            # 줄 일부가 명령으로 실행되면 여기에 오류가 찍힌다
    ps = out.read_bytes().decode("utf-8", "replace")
    assert len(ps.splitlines()) == b - a - 1, (len(ps.splitlines()), b - a - 1)             # 한 줄도 빠지지 않는다
    assert "'\\[Task Title\\]|\\[What to build')" in ps and "-match '^verify-')" in ps and "| Select-Object -First 1)" in ps, ps[:400]
    chk = ("$e=$null;$t=$null;[void][System.Management.Automation.Language.Parser]::ParseFile($args[0],[ref]$t,[ref]$e);"
           "$e | ForEach-Object { $_.Extent.StartLineNumber.ToString() + ': ' + $_.Message }; exit $e.Count")
    chk_file = tmp_path / "parse.ps1"
    chk_file.write_text(chk, encoding="utf-8")
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(chk_file), str(out)],
                       capture_output=True, timeout=120, stdin=subprocess.DEVNULL, creationflags=NW)
    assert r.returncode == 0, (r.stdout + r.stderr).decode("utf-8", "replace")


def test_installer_package_and_entrypoints_p1():
    iss = (ROOT / "setup" / "setup.iss").read_bytes().decode("utf-8-sig", "replace")
    line = next(ln for ln in iss.splitlines() if ln.startswith('Source: "..\\.claude\\*"'))
    for pat in ("\\state\\*", "\\context-cache\\*", "\\worktrees\\*", "\\logs\\*", "*.db", "*-wal", "*-shm"):
        assert pat in line.split("Excludes:")[1], pat                                      # 개발 PC 의 실행 상태·DB·로그를 패키지에 넣지 않는다
    setup = (ROOT / "setup" / "setup.bat").read_bytes().decode("utf-8")
    assert "pip install --quiet playwright pillow matplotlib" in setup and "--upgrade" not in setup
    git = (ROOT / "setup" / "install-from-git.bat").read_bytes().decode("utf-8")
    assert git.count('set "SETUP_RC=!errorlevel!"') == 2 and "exit /b %SETUP_RC%" in git and "FAILED rc=!SETUP_RC!" in git


# ── R375 01f4a79d · 595db1d2: 설치 복사 경로가 개발 PC 실행 상태를 대상에 덮지 않고 · 새 설치는 워커 기본 꺼짐 ──
_KIT = Path(__file__).resolve().parents[3]
_STATE_DIRS = ("state", "context-cache", "worktrees", "logs", "backups")
_STATE_FILES = ("*.db", "*.db-wal", "*.db-shm", "*-wal", "*-shm")


def _claude_robocopy_lines(rel):
    txt = (_KIT / rel).read_text(encoding="utf-8", errors="replace")
    return txt, [ln for ln in txt.splitlines() if ln.lstrip().lower().startswith("robocopy") and '.claude" "%TARGET%\\.claude"' in ln]


def test_01f4a79d_claude_copy_excludes_runtime_state():
    for rel in ("install.bat", "setup/modules/01-core.bat"):
        txt, lines = _claude_robocopy_lines(rel)
        assert len(lines) == 1, rel
        ln = lines[0]
        for d in _STATE_DIRS:
            assert re.search(r"/XD\b[^/]*\b" + re.escape(d) + r"\b", ln), (rel, d)
        for f in _STATE_FILES:
            assert f in ln.split("/XF", 1)[1], (rel, f)
        after = txt.split(ln, 1)[1].lstrip().splitlines()[0]
        assert after.lower().startswith("if errorlevel 8"), (rel, after)       # 복사 실패(rc≥8) 를 버리지 않음


def test_01f4a79d_iss_excludes_match_bat():
    iss = (_KIT / "setup/setup.iss").read_text(encoding="utf-8")
    ex = re.search(r'Source: "\.\.\\\.claude\\\*".*Excludes: "([^"]+)"', iss).group(1)
    for d in _STATE_DIRS:
        assert f"\\{d}\\*" in ex, d
    for f in _STATE_FILES:
        assert f in ex, f


def test_595db1d2_no_entry_creates_orca_enabled():
    """12-11 결정: 새 설치 = orca-stopped · 어느 진입점도 orca-enabled 를 새로 만들지 않음 (이미 켠 대상은 그대로)."""
    for rel in ("install.bat", "setup/setup.iss", "setup/modules/03-settings.bat"):
        txt = (_KIT / rel).read_text(encoding="utf-8", errors="replace")
        assert not re.search(r'>\s*"[^"]*orca-enabled"', txt), rel                       # bat 리다이렉션
        assert not re.search(r"SaveStringToFile\([^;]*orca-enabled", txt), rel          # iss
        assert "orca-stopped" in txt, rel


def _tables(db: Path) -> set:
    import sqlite3
    with sqlite3.connect(str(db)) as c:
        return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_aa60968e_init_state_db_fills_partial_db_in_target_only(tmp_path):
    """12-19 R375 aa60968e: schema_version 행만 있는 DB 를 «already initialized»·rc 0 으로 두던 것 ·
    도메인 표(goals·executions·self_heal_events)를 ORCHESTRATION_ROOT 가 아닌 CLAUDE_PROJECT_DIR 쪽 DB 에 만들던 것.
    둘 다 격리 폴더에서만 실행 (CLAUDE_PROJECT_DIR = 빈 감시 폴더 · 그곳에 DB 가 생기면 결함)."""
    import sqlite3
    target, watch = tmp_path / "target", tmp_path / "watch"
    (target / ".claude" / "state").mkdir(parents=True)
    watch.mkdir()
    db = target / ".claude" / "state" / "orca.db"
    with sqlite3.connect(str(db)) as c:
        c.execute("CREATE TABLE schema_version(version INTEGER, applied_at INTEGER)")
        c.execute("INSERT INTO schema_version VALUES(1, 0)")
    env = {**os.environ, "ORCHESTRATION_ROOT": str(target), "CLAUDE_PROJECT_DIR": str(watch), "PYTHONUTF8": "1"}
    r = subprocess.run([sys.executable, str(ROOT / ".claude" / "scripts" / "init-state-db.py")],
                       env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=120, creationflags=NW)
    assert r.returncode == 0, r.stderr
    have = _tables(db)
    missing = {"workers", "tasks", "metrics", "quota", "budget", "session",
               "goals", "executions", "self_heal_events"} - have
    assert not missing, f"대상 DB 에 빠진 표: {sorted(missing)}"
    assert not list(watch.rglob("*.db")), "도메인 표가 대상이 아닌 CLAUDE_PROJECT_DIR 쪽 DB 에 만들어짐"


# 12-21 R375 e6c322c8: 설치 뒤 필수 import·브라우저 실제 launch 실측 (실행 파일 존재 ≠ 실행 가능) · 평소 SessionStart 엔 실측 안 함
@needs_bash
def test_deps_browser_launch_failure_after_install_is_failed(tmp_path):
    rc, calls, status, _ = _deps(tmp_path, playwright="missing", launch_rc=4)
    assert "LAUNCH" in calls and "state=failed" in status and "launch-chromium(rc=4)" in status, (calls, status)


@needs_bash
def test_deps_required_import_failure_after_install_is_failed(tmp_path):
    rc, calls, status, _ = _deps(tmp_path, playwright="missing", req_import_rc=1)
    assert "state=failed" in status and "import-required(PIL,fitz,docx)" in status, (calls, status)
    assert "LAUNCH" not in calls, calls                                              # 앞 단계 실패면 launch 안 함


@needs_bash
def test_deps_install_then_import_and_launch_ok_is_ready(tmp_path):
    rc, calls, status, _ = _deps(tmp_path, playwright="missing")
    assert "REQIMPORT" in calls and "LAUNCH" in calls and "state=ready" in status, (calls, status)


@needs_bash
def test_deps_retry_after_launch_failure_reverifies_instead_of_ready(tmp_path):
    """직전 실패가 launch 면 설치할 것이 없어도 다시 실측 — 실행 파일만 보고 ready 로 넘어가지 않는다."""
    _deps(tmp_path, playwright="missing", launch_rc=4)
    rc, calls, status, _ = _deps(tmp_path, launch_rc=4, env_extra={"AUTO_INSTALL_RETRY_S": "0"})
    assert calls.count("LAUNCH") == 2 and "state=failed" in status and "fails=2" in status, (calls, status)
    rc, calls, status, _ = _deps(tmp_path, env_extra={"AUTO_INSTALL_RETRY_S": "0"})
    assert calls.count("LAUNCH") == 3 and "state=ready" in status, (calls, status)
    assert not any(c.startswith("PIP-START") for c in calls[2:]), calls             # 재설치 없이 실측만


# 12-21 R375 e6c322c8 lock: 설치·실측 통과 뒤 같은 인터프리터 검증 버전(이름==버전 + RECORD sha256) 기록 · 다음 설치는 -c 로 그 버전 유지
@needs_bash
def test_deps_verified_versions_written_and_used_as_constraints(tmp_path):
    rc, calls, status, proj = _deps(tmp_path, playwright="missing")
    lock = proj / ".claude" / "state" / "deps-verified.txt"
    assert "state=ready" in status and "lock=written" in status, (calls, status)
    text = lock.read_text(encoding="utf-8").splitlines()
    assert text[0].startswith("# ORCH 검증 버전") and sys.executable.replace("\\", "/").lower() in text[0].replace("\\", "/").lower(), text[0]
    assert any(re.match(r"^[a-z0-9_.-]+==\S+  # record-sha256:[0-9a-f]{16}$", ln) for ln in text[1:]), text
    (proj / ".claude" / "state" / "auto-install-deps.last").unlink()          # 다음 세션처럼
    (tmp_path / "pw.installed").unlink()
    rc, calls, status, _ = _deps(tmp_path, playwright="missing")
    pips = [c for c in calls if c.startswith("PIP-START")]
    assert len(pips) == 2 and f"-c {lock.as_posix()}" in pips[1] and "-c " not in pips[0], pips


@needs_bash
def test_deps_lock_of_other_interpreter_is_not_applied(tmp_path):
    rc, calls, status, proj = _deps(tmp_path, playwright="missing")
    lock = proj / ".claude" / "state" / "deps-verified.txt"
    lines = lock.read_text(encoding="utf-8").splitlines()
    lock.write_text("# ORCH 검증 버전 (auto-install-deps 설치·실측 통과 뒤) · python 3.0 · /other/python\n" + "\n".join(lines[1:]) + "\n", encoding="utf-8")
    (proj / ".claude" / "state" / "auto-install-deps.last").unlink()
    (tmp_path / "pw.installed").unlink()
    rc, calls, status, _ = _deps(tmp_path, playwright="missing")
    pips = [c for c in calls if c.startswith("PIP-START")]
    assert len(pips) == 2 and "-c " not in pips[1], pips
